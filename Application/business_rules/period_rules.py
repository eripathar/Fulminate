from __future__ import annotations

from datetime import date
from typing import Iterable, List, Optional, Sequence

from Application.constants import MONTH_ABBR

MONTH_NAMES_FY_ORDER = [
    "Apr", "May", "Jun", "Jul", "Aug", "Sep",
    "Oct", "Nov", "Dec", "Jan", "Feb", "Mar",
]

_MONTH_TO_NUM = {
    "Jan": 1,
    "Feb": 2,
    "Mar": 3,
    "Apr": 4,
    "May": 5,
    "Jun": 6,
    "Jul": 7,
    "Aug": 8,
    "Sep": 9,
    "Oct": 10,
    "Nov": 11,
    "Dec": 12,
}

_MONTH_NUMBER_TO_NAME = {
    1: "January",
    2: "February",
    3: "March",
    4: "April",
    5: "May",
    6: "June",
    7: "July",
    8: "August",
    9: "September",
    10: "October",
    11: "November",
    12: "December",
}

_VALID_FULL_QUARTERS = {
    "quarter 1 (apr - jun)": "Quarter 1 (Apr - Jun)",
    "quarter 2 (jul - sep)": "Quarter 2 (Jul - Sep)",
    "quarter 3 (oct - dec)": "Quarter 3 (Oct - Dec)",
    "quarter 4 (jan - mar)": "Quarter 4 (Jan - Mar)",
}


def month_name_to_number(name: str) -> int:
    key = str(name or "").strip().title()[:3]
    if key not in _MONTH_TO_NUM:
        raise ValueError(f"Invalid month name: {name}")
    return _MONTH_TO_NUM[key]


def month_number_to_short_name(month_number: int) -> str:
    token = f"{int(month_number):02d}"
    if token not in MONTH_ABBR:
        raise ValueError(f"Invalid month number: {month_number}")
    return MONTH_ABBR[token]


def month_number_to_full_name(month_number: int) -> str:
    month_name = _MONTH_NUMBER_TO_NAME.get(int(month_number))
    if month_name is None:
        raise ValueError(f"Invalid month number: {month_number}")
    return month_name


def mmyyyy(month_name: str, year: str) -> str:
    month_number = month_name_to_number(month_name)
    year_number = int(str(year).strip())
    return f"{month_number:02d}{year_number}"


def current_fy_start_year(today: Optional[date] = None) -> int:
    current = today or date.today()
    return current.year if current.month >= 4 else current.year - 1


def fy_label_from_start_year(fy_start_year: int) -> str:
    end_year = int(fy_start_year) + 1
    return f"{int(fy_start_year)}-{str(end_year)[2:]}"


def fy_start_year_from_label(fy: str) -> int:
    token = str(fy or "").strip()
    if not token:
        raise ValueError("Financial year is required")
    if token.isdigit():
        return int(token)
    return int(token.split("-")[0])


def period_to_fy(period: str) -> str:
    token = str(period or "").strip()
    if len(token) != 6 or not token.isdigit():
        raise ValueError(f"Invalid period: {period}")
    month = int(token[:2])
    year = int(token[2:])
    fy_start = year if month >= 4 else year - 1
    return fy_label_from_start_year(fy_start)


def get_fy_periods(fy_or_start_year: int | str) -> List[str]:
    fy_start_year = fy_start_year_from_label(str(fy_or_start_year))
    periods: List[str] = []
    for month in range(4, 13):
        periods.append(f"{month:02d}{fy_start_year}")
    for month in range(1, 4):
        periods.append(f"{month:02d}{fy_start_year + 1}")
    return periods


def periods_between(from_month: str, from_year: str, to_month: str, to_year: str) -> List[str]:
    start_month = month_name_to_number(from_month)
    end_month = month_name_to_number(to_month)
    start_year = int(str(from_year).strip())
    end_year = int(str(to_year).strip())

    start_key = (start_year, start_month)
    end_key = (end_year, end_month)
    if start_key > end_key:
        raise ValueError("From period must be before or equal to To period")

    output: List[str] = []
    current_year, current_month = start_year, start_month
    while (current_year, current_month) <= end_key:
        output.append(f"{current_month:02d}{current_year}")
        if current_month == 12:
            current_month = 1
            current_year += 1
        else:
            current_month += 1
    return output


def periods_between_tokens(from_period: str, to_period: str) -> List[str]:
    start = str(from_period or "").strip()
    end = str(to_period or "").strip()
    if len(start) != 6 or len(end) != 6 or not start.isdigit() or not end.isdigit():
        raise ValueError("from_period/to_period must be MMYYYY")

    start_month = int(start[:2])
    end_month = int(end[:2])
    start_year = int(start[2:])
    end_year = int(end[2:])
    if not (1 <= start_month <= 12 and 1 <= end_month <= 12):
        raise ValueError("from_period/to_period month must be between 01 and 12")

    start_key = (start_year, start_month)
    end_key = (end_year, end_month)
    if start_key > end_key:
        raise ValueError("from_period must be before or equal to to_period")

    output: List[str] = []
    current_year, current_month = start_year, start_month
    while (current_year, current_month) <= end_key:
        output.append(f"{current_month:02d}{current_year}")
        if current_month == 12:
            current_month = 1
            current_year += 1
        else:
            current_month += 1
    return output


def resolve_periods(
    period_type: str,
    from_month: str,
    from_year: str,
    to_month: str,
    to_year: str,
) -> List[str]:
    normalized_type = str(period_type or "").strip()
    if normalized_type == "Current FY":
        return get_fy_periods(current_fy_start_year())
    if normalized_type == "Previous FY":
        return get_fy_periods(current_fy_start_year() - 1)
    if normalized_type in {"Custom", "Selection"}:
        return periods_between(from_month, from_year, to_month, to_year)
    raise ValueError(f"Unsupported period type: {normalized_type}")


