from __future__ import annotations

import hashlib
import json
import os
import queue
import threading
import time
from copy import deepcopy
from datetime import date, datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple, cast

from Application.browser_core.shimmer_status import ShimmerStatus
from Application.path_layout import client_profile_history_path, client_profile_path, profile_dir

try:
    import tkinter as tk
    from tkinter import ttk
except Exception:
    tk = None
    ttk = None

SCHEMA_VERSION = "client_profile.v1"
LATEST_FILENAME = "client_profile.v1.json"
HISTORY_FILENAME = "client_profile.history.v1.jsonl"
PROFILE_FIRST_LOGIN_SETTING_KEY = "store client profile on first login if it does not exists"
_PROFILE_FIRST_LOGIN_SETTING_ALIASES = {
    PROFILE_FIRST_LOGIN_SETTING_KEY,
    "store_client_profile_on_first_login_if_it_does_not_exists",
    "store client profile first login",
    "store_client_profile_first_login",
}

_CANONICAL_TEMPLATE: Dict[str, Any] = {
    "schema_version": SCHEMA_VERSION,
    "collected_at_utc": None,
    "source": {
        "system": "gst_portal_playwright",
        "page": "myprofile",
        "collector_version": "1.0.0",
    },
    "identity": {
        "gstin": None,
        "legal_name": None,
        "trade_name": None,
        "taxpayer_type": None,
        "constitution_of_business": None,
        "registration_date": None,
        "status": None,
    },
    "jurisdiction": {
        "centre": None,
        "state": None,
    },
    "compliance": {
        "compliance_rating": None,
        "field_visit_conducted": None,
    },
    "activities": {
        "nature_of_business": [],
        "core_business_activity": None,
    },
    "contacts": {
        "promoters_partners": [],
        "authorized_signatories": [],
        "gst_practitioner": None,
    },
    "places_of_business": {
        "declared": [],
        "geocoded": [],
    },
    "other_business": {
        "within_state": [],
        "outside_state": [],
    },
    "data_presence": {
        "has_geocoded": False,
        "has_practitioner": False,
        "has_other_business": False,
    },
    "raw_capture": {},
    "integrity": {
        "content_sha256": None,
    },
}


def _now_utc_iso() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat()


def _clean_str(value: Any) -> Optional[str]:
    if value is None:
        return None
    text = str(value).strip()
    if not text or text in {"-", "--"}:
        return None
    if text.upper() in {"NA", "N/A", "NONE", "NULL"}:
        return None
    return text


def _clean_bool(value: Any) -> Optional[bool]:
    if value is None:
        return None
    token = str(value).strip().lower()
    if token in {"yes", "true", "1", "y"}:
        return True
    if token in {"no", "false", "0", "n"}:
        return False
    return None


def _clean_ddmmyyyy_to_iso(value: Any) -> Optional[str]:
    text = _clean_str(value)
    if not text:
        return None
    parts = text.split("/")
    if len(parts) != 3:
        return text
    dd, mm, yyyy = parts
    if len(dd) != 2 or len(mm) != 2 or len(yyyy) != 4:
        return text
    if not (dd.isdigit() and mm.isdigit() and yyyy.isdigit()):
        return text
    return f"{yyyy}-{mm}-{dd}"


