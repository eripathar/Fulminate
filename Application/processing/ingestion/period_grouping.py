"""Group discovered files by MMYYYY using Apr-to-Mar fiscal ordering."""

from __future__ import annotations

from collections import defaultdict
from typing import Iterable

from ..core.models import FileRecord


def period_sort_key(period: str) -> tuple[int, int, str]:
    month = int(period[:2])
    year = int(period[2:])
    fy_year = year if month >= 4 else year - 1
    fiscal_month = month - 4 if month >= 4 else month + 8
    return (fy_year, fiscal_month, period)


def group_file_records_by_period(records: Iterable[FileRecord]) -> dict[str, list[FileRecord]]:
    grouped: dict[str, list[FileRecord]] = defaultdict(list)
    for record in records:
        if not record.period:
            continue
        grouped[record.period].append(record)

    ordered: dict[str, list[FileRecord]] = {}
    for period in sorted(grouped, key=period_sort_key):
        ordered[period] = sorted(
            grouped[period],
            key=lambda record: (
                int(record.metadata.get("mtime_ns", "0")),
                record.path.name.lower(),
                str(record.path).lower(),
            ),
        )
    return ordered
