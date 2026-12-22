from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any, Iterable, Optional, Sequence


_PORTAL_SUMMARY_RE = re.compile(r"^returns_r2b_.+_summary\.json$", re.IGNORECASE)
_PORTAL_PART_RE = re.compile(
    r"^returns_r2b_.+_(?!(?:0[1-9]|1[0-2])20\d{2}\.json$)(\d+|file\d+of\d+)\.json$",
    re.IGNORECASE,
)
_PORTAL_PART_TOKEN_RE = re.compile(
    r"_(?!(?:0[1-9]|1[0-2])20\d{2}\.json$)(\d+|file(\d+)of\d+)\.json$",
    re.IGNORECASE,
)
_MMYYYY_RE = re.compile(r"(0[1-9]|1[0-2])20\d{2}")

_SUMMARY_KEYS = ("itcsumm", "cpsumm", "cpSummRej")


def is_gstr2b_portal_split_json_name(filename: str) -> bool:
    name = str(filename or "").strip()
    return bool(_PORTAL_SUMMARY_RE.match(name) or _PORTAL_PART_RE.match(name))


def is_gstr2b_summary_json_name(filename: str) -> bool:
    return bool(_PORTAL_SUMMARY_RE.match(str(filename or "").strip()))


def is_gstr2b_detail_json_name(filename: str) -> bool:
    return bool(_PORTAL_PART_RE.match(str(filename or "").strip()))


def _normalize_period(raw_value: Any) -> str:
    value = str(raw_value or "").strip()
    if re.fullmatch(r"(0[1-9]|1[0-2])20\d{2}", value):
        return value
    match = re.fullmatch(r"(20\d{2})-(0[1-9]|1[0-2])", value)
    if match:
        return f"{match.group(2)}{match.group(1)}"
    return value


def _extract_period_from_name(filename: str) -> str:
    name = str(filename or "").strip()
    if len(name) >= 7 and name[:6].isdigit() and name[6] == "_":
        return name[:6]
    match = _MMYYYY_RE.search(name)
    return match.group(0) if match else ""


def _to_int(value: Any, default: int = 0) -> int:
    try:
        return int(value)
    except Exception:
        return default


def _payload_data(payload: dict) -> dict:
    data = payload.get("data", payload)
    if not isinstance(data, dict):
        raise ValueError("GSTR-2B JSON does not contain a valid object payload")
    return data


def extract_gstr2b_part_number(filename: str) -> int:
    name = str(filename or "").strip()
    if is_gstr2b_summary_json_name(name):
        return 0
    match = _PORTAL_PART_TOKEN_RE.search(name)
    if not match:
        return 0
    token = match.group(1)
    if token.isdigit():
        return int(token)
    numeric = match.group(2)
    return int(numeric or "0")


def inspect_gstr2b_json_payload(payload: dict, *, filename: str = "") -> dict[str, Any]:
    data = _payload_data(payload)
    normalized_name = str(filename or "").strip()
    period = _normalize_period(data.get("rtnprd") or data.get("fp") or _extract_period_from_name(normalized_name))
    gstin = str(data.get("gstin") or "").strip().upper()
    has_docdata = isinstance(data.get("docdata"), dict) and bool(data.get("docdata"))
    rejected_only = not data.get("docdata") and isinstance(data.get("docRejdata"), dict) and bool(data["docRejdata"])
    has_summary = any(isinstance(data.get(key), dict) and bool(data.get(key)) for key in _SUMMARY_KEYS)
    declared_filenum = max(1, _to_int(data.get("filenum"), default=1))
    declared_totfiles = max(1, _to_int(data.get("totfiles"), default=1))
    split_name = is_gstr2b_portal_split_json_name(normalized_name)
    split_kind = "summary" if is_gstr2b_summary_json_name(normalized_name) else "detail" if is_gstr2b_detail_json_name(normalized_name) else ""
    split_part_no = extract_gstr2b_part_number(normalized_name)

    if (has_docdata or rejected_only) and not split_name and declared_totfiles <= 1:
        classification = "full"
    elif has_docdata and has_summary and not split_name:
        classification = "full"
    elif has_summary and not has_docdata:
        classification = "summary"
    elif has_docdata:
        classification = "detail" if split_name or declared_totfiles > 1 else "full"
    else:
        classification = "invalid"

    return {
        "filename": normalized_name,
        "period": period,
        "gstin": gstin,
        "data": data,
        "payload": payload,
        "has_docdata": has_docdata,
        "has_summary": has_summary,
        "classification": classification,
        "declared_filenum": declared_filenum,
        "declared_totfiles": declared_totfiles,
        "is_split_name": split_name,
        "split_kind": split_kind,
        "split_part_no": split_part_no,
    }


