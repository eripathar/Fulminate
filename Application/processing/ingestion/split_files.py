"""Identify and select preferred file sets for one discovered period."""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Sequence

from ..core.enums import SourceType
from ..core.models import FileRecord

_DETAIL_PART_RE = re.compile(r"_(\d+|file(\d+)of\d+)\.json$", re.IGNORECASE)


def _mtime_ns(record: FileRecord) -> int:
    return int(record.metadata.get("mtime_ns", "0"))


def _detail_order(record: FileRecord) -> tuple[int, str]:
    match = _DETAIL_PART_RE.search(record.path.name)
    if not match:
        return (0, record.path.name.lower())
    token = match.group(1)
    if token.isdigit():
        return (int(token), record.path.name.lower())
    numeric = match.group(2)
    return (int(numeric or "0"), record.path.name.lower())


@dataclass(frozen=True)
class SplitFileSet:
    period: str
    source_type: SourceType
    canonical_records: tuple[FileRecord, ...]
    summary_records: tuple[FileRecord, ...]
    detail_records: tuple[FileRecord, ...]

    @property
    def requires_merge(self) -> bool:
        return not self.canonical_records and bool(self.summary_records or self.detail_records)


def identify_split_file_set(records: Sequence[FileRecord]) -> SplitFileSet:
    if not records:
        raise ValueError("identify_split_file_set requires at least one record")
    period = str(records[0].period or "")
    source_type = records[0].source_type
    canonical: list[FileRecord] = []
    summaries: list[FileRecord] = []
    details: list[FileRecord] = []

    for record in records:
        split_kind = record.metadata.get("split_kind", "")
        if source_type == SourceType.GSTR2B and split_kind == "summary":
            summaries.append(record)
        elif source_type == SourceType.GSTR2B and split_kind == "detail":
            details.append(record)
        else:
            canonical.append(record)

    canonical.sort(key=lambda item: (_mtime_ns(item), item.path.name.lower()))
    summaries.sort(key=lambda item: (_mtime_ns(item), item.path.name.lower()))
    details.sort(key=_detail_order)
    return SplitFileSet(
        period=period,
        source_type=source_type,
        canonical_records=tuple(canonical),
        summary_records=tuple(summaries),
        detail_records=tuple(details),
    )


def select_primary_records(records: Sequence[FileRecord]) -> list[FileRecord]:
    """Return the logical file set a parser should consume for one period."""

    split_set = identify_split_file_set(records)
    if split_set.canonical_records:
        return [split_set.canonical_records[-1]]
    if split_set.requires_merge:
        selected: list[FileRecord] = []
        if split_set.summary_records:
            selected.append(split_set.summary_records[-1])
        selected.extend(split_set.detail_records)
        return selected
    return list(records)
