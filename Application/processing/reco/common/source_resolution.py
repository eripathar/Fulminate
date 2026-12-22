from __future__ import annotations

from datetime import date
from pathlib import Path
from typing import Callable

from Application.constants import MONTH_ABBR
from Application.processing.ingestion.discovery import scan_fy_downloads
from Application.processing.ingestion.periods import get_fy_periods


def build_books_reco_period_rows(
    *,
    download_dir: Path,
    gstin_folder: str,
    fy_options: list[str],
    status_key: str,
    default_selected_period: str | None = None,
) -> list[dict[str, object]]:
    def _previous_calendar_month_period(today_value: date) -> str:
        if today_value.month == 1:
            return f"12{today_value.year - 1}"
        return f"{today_value.month - 1:02d}{today_value.year}"

    selected_period = str(default_selected_period or _previous_calendar_month_period(date.today())).strip()
    rows: list[dict[str, object]] = []
    normalized_fys = list(dict.fromkeys(str(item).strip() for item in fy_options if str(item).strip()))
    for fy in sorted(normalized_fys, reverse=True):
        try:
            scan = scan_fy_downloads(download_dir, gstin_folder, fy)
        except Exception:
            scan = {}

        for period in get_fy_periods(fy):
            mm = period[:2]
            yyyy = period[2:]
            is_available = bool((scan.get(period) or {}).get(status_key))
            rows.append(
                {
                    "period": period,
                    "label": f"{MONTH_ABBR.get(mm, mm)} {yyyy[2:]}",
                    "status": "available" if is_available else "Not available",
                    "selected": period == selected_period,
                    "selectable": True,
                }
            )
    return rows


def find_latest_period_file(
    *,
    folder: Path,
    period: str,
    suffix: str,
    expected_identity: str = "",
    identity_loader: Callable[[Path], str] | None = None,
) -> Path | None:
    if not folder.exists():
        return None
    matches = [path for path in folder.glob(f"*{suffix}") if period in path.name]
    if not matches:
        return None
    sorted_matches = sorted(matches, key=lambda path: path.stat().st_mtime, reverse=True)
    if not expected_identity or identity_loader is None:
        return sorted_matches[0]
    expected_upper = str(expected_identity or "").strip().upper()
    for candidate in sorted_matches:
        try:
            identity = str(identity_loader(candidate) or "").strip().upper()
        except Exception:
            identity = ""
        if identity and identity == expected_upper:
            return candidate
    return None