def sort_periods_fiscal(periods: Sequence[str]) -> List[str]:
    def _sort_key(period: str) -> tuple[int, int, str]:
        token = str(period or "").strip()
        if len(token) == 6 and token.isdigit():
            month = int(token[:2])
            year = int(token[2:])
            fy_year = year if month >= 4 else year - 1
            fy_month = month - 4 if month >= 4 else month + 8
            return fy_year, fy_month, token
        return (9999, 9999, token)

    unique = {str(period).strip() for period in periods if str(period).strip()}
    return sorted(unique, key=_sort_key)


def format_period_label(period: str) -> str:
    token = str(period or "").strip()
    if len(token) == 6 and token.isdigit():
        return f"{MONTH_ABBR.get(token[:2], token[:2])} {token[4:]}"
    return token


def quarter_label_for_month(month: int) -> str:
    if month in (4, 5, 6):
        return "Quarter 1 (Apr - Jun)"
    if month in (7, 8, 9):
        return "Quarter 2 (Jul - Sep)"
    if month in (10, 11, 12):
        return "Quarter 3 (Oct - Dec)"
    return "Quarter 4 (Jan - Mar)"


def mmyyyy_to_browser_period(period: str) -> Optional[str]:
    token = str(period or "").strip()
    if len(token) != 6 or not token.isdigit():
        return None

    month = int(token[:2])
    year = int(token[2:])
    month_name = _MONTH_NUMBER_TO_NAME.get(month)
    if month_name is None:
        return None

    fy_start = year if month >= 4 else year - 1
    fy = fy_label_from_start_year(fy_start)
    quarter = quarter_label_for_month(month)
    return f"{fy}_{quarter}_{month_name}"


def normalize_browser_period_token(period: str) -> Optional[str]:
    token = str(period or "").strip()
    if not token:
        return None

    normalized = mmyyyy_to_browser_period(token)
    if normalized:
        return normalized

    parts = token.split("_")
    if len(parts) != 3:
        return None

    fy, quarter, month = (part.strip() for part in parts)
    if not fy or not quarter or not month:
        return None

    try:
        fy_start_year_from_label(fy)
    except Exception:
        return None

    quarter_token = str(quarter or "").strip()
    quarter_lower = quarter_token.lower()
    if quarter_lower in _VALID_FULL_QUARTERS:
        quarter_token = _VALID_FULL_QUARTERS[quarter_lower]
    elif quarter_lower in {"q1", "1"}:
        quarter_token = "Quarter 1 (Apr - Jun)"
    elif quarter_lower in {"q2", "2"}:
        quarter_token = "Quarter 2 (Jul - Sep)"
    elif quarter_lower in {"q3", "3"}:
        quarter_token = "Quarter 3 (Oct - Dec)"
    elif quarter_lower in {"q4", "4"}:
        quarter_token = "Quarter 4 (Jan - Mar)"
    else:
        return None

    if str(month).isdigit():
        try:
            month_token = month_number_to_full_name(int(month))
        except Exception:
            return None
    else:
        try:
            month_token = month_number_to_full_name(month_name_to_number(month))
        except Exception:
            return None

    return f"{fy}_{quarter_token}_{month_token}"


def browser_period_to_mmyyyy(period: str) -> Optional[str]:
    token = str(period or "").strip()
    if len(token) == 6 and token.isdigit():
        return token

    parts = token.split("_")
    if len(parts) != 3:
        return None

    fy, _quarter, month = parts
    try:
        from Application.processing.download_io import period_from_fy_month

        return period_from_fy_month(fy, month)
    except Exception:
        return None


def format_period_segments(periods: Sequence[str]) -> str:
    sorted_periods = sort_periods_fiscal(periods)
    if not sorted_periods:
        return ""
    if len(sorted_periods) == 1:
        token = sorted_periods[0]
        return f"{MONTH_ABBR.get(token[:2], token[:2])} {token[2:]}"
    if len(sorted_periods) == 2:
        return ", ".join(f"{MONTH_ABBR.get(period[:2], period[:2])} {period[2:]}" for period in sorted_periods)

    segments: List[str] = []
    current_segment: List[str] = []
    for period in sorted_periods:
        if not current_segment:
            current_segment = [period]
            continue
        previous = current_segment[-1]
        previous_month = int(previous[:2])
        previous_year = int(previous[2:])
        next_month = previous_month + 1
        next_year = previous_year
        if next_month == 13:
            next_month = 1
            next_year += 1
        if period == f"{next_month:02d}{next_year}":
            current_segment.append(period)
            continue
        segments.append(_format_period_segment(current_segment))
        current_segment = [period]
    if current_segment:
        segments.append(_format_period_segment(current_segment))
    return ", ".join(segments)


def _format_period_segment(segment: Iterable[str]) -> str:
    values = list(segment)
    if len(values) == 1:
        period = values[0]
        return f"{MONTH_ABBR.get(period[:2], period[:2])} {period[2:]}"
    if len(values) == 2:
        return ", ".join(f"{MONTH_ABBR.get(period[:2], period[:2])} {period[2:]}" for period in values)
    start = values[0]
    end = values[-1]
    return (
        f"{MONTH_ABBR.get(start[:2], start[:2])} {start[2:]} "
        f"to {MONTH_ABBR.get(end[:2], end[:2])} {end[2:]}"
    )