def inspect_gstr2b_json_file(path: Path) -> dict[str, Any]:
    from Application.processing.source_files.read_files import load_source_json
    payload = load_source_json(path)
    info = inspect_gstr2b_json_payload(payload, filename=Path(path).name)
    info["path"] = Path(path)
    return info


def gstr2b_json_preference_key(path: Path, period: Optional[str]) -> tuple[int, float, str]:
    name = Path(path).name
    is_split = is_gstr2b_portal_split_json_name(name)
    period_match = bool(period) and name.startswith(f"{period}_GSTR2B_")
    canonical_score = 2 if period_match and not is_split else 1 if not is_split else 0
    try:
        mtime = Path(path).stat().st_mtime
    except Exception:
        mtime = 0.0
    return (canonical_score, float(mtime), name.lower())


def pick_preferred_gstr2b_json(
    candidates: Iterable[Path],
    *,
    period: Optional[str],
) -> Optional[Path]:
    chosen: Optional[Path] = None
    chosen_key: Optional[tuple[int, float, str]] = None

    for candidate in candidates:
        key = gstr2b_json_preference_key(candidate, period)
        if chosen is None or key > chosen_key:
            chosen = candidate
            chosen_key = key
    return chosen


def sort_gstr2b_json_paths(
    candidates: Iterable[Path],
    *,
    period: Optional[str] = None,
) -> list[Path]:
    def _sort_key(path: Path) -> tuple[int, int, float, str]:
        name = Path(path).name
        split_name = is_gstr2b_portal_split_json_name(name)
        if not split_name:
            bucket = 0
            part = 0
        elif is_gstr2b_summary_json_name(name):
            bucket = 1
            part = 0
        else:
            bucket = 2
            part = extract_gstr2b_part_number(name)
        try:
            mtime = Path(path).stat().st_mtime
        except Exception:
            mtime = 0.0
        if period and not split_name and name.startswith(f"{period}_GSTR2B_"):
            bucket = -1
        return (bucket, part, mtime, name.lower())

    return sorted({Path(candidate) for candidate in candidates}, key=_sort_key)


def has_gstr2b_split_files(candidates: Iterable[Path]) -> bool:
    return any(is_gstr2b_portal_split_json_name(Path(path).name) for path in candidates)


def _ensure_consistent_period_and_gstin(entries: Sequence[dict[str, Any]], expected_period: str = "") -> None:
    periods = {str(entry.get("period") or "").strip() for entry in entries if str(entry.get("period") or "").strip()}
    gstins = {str(entry.get("gstin") or "").strip().upper() for entry in entries if str(entry.get("gstin") or "").strip()}
    if expected_period:
        periods.add(str(expected_period).strip())
    if len(periods) > 1:
        raise ValueError(f"GSTR-2B files span multiple periods: {sorted(periods)}")
    if len(gstins) > 1:
        raise ValueError("GSTR-2B files belong to different clients.")


