from __future__ import annotations

import calendar
import json
import re
import shutil
from datetime import datetime
from pathlib import Path
from typing import Any, Optional

from Application.processing.ingestion.gstr2b_files import (
    combine_gstr2b_json_set,
    describe_gstr2b_json_set,
    inspect_gstr2b_json_payload,
)


def _derive_period_state(current_period: Optional[str]) -> tuple[Optional[str], Optional[str]]:
    token = str(current_period or "").strip()
    match = re.fullmatch(r"(0[1-9]|1[0-2])(20\d{2})", token)
    if not match:
        return None, None

    month = int(match.group(1))
    period_label = calendar.month_name[month]
    if month in (4, 5, 6):
        quarter = "Quarter 1 (Apr - Jun)"
    elif month in (7, 8, 9):
        quarter = "Quarter 2 (Jul - Sep)"
    elif month in (10, 11, 12):
        quarter = "Quarter 3 (Oct - Dec)"
    else:
        quarter = "Quarter 4 (Jan - Mar)"
    return quarter, period_label


def assert_period_state_set(session, context: str = "download_gstr2b") -> None:
    """Raise early if any period state required for GSTR2B is missing."""
    if getattr(session, "_current_fy", None):
        quarter, period_label = _derive_period_state(getattr(session, "_current_period", None))
        if quarter and not getattr(session, "_current_quarter", None):
            setattr(session, "_current_quarter", quarter)
        if period_label and not getattr(session, "_current_period_label", None):
            setattr(session, "_current_period_label", period_label)

    missing = [
        attr
        for attr in ("_current_fy", "_current_quarter", "_current_period_label")
        if not getattr(session, attr, None)
    ]
    if missing:
        raise RuntimeError(
            f"[{context}] Period state not initialised - missing: {missing}. "
            "Call set_period_and_search() before invoking this function."
        )


def fallback_filename(format_type: str, current_period: Optional[str]) -> str:
    """Generate a timestamped fallback filename when no suggested name is available."""
    timestamp = datetime.now().strftime("%Y%m%d_%H%M%S_%f")
    extension = "xlsx" if format_type.lower() == "excel" else "json"
    period_tag = (current_period or "").strip()
    period_part = f"_{period_tag}" if period_tag else ""
    return f"gstr2b{period_part}_{timestamp}.{extension}"


def build_canonical_json_name(period: str, *, now: Optional[datetime] = None) -> str:
    stamp = (now or datetime.now()).strftime("%d%m%Y")
    return f"{period}_GSTR2B_{stamp}.json"


def build_staging_raw_dir(base_dir: Path, period: str) -> Path:
    token = datetime.now().strftime("%Y%m%d_%H%M%S_%f")
    return Path(base_dir) / "raw" / f".staging_{period}_{token}"


def active_raw_dir(base_dir: Path, period: str) -> Path:
    return Path(base_dir) / "raw" / str(period)


def cleanup_path(path: Optional[Path]) -> None:
    if not path:
        return
    try:
        candidate = Path(path)
        if candidate.is_dir():
            shutil.rmtree(candidate, ignore_errors=True)
        elif candidate.exists():
            candidate.unlink(missing_ok=True)
    except Exception:
        pass


def portal_fallback_json_name(
    *,
    label: str,
    period: str,
    gstin: str = "",
    index: int = 0,
) -> str:
    normalized_label = str(label or "").strip().lower()
    safe_gstin = str(gstin or "").strip().upper() or "GSTIN"
    if "summary" in normalized_label:
        suffix = "summary"
    else:
        match = re.search(r"part\s*(\d+)", normalized_label)
        suffix = match.group(1) if match else str(index + 1)
    return f"returns_R2B_{safe_gstin}_{period}_{suffix}.json"


def load_json_file(filepath: Path) -> dict:
    with open(filepath, "r", encoding="utf-8") as handle:
        return json.load(handle)


def validate_downloaded_json_part(
    filepath: Path,
    *,
    expected_period: str,
    link_label: str,
    expected_gstin: str = "",
) -> dict:
    payload = load_json_file(filepath)
    info = inspect_gstr2b_json_payload(payload, filename=Path(filepath).name)
    data = info["data"]
    observed_period = str(info.get("period") or "")
    if observed_period and expected_period and observed_period != expected_period:
        raise ValueError(
            f"{filepath.name} belongs to period {observed_period}, expected {expected_period}"
        )

    has_docdata = bool(info.get("has_docdata"))
    has_summary = bool(info.get("has_summary"))
    normalized_label = str(link_label or "").strip().lower()

    if "summary" in normalized_label and not has_summary:
        raise ValueError(f"{filepath.name} does not contain summary data")
    if any(token in normalized_label for token in ("detail", "part")) and not has_docdata:
        raise ValueError(f"{filepath.name} does not contain detail data")
    if not has_docdata and not has_summary:
        raise ValueError(f"{filepath.name} does not contain recognizable GSTR-2B data")

    gstin = str(data.get("gstin") or "").strip().upper()
    if not gstin:
        raise ValueError("The downloaded GSTR-2B JSON is missing GSTIN metadata.")
    if expected_gstin and gstin != expected_gstin.strip().upper():
        raise ValueError("The downloaded GSTR-2B JSON belongs to a different GST registration.")

    out = dict(info)
    out.update(
        {
            "path": Path(filepath),
            "label": link_label,
            "payload": payload,
            "data": data,
            "gstin": gstin,
            "period": observed_period or expected_period,
            "has_docdata": has_docdata,
            "has_summary": has_summary,
        }
    )
    return out


def merge_downloaded_json_parts(downloads: list[dict], *, expected_period: str) -> dict:
    return combine_gstr2b_json_set(downloads, expected_period=expected_period)


def describe_downloaded_json_parts(downloads: list[dict], *, expected_period: str) -> dict:
    return describe_gstr2b_json_set(downloads, expected_period=expected_period)


def validate_downloaded_json_set(downloads: list[dict], *, expected_period: str) -> dict:
    description = describe_downloaded_json_parts(downloads, expected_period=expected_period)
    if not description.get("complete"):
        reason = str(description.get("reason") or "incomplete")
        raise RuntimeError(f"GSTR-2B JSON download incomplete: {reason}")
    return description


def promote_raw_json_download_set(
    *,
    base_dir: Path,
    period: str,
    staging_raw_dir: Path,
) -> Path:
    base_dir = Path(base_dir)
    raw_dir = active_raw_dir(base_dir, period)
    raw_dir.parent.mkdir(parents=True, exist_ok=True)

    if raw_dir.exists():
        shutil.rmtree(raw_dir, ignore_errors=True)
    shutil.move(str(staging_raw_dir), str(raw_dir))
    return raw_dir


def promote_json_download_set(
    *,
    base_dir: Path,
    period: str,
    staging_raw_dir: Path,
    staging_canonical_path: Path,
    canonical_name: str,
) -> tuple[Path, Path]:
    base_dir = Path(base_dir)
    raw_dir = active_raw_dir(base_dir, period)
    raw_dir.parent.mkdir(parents=True, exist_ok=True)
    canonical_path = base_dir / canonical_name

    if raw_dir.exists():
        shutil.rmtree(raw_dir, ignore_errors=True)
    shutil.move(str(staging_raw_dir), str(raw_dir))

    if canonical_path.exists():
        canonical_path.unlink(missing_ok=True)
    Path(staging_canonical_path).replace(canonical_path)
    return raw_dir, canonical_path
