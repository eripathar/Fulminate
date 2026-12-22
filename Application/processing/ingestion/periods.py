from __future__ import annotations

import re

from Application.constants import PERIOD_MAX_YEAR, PERIOD_MIN_YEAR

_PERIOD_RE = re.compile(r"(0[1-9]|1[0-2])(20[12]\d)")


def get_fy_periods(fy: str) -> list[str]:
    """Return 12 MMYYYY period strings for a financial year like '2025-26'."""
    start_year = int(fy.split("-")[0])
    end_year = start_year + 1
    periods: list[str] = []
    for month in range(4, 13):
        periods.append(f"{month:02d}{start_year}")
    for month in range(1, 4):
        periods.append(f"{month:02d}{end_year}")
    return periods


def period_to_fy(period: str) -> str:
    """Convert MMYYYY period to FY string like '2025-26'."""
    month = int(period[:2])
    year = int(period[2:])
    fy_start = year if month >= 4 else year - 1
    return f"{fy_start}-{str(fy_start + 1)[2:]}"


def extract_period_from_name(filename: str) -> str | None:
    """Extract MMYYYY period from a filename. Returns None if not found."""
    if len(filename) >= 7 and filename[:6].isdigit() and filename[6] == "_":
        mm = filename[:2]
        yyyy = filename[2:6]
        if 1 <= int(mm) <= 12 and PERIOD_MIN_YEAR <= int(yyyy) <= PERIOD_MAX_YEAR:
            return filename[:6]

    match = _PERIOD_RE.search(filename)
    if match:
        period = match.group(0)
        mm = int(period[:2])
        yyyy = int(period[2:])
        if 1 <= mm <= 12 and PERIOD_MIN_YEAR <= yyyy <= PERIOD_MAX_YEAR:
            return period
    return None