def _dedupe_dict_list(values: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    out: List[Dict[str, Any]] = []
    seen = set()
    for row in values:
        key = json.dumps(row, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
        if key in seen:
            continue
        seen.add(key)
        out.append(row)
    return out


def _keep_nonempty_rows(values: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    return [row for row in values if any(v is not None and v != [] and v != {} for v in row.values())]


def _profile_hash(normalized_profile: Dict[str, Any]) -> str:
    payload = deepcopy(normalized_profile)
    payload.setdefault("integrity", {})
    payload["integrity"]["content_sha256"] = None
    raw = json.dumps(payload, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode("utf-8")
    return hashlib.sha256(raw).hexdigest()


def normalize_profile(raw_profile: Dict[str, Any], *, source: Optional[Dict[str, str]] = None) -> Dict[str, Any]:
    profile = deepcopy(_CANONICAL_TEMPLATE)
    profile["collected_at_utc"] = _now_utc_iso()

    if source:
        for key, value in source.items():
            if key in profile["source"] and value:
                profile["source"][key] = str(value)

    identity = raw_profile.get("identity", {}) if isinstance(raw_profile.get("identity"), dict) else {}
    profile["identity"]["gstin"] = _clean_str(identity.get("gstin"))
    profile["identity"]["legal_name"] = _clean_str(identity.get("legal_name"))
    profile["identity"]["trade_name"] = _clean_str(identity.get("trade_name"))
    profile["identity"]["taxpayer_type"] = _clean_str(identity.get("taxpayer_type"))
    profile["identity"]["constitution_of_business"] = _clean_str(identity.get("constitution_of_business"))
    profile["identity"]["registration_date"] = _clean_ddmmyyyy_to_iso(identity.get("registration_date"))
    profile["identity"]["status"] = _clean_str(identity.get("status"))

    jurisdiction = raw_profile.get("jurisdiction", {}) if isinstance(raw_profile.get("jurisdiction"), dict) else {}
    profile["jurisdiction"]["centre"] = _clean_str(jurisdiction.get("centre"))
    profile["jurisdiction"]["state"] = _clean_str(jurisdiction.get("state"))

    compliance = raw_profile.get("compliance", {}) if isinstance(raw_profile.get("compliance"), dict) else {}
    profile["compliance"]["compliance_rating"] = _clean_str(compliance.get("compliance_rating"))
    profile["compliance"]["field_visit_conducted"] = _clean_bool(compliance.get("field_visit_conducted"))

    activities = raw_profile.get("activities", {}) if isinstance(raw_profile.get("activities"), dict) else {}
    nature = activities.get("nature_of_business", [])
    if isinstance(nature, list):
        profile["activities"]["nature_of_business"] = [_clean_str(item) for item in nature if _clean_str(item)]
    profile["activities"]["core_business_activity"] = _clean_str(activities.get("core_business_activity"))

    contacts = raw_profile.get("contacts", {}) if isinstance(raw_profile.get("contacts"), dict) else {}

    promoters: List[Dict[str, Any]] = []
    for row in contacts.get("promoters_partners", []):
        if not isinstance(row, dict):
            continue
        promoters.append(
            {
                "name": _clean_str(row.get("name")),
                "mobile": _clean_str(row.get("mobile")),
                "email": _clean_str(row.get("email")),
                "address": _clean_str(row.get("address")),
            }
        )
    profile["contacts"]["promoters_partners"] = _dedupe_dict_list(_keep_nonempty_rows(promoters))

    signatories: List[Dict[str, Any]] = []
    for row in contacts.get("authorized_signatories", []):
        if not isinstance(row, dict):
            continue
        signatories.append(
            {
                "name": _clean_str(row.get("name")),
                "mobile": _clean_str(row.get("mobile")),
                "email": _clean_str(row.get("email")),
                "address": _clean_str(row.get("address")),
                "is_primary": _clean_bool(row.get("is_primary")),
            }
        )
    profile["contacts"]["authorized_signatories"] = _dedupe_dict_list(_keep_nonempty_rows(signatories))

    practitioner = contacts.get("gst_practitioner")
    if isinstance(practitioner, dict):
        pr = {
            "name": _clean_str(practitioner.get("name")),
            "mobile": _clean_str(practitioner.get("mobile")),
            "email": _clean_str(practitioner.get("email")),
        }
        profile["contacts"]["gst_practitioner"] = pr if any(v is not None for v in pr.values()) else None

    places = raw_profile.get("places_of_business", {}) if isinstance(raw_profile.get("places_of_business"), dict) else {}

    declared: List[Dict[str, Any]] = []
    for row in places.get("declared", []):
        if not isinstance(row, dict):
            continue
        declared.append(
            {
                "type": _clean_str(row.get("type")),
                "nature": _clean_str(row.get("nature")),
                "address": _clean_str(row.get("address")),
                "specified_premises": _clean_str(row.get("specified_premises")),
            }
        )
    profile["places_of_business"]["declared"] = _dedupe_dict_list(_keep_nonempty_rows(declared))

    geocoded: List[Dict[str, Any]] = []
    for row in places.get("geocoded", []):
        if not isinstance(row, dict):
            continue
        geocoded.append(
            {
                "type": _clean_str(row.get("type")),
                "nature": _clean_str(row.get("nature")),
                "address": _clean_str(row.get("address")),
                "latitude": row.get("latitude"),
                "longitude": row.get("longitude"),
            }
        )
    profile["places_of_business"]["geocoded"] = _dedupe_dict_list(_keep_nonempty_rows(geocoded))

    other_business = raw_profile.get("other_business", {}) if isinstance(raw_profile.get("other_business"), dict) else {}
    for key in ("within_state", "outside_state"):
        values = other_business.get(key, [])
        profile["other_business"][key] = values if isinstance(values, list) else []

    raw_capture = raw_profile.get("raw_capture")
    if isinstance(raw_capture, dict):
        profile["raw_capture"] = raw_capture

    profile["data_presence"]["has_geocoded"] = len(profile["places_of_business"]["geocoded"]) > 0
    profile["data_presence"]["has_practitioner"] = profile["contacts"]["gst_practitioner"] is not None
    profile["data_presence"]["has_other_business"] = bool(
        profile["other_business"]["within_state"] or profile["other_business"]["outside_state"]
    )

    profile["integrity"]["content_sha256"] = _profile_hash(profile)
    return profile


def _atomic_write_text(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp_path = path.with_suffix(path.suffix + ".tmp")
    tmp_path.write_text(text, encoding="utf-8", newline="\n")
    os.replace(tmp_path, path)


def ensure_profile_layout(client_folder: Path) -> Path:
    client_folder = Path(client_folder)
    client_folder.mkdir(parents=True, exist_ok=True)
    profile_root = profile_dir(client_folder.parent, client_folder.name)
    profile_root.mkdir(parents=True, exist_ok=True)
    return profile_root


def _read_latest_hash(path: Path) -> Optional[str]:
    if not path.exists():
        return None
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        return None
    integrity = data.get("integrity", {}) if isinstance(data, dict) else {}
    return integrity.get("content_sha256") if isinstance(integrity, dict) else None


def _app_settings_path(explicit_path: Optional[Path] = None) -> Path:
    if explicit_path is not None:
        return Path(explicit_path)
    return Path(__file__).parent.parent / "app_settings.txt"


def _load_settings_obj(settings_path: Optional[Path] = None) -> Dict[str, Any]:
    path = _app_settings_path(settings_path)
    if not path.exists():
        return {}
    try:
        raw = path.read_text(encoding="utf-8").strip()
    except Exception:
        return {}
    if not raw:
        return {}
    try:
        data = json.loads(raw)
    except Exception:
        return {}
    return data if isinstance(data, dict) else {}


def _is_truthy(value: Any, *, default: bool = False) -> bool:
    if isinstance(value, bool):
        return value
    if value is None:
        return default
    token = str(value).strip().lower()
    if token in {"true", "yes", "y", "1", "on"}:
        return True
    if token in {"false", "no", "n", "0", "off"}:
        return False
    return default


def get_store_profile_on_first_login_setting(settings_path: Optional[Path] = None) -> bool:
    settings = _load_settings_obj(settings_path)
    for key in _PROFILE_FIRST_LOGIN_SETTING_ALIASES:
        if key in settings:
            return _is_truthy(settings.get(key), default=True)
    return True


def ensure_store_profile_setting_default(settings_path: Optional[Path] = None) -> None:
    path = _app_settings_path(settings_path)
    settings = _load_settings_obj(path)
    found_key = None
    for key in _PROFILE_FIRST_LOGIN_SETTING_ALIASES:
        if key in settings:
            found_key = key
            break
    if found_key:
        return
    settings[PROFILE_FIRST_LOGIN_SETTING_KEY] = "yes"
    payload = json.dumps(settings, indent=2, ensure_ascii=False)
    _atomic_write_text(path, payload)


def _month_name_to_num(name: str) -> Optional[int]:
    token = str(name or "").strip().lower()
    mapping = {
        "january": 1,
        "february": 2,
        "march": 3,
        "april": 4,
        "may": 5,
        "june": 6,
        "july": 7,
        "august": 8,
        "september": 9,
        "october": 10,
        "november": 11,
        "december": 12,
    }
    return mapping.get(token)


def period_token_to_mmyyyy(period_token: str) -> Optional[str]:
    token = str(period_token or "").strip()
    if not token:
        return None
    # Already MMYYYY
    if len(token) == 6 and token.isdigit():
        mm = int(token[:2])
        yyyy = int(token[2:])
        if 1 <= mm <= 12 and 2000 <= yyyy <= 2099:
            return token
    # Format expected in downloader: YYYY-YY_Q*_Month
    parts = token.split("_")
    if len(parts) == 3:
        fy, _quarter, month_name = parts
        try:
            start_year = int(fy.split("-")[0])
        except Exception:
            return None
        month_num = _month_name_to_num(month_name)
        if not month_num:
            return None
        year = start_year if month_num >= 4 else (start_year + 1)
        return f"{month_num:02d}{year}"
    return None


def _registration_month_floor_iso(registration_date_iso: str) -> Optional[date]:
    text = _clean_str(registration_date_iso)
    if not text:
        return None
    try:
        dt = datetime.fromisoformat(text)
        return date(dt.year, dt.month, 1)
    except Exception:
        return None


def _period_month_floor(mmyyyy: str) -> Optional[date]:
    if len(mmyyyy) != 6 or not mmyyyy.isdigit():
        return None
    mm = int(mmyyyy[:2])
    yyyy = int(mmyyyy[2:])
    if mm < 1 or mm > 12:
        return None
    return date(yyyy, mm, 1)


def filter_periods_before_registration(
    period_tokens: List[str],
    registration_date_iso: Optional[str],
) -> Tuple[List[str], List[Dict[str, str]]]:
    reg_floor = _registration_month_floor_iso(registration_date_iso or "")
    if reg_floor is None:
        return list(period_tokens), []

    valid: List[str] = []
    skipped: List[Dict[str, str]] = []

    reg_str = reg_floor.strftime("%m%Y")
    for token in period_tokens:
        mm_yyyy = period_token_to_mmyyyy(token)
        if not mm_yyyy:
            valid.append(token)
            continue
        period_floor = _period_month_floor(mm_yyyy)
        if period_floor is None:
            valid.append(token)
            continue
        if period_floor < reg_floor:
            skipped.append(
                {
                    "period": token,
                    "period_mmyyyy": mm_yyyy,
                    "registration_mmyyyy": reg_str,
                    "reason": "Period is before registration month",
                }
            )
        else:
            valid.append(token)

    return valid, skipped


def registration_date_from_snapshot(snapshot: Optional[Dict[str, Any]]) -> Optional[str]:
    if not isinstance(snapshot, dict):
        return None
    identity = snapshot.get("identity")
    if not isinstance(identity, dict):
        return None
    return _clean_str(identity.get("registration_date"))


class ProfileCaptureModal:
    """Standalone modal with shimmer status for first-login profile capture."""

    def __init__(self, *, title: str = "Syncing Client Profile"):
        self.title = title
        self._events: "queue.Queue[Tuple[str, str]]" = queue.Queue()
        self._thread: Optional[threading.Thread] = None
        self._alive = False

    def start(self, subtitle: str = "Preparing secure profile sync...") -> None:
        if tk is None or ttk is None:
            return
        if self._thread and self._thread.is_alive():
            return
        self._alive = True

        def _run() -> None:
            tk_mod = cast(Any, tk)
            ttk_mod = cast(Any, ttk)

            root = tk_mod.Tk()
            root.withdraw()

            win = tk_mod.Toplevel(root)
            win.title(self.title)
            win.geometry("520x260")
            win.minsize(440, 220)
            win.configure(bg="#0f172a")
            win.attributes("-topmost", True)

            shell = tk_mod.Frame(win, bg="#111827", bd=0, highlightthickness=0)
            shell.pack(fill="both", expand=True, padx=14, pady=14)

            title_lbl = tk_mod.Label(
                shell,
                text="Client Profile Setup",
                fg="#f8fafc",
                bg="#111827",
                font=("Segoe UI Semibold", 16),
            )
            title_lbl.pack(anchor="w", padx=12, pady=(12, 2))

            sub_lbl = tk_mod.Label(
                shell,
                text=subtitle,
                fg="#93c5fd",
                bg="#111827",
                font=("Segoe UI", 10),
            )
            sub_lbl.pack(anchor="w", padx=12, pady=(0, 10))

            shimmer = ShimmerStatus(
                shell,
                text="Reading profile data...",
                background="#111827",
                foreground="#cbd5e1",
                shimmer_foreground="#ffffff",
                speed_px=10,
                interval_ms=16,
                glow_width_px=200,
                height=40,
            )
            shimmer.pack(fill="x", padx=12, pady=(6, 4))
            shimmer.start()

            progress = ttk_mod.Progressbar(shell, mode="indeterminate", length=300)
            progress.pack(fill="x", padx=12, pady=(8, 10))
            progress.start(10)

            detail_lbl = tk_mod.Label(
                shell,
                text="",
                fg="#d1d5db",
                bg="#111827",
                font=("Segoe UI", 9),
                justify="left",
                anchor="w",
            )
            detail_lbl.pack(fill="x", padx=12, pady=(0, 10))

            def _poll_queue() -> None:
                if not self._alive:
                    try:
                        progress.stop()
                        shimmer.stop()
                    except Exception:
                        pass
                    try:
                        win.destroy()
                    except Exception:
                        pass
                    try:
                        root.destroy()
                    except Exception:
                        pass
                    return

                try:
                    while True:
                        event, payload = self._events.get_nowait()
                        if event == "status":
                            shimmer.set_text(payload)
                        elif event == "detail":
                            detail_lbl.config(text=payload)
                        elif event == "success":
                            shimmer.set_text(payload or "Profile synced")
                            detail_lbl.config(text="Everything is ready for downloads.")
                            progress.stop()
                            win.after(750, self.close)
                        elif event == "error":
                            shimmer.set_text(payload or "Profile sync failed")
                            detail_lbl.config(text="Proceeding without blocking your workflow.")
                            progress.stop()
                            win.after(1200, self.close)
                except queue.Empty:
                    pass

                win.after(50, _poll_queue)

            win.after(80, _poll_queue)
            win.protocol("WM_DELETE_WINDOW", self.close)
            root.mainloop()

        self._thread = threading.Thread(target=_run, daemon=True)
        self._thread.start()

    def status(self, text: str) -> None:
        if self._alive:
            self._events.put(("status", str(text or "")))

    def detail(self, text: str) -> None:
        if self._alive:
            self._events.put(("detail", str(text or "")))

    def success(self, text: str = "Profile synced") -> None:
        if self._alive:
            self._events.put(("success", str(text or "Profile synced")))

    def error(self, text: str = "Profile sync failed") -> None:
        if self._alive:
            self._events.put(("error", str(text or "Profile sync failed")))

    def close(self) -> None:
        self._alive = False


def save_profile_snapshot(
    client_folder: Path,
    raw_profile: Dict[str, Any],
    *,
    source: Optional[Dict[str, str]] = None,
) -> Dict[str, Any]:
    profile = normalize_profile(raw_profile, source=source)
    client_folder = Path(client_folder)
    ensure_profile_layout(client_folder)
    latest_path = client_profile_path(client_folder.parent, client_folder.name)
    history_path = client_profile_history_path(client_folder.parent, client_folder.name)

    new_hash = profile.get("integrity", {}).get("content_sha256")
    old_hash = _read_latest_hash(latest_path)
    changed = bool(new_hash and new_hash != old_hash)

    latest_text = json.dumps(profile, ensure_ascii=False, separators=(",", ":"))
    _atomic_write_text(latest_path, latest_text)

    if changed:
        history_path.parent.mkdir(parents=True, exist_ok=True)
        line = json.dumps(profile, ensure_ascii=False, separators=(",", ":")) + "\n"
        with history_path.open("a", encoding="utf-8", newline="\n") as handle:
            handle.write(line)

    return {
        "latest_path": latest_path,
        "history_path": history_path,
        "changed": changed,
        "hash": new_hash,
    }


def load_profile_snapshot(client_folder: Path) -> Optional[Dict[str, Any]]:
    client_folder = Path(client_folder)
    ensure_profile_layout(client_folder)
    latest_path = client_profile_path(client_folder.parent, client_folder.name)
    if not latest_path.exists():
        return None
    try:
        data = json.loads(latest_path.read_text(encoding="utf-8"))
    except Exception:
        return None
    return data if isinstance(data, dict) else None


def benchmark_profile_store(iterations: int = 10000) -> Dict[str, float]:
    if iterations <= 0:
        raise ValueError("iterations must be > 0")

    sample = {
        "identity": {
            "gstin": "33ZZZCZ0000Z1Z8",
            "legal_name": "Demo User",
            "trade_name": "Demo Retail Store",
            "taxpayer_type": "Regular",
            "constitution_of_business": "Proprietorship",
            "registration_date": "22/04/2022",
            "status": "Active",
        },
        "jurisdiction": {
            "centre": "CBIC,Zone - CHENNAI",
            "state": "State - Tamil Nadu",
        },
        "compliance": {
            "compliance_rating": "NA",
            "field_visit_conducted": "No",
        },
        "activities": {
            "nature_of_business": ["Retail Business", "Wholesale Business"],
            "core_business_activity": "Trader - Retailer",
        },
        "contacts": {
            "promoters_partners": [
                {
                    "name": "Demo User",
                    "mobile": "0000000000",
                    "email": "demo@example.invalid",
                    "address": "Synthetic Test Location",
                }
            ],
            "authorized_signatories": [
                {
                    "name": "Demo User",
                    "mobile": "0000000000",
                    "email": "demo@example.invalid",
                    "address": "Synthetic Test Location",
                    "is_primary": True,
                }
            ],
            "gst_practitioner": {"name": "NA", "mobile": "NA", "email": "NA"},
        },
        "places_of_business": {
            "declared": [
                {
                    "type": "Principal",
                    "nature": "Retail Business",
                    "address": "Synthetic Test Location",
                    "specified_premises": "-",
                }
            ],
            "geocoded": [
                {
                    "type": "Principal Geocoded",
                    "nature": "Retail Business",
                    "address": "Synthetic Test Location",
                    "latitude": 0.0,
                    "longitude": 0.0,
                }
            ],
        },
        "other_business": {
            "within_state": [],
            "outside_state": [],
        },
    }

    raw_profiles: List[Dict[str, Any]] = []
    for i in range(iterations):
        profile = deepcopy(sample)
        if i % 3 == 0:
            profile["places_of_business"]["geocoded"] = []
        if i % 5 == 0:
            profile["contacts"]["gst_practitioner"] = None
        if i % 7 == 0:
            profile["identity"]["trade_name"] = None
        raw_profiles.append(profile)

    t0 = time.perf_counter()
    normalized = [normalize_profile(profile) for profile in raw_profiles]
    t1 = time.perf_counter()

    encoded = [json.dumps(doc, ensure_ascii=False, separators=(",", ":")) for doc in normalized]
    t2 = time.perf_counter()

    decoded = [json.loads(text) for text in encoded]
    t3 = time.perf_counter()

    if len(decoded) != iterations:
        raise RuntimeError("benchmark decode mismatch")

    normalize_seconds = t1 - t0
    encode_seconds = t2 - t1
    decode_seconds = t3 - t2
    total_seconds = t3 - t0

    return {
        "iterations": float(iterations),
        "normalize_seconds": normalize_seconds,
        "encode_seconds": encode_seconds,
        "decode_seconds": decode_seconds,
        "total_seconds": total_seconds,
        "normalize_per_sec": iterations / normalize_seconds,
        "encode_per_sec": iterations / encode_seconds,
        "decode_per_sec": iterations / decode_seconds,
        "overall_per_sec": iterations / total_seconds,
    }


def _format_benchmark_report(stats: Dict[str, float]) -> str:
    return (
        f"iterations={int(stats['iterations'])}\n"
        f"normalize: {stats['normalize_seconds']:.4f}s ({stats['normalize_per_sec']:.0f}/s)\n"
        f"encode:    {stats['encode_seconds']:.4f}s ({stats['encode_per_sec']:.0f}/s)\n"
        f"decode:    {stats['decode_seconds']:.4f}s ({stats['decode_per_sec']:.0f}/s)\n"
        f"overall:   {stats['total_seconds']:.4f}s ({stats['overall_per_sec']:.0f}/s)"
    )


def run_benchmark_cli(iterations: int = 10000) -> int:
    stats = benchmark_profile_store(iterations=iterations)
    print(_format_benchmark_report(stats))
    return 0


def _parse_iterations(argv: List[str]) -> int:
    if len(argv) < 2:
        return 10000
    try:
        value = int(argv[1])
    except Exception:
        return 10000
    return value if value > 0 else 10000


if __name__ == "__main__":
    import sys

    raise SystemExit(run_benchmark_cli(iterations=_parse_iterations(sys.argv)))