def describe_gstr2b_json_set(
    entries_or_paths: Sequence[dict[str, Any] | Path],
    *,
    expected_period: str = "",
) -> dict[str, Any]:
    entries: list[dict[str, Any]] = []
    for item in entries_or_paths:
        entries.append(item if isinstance(item, dict) else inspect_gstr2b_json_file(Path(item)))

    if not entries:
        return {
            "complete": False,
            "reason": "no_files",
            "entries": [],
            "has_split_files": False,
            "expected_period": expected_period,
        }

    _ensure_consistent_period_and_gstin(entries, expected_period=expected_period)

    full_entries = [entry for entry in entries if entry.get("classification") == "full" and not entry.get("is_split_name")]
    summary_entries = [entry for entry in entries if entry.get("classification") == "summary"]
    detail_entries = [entry for entry in entries if entry.get("classification") == "detail"]

    if full_entries:
        return {
            "complete": True,
            "reason": "full_single_file",
            "entries": entries,
            "full_entry": full_entries[-1],
            "has_split_files": has_gstr2b_split_files([Path(entry.get("path") or entry.get("filename") or "") for entry in entries if entry.get("path") or entry.get("filename")]),
            "expected_period": expected_period or str(full_entries[-1].get("period") or ""),
        }

    if not summary_entries:
        return {
            "complete": False,
            "reason": "missing_summary",
            "entries": entries,
            "has_split_files": True,
            "expected_period": expected_period,
        }

    declared_counts = {int(entry.get("declared_totfiles") or 1) for entry in entries if "totfiles" in (entry.get("data") or {})}
    declared_totfiles = max(declared_counts, default=len(detail_entries) + 1)
    expected_detail_count = max(1, declared_totfiles - 1)
    detail_count = len(detail_entries)
    numbers = [int(entry.get("split_part_no") or entry.get("declared_filenum") or 0) for entry in detail_entries]
    complete = (
        len(summary_entries) == 1 and len(declared_counts) <= 1
        and detail_count == expected_detail_count
        and sorted(numbers) == list(range(1, expected_detail_count + 1))
    )
    # A portal filename identifies a download set; never assemble across prefixes.
    prefixes = set()
    for entry in entries:
        name = str(entry.get("filename") or "").lower()
        if is_gstr2b_portal_split_json_name(name):
            prefixes.add(re.sub(r"_(summary|\d+|file\d+of\d+)\.json$", "", name))
        data = entry.get("data") or {}
        if "filenum" in data and entry in detail_entries and int(data["filenum"]) != int(entry.get("split_part_no") or data["filenum"]):
            complete = False
    if len(prefixes) > 1:
        complete = False
    return {
        "complete": complete,
        "reason": "split_complete" if complete else "missing_or_conflicting_parts",
        "entries": entries,
        "summary_entry": summary_entries[0],
        "detail_entries": detail_entries,
        "expected_total_files": declared_totfiles,
        "expected_detail_count": expected_detail_count,
        "detail_count": detail_count,
        "has_split_files": True,
        "expected_period": expected_period or str(summary_entries[0].get("period") or ""),
    }


def is_complete_gstr2b_json_set(
    entries_or_paths: Sequence[dict[str, Any] | Path],
    *,
    expected_period: str = "",
) -> bool:
    return bool(describe_gstr2b_json_set(entries_or_paths, expected_period=expected_period).get("complete"))


def combine_gstr2b_json_set(
    entries_or_paths: Sequence[dict[str, Any] | Path],
    *,
    expected_period: str = "",
) -> dict:
    entries: list[dict[str, Any]] = []
    for item in entries_or_paths:
        entries.append(item if isinstance(item, dict) else inspect_gstr2b_json_file(Path(item)))

    if not entries:
        raise ValueError("No GSTR-2B files supplied")

    _ensure_consistent_period_and_gstin(entries, expected_period=expected_period)
    description = describe_gstr2b_json_set(entries, expected_period=expected_period)
    full_entry = description.get("full_entry")
    if isinstance(full_entry, dict):
        return dict(full_entry.get("payload") or {})
    if not description.get("complete"):
        raise ValueError("GSTR-2B source parts are incomplete or conflicting. Import a complete download set.")

    summary_entry = description.get("summary_entry")
    if not isinstance(summary_entry, dict):
        raise ValueError("GSTR-2B file set does not contain a summary entry")

    detail_entries = sorted(
        [entry for entry in description.get("detail_entries") or [] if isinstance(entry, dict)],
        key=lambda entry: (
            int(entry.get("split_part_no") or entry.get("declared_filenum") or 0),
            str(entry.get("filename") or "").lower(),
        ),
    )
    if not detail_entries:
        raise ValueError("GSTR-2B split set does not contain any detail entries")

    base_data = dict(summary_entry.get("data") or {})
    merged_docdata: dict[str, list] = {}

    for entry in detail_entries:
        docdata = entry.get("data", {}).get("docdata", {})
        if isinstance(docdata, dict):
            for key, value in docdata.items():
                if not isinstance(value, list):
                    continue
                merged_docdata.setdefault(key, []).extend(value)
        for key, value in (entry.get("data") or {}).items():
            if key == "docdata" or key in base_data:
                continue
            base_data[key] = value

    base_data["docdata"] = merged_docdata
    period = _normalize_period(base_data.get("rtnprd") or base_data.get("fp") or expected_period)
    if period:
        base_data["rtnprd"] = period
        base_data["fp"] = period
    return {"data": base_data}
