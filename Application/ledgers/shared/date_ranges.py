from __future__ import annotations

import calendar
from datetime import date
from typing import List, Optional, Tuple


def chunk_date_range(
    start: date,
    end: date,
    months_per_chunk: int = 1,
) -> List[Tuple[date, date]]:
    """Split [start, end] into consecutive calendar-aligned sub-ranges."""
    if months_per_chunk < 1:
        raise ValueError("months_per_chunk must be at least 1")

    chunks: List[Tuple[date, date]] = []
    cursor = start
    while cursor <= end:
        end_month = cursor.month + months_per_chunk - 1
        end_year = cursor.year
        while end_month > 12:
            end_month -= 12
            end_year += 1
        last_day = calendar.monthrange(end_year, end_month)[1]
        chunk_end = min(date(end_year, end_month, last_day), end)
        chunks.append((cursor, chunk_end))
        next_month = chunk_end.month + 1
        next_year = chunk_end.year
        if next_month > 12:
            next_month = 1
            next_year += 1
        cursor = date(next_year, next_month, 1)
    return chunks


def fy_from_date(value: date) -> str:
    if value.month >= 4:
        return f"{value.year}-{str(value.year + 1)[2:]}"
    return f"{value.year - 1}-{str(value.year)[2:]}"


def build_ledger_filename(prefix: str, start: date, end: date) -> str:
    return f"{str(prefix or '').strip()}_{start.strftime('%d%b%Y')}_{end.strftime('%d%b%Y')}.csv"


def month_period_bounds(
    period: str,
    *,
    registration_date: Optional[date] = None,
    today: Optional[date] = None,
) -> Optional[Tuple[date, date]]:
    token = str(period or "").strip()
    if len(token) != 6 or not token.isdigit():
        raise ValueError(f"Invalid period token: {period}")

    month = int(token[:2])
    year = int(token[2:])
    start = date(year, month, 1)
    end = date(year, month, calendar.monthrange(year, month)[1])

    if today and end > today:
        end = today

    if registration_date:
        if registration_date > end:
            return None
        if registration_date.year == year and registration_date.month == month and registration_date > start:
            start = registration_date

    if start > end:
        return None
    return start, end
