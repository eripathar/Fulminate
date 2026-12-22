"""Build portable period-keyed file registries from paths or directories."""

from __future__ import annotations

import hashlib
import re
from pathlib import Path
from typing import Iterable, Sequence

from Application.constants import GSTIN_PATTERN, PERIOD_MAX_YEAR, PERIOD_MIN_YEAR

from ..core.enums import SourceType
from ..core.exceptions import IngestionError
from ..core.models import FileRecord
from .period_grouping import group_file_records_by_period

_PERIOD_RE = re.compile(r"(0[1-9]|1[0-2])(20[12]\d)")
_GSTIN_RE = re.compile(GSTIN_PATTERN)
_GSTR2B_SUMMARY_RE = re.compile(r"^returns_r2b_.+_summary\.json$", re.IGNORECASE)
_GSTR2B_DETAIL_RE = re.compile(r"^returns_r2b_.+_(\d+|file\d+of\d+)\.json$", re.IGNORECASE)

_ALLOWED_SUFFIXES: dict[SourceType, tuple[str, ...]] = {
    SourceType.GSTR1: (".zip",),
    SourceType.GSTR2B: (".json",),
    SourceType.GSTR3B: (".json",),
    SourceType.EWB: (".csv", ".xls", ".xlsx", ".tar", ".gz"),
    SourceType.EINVOICE: (".xls", ".xlsx"),
}


def _coerce_source_type(source_type: SourceType | str) -> SourceType:
    if isinstance(source_type, SourceType):
        return source_type
    return SourceType(str(source_type).strip().lower())


def _period_to_fy(period: str) -> str:
    month = int(period[:2])
    year = int(period[2:])
    fy_start = year if month >= 4 else year - 1
    return f"{fy_start}-{str(fy_start + 1)[2:]}"


def _extract_period(filename: str) -> str | None:
    name = str(filename or "").strip()
    if len(name) >= 7 and name[:6].isdigit() and name[6] == "_":
        month = int(name[:2])
        year = int(name[2:6])
        if 1 <= month <= 12 and PERIOD_MIN_YEAR <= year <= PERIOD_MAX_YEAR:
            return name[:6]
    match = _PERIOD_RE.search(name)
    if not match:
        return None
    period = match.group(0)
    month = int(period[:2])
    year = int(period[2:])
    if 1 <= month <= 12 and PERIOD_MIN_YEAR <= year <= PERIOD_MAX_YEAR:
        return period
    return None


def _extract_gstin(path: Path) -> str | None:
    for part in path.parts:
        token = str(part).split("_", 1)[0].upper()
        if _GSTIN_RE.fullmatch(token):
            return token
    return None


def _split_metadata(path: Path, source_type: SourceType, period: str | None) -> tuple[bool, str | None, str | None]:
    if source_type != SourceType.GSTR2B:
        return (False, None, None)
    name = path.name
    if _GSTR2B_SUMMARY_RE.match(name):
        return (True, f"gstr2b:{period or 'unknown'}", "summary")
    if _GSTR2B_DETAIL_RE.match(name):
        return (True, f"gstr2b:{period or 'unknown'}", "detail")
    return (False, None, None)


def _build_file_id(source_type: SourceType, path: Path) -> str:
    digest = hashlib.sha1(f"{source_type.value}:{path.resolve()}".encode("utf-8")).hexdigest()
    return digest[:20]


def _iter_input_paths(
    *,
    directory_path: Path | None,
    file_paths: Sequence[Path] | None,
    allowed_suffixes: tuple[str, ...],
) -> list[Path]:
    discovered: list[Path] = []
    seen: set[Path] = set()

    def _maybe_add(candidate: Path) -> None:
        resolved = candidate.expanduser().resolve()
        if resolved in seen or not resolved.is_file():
            return
        if allowed_suffixes and resolved.suffix.lower() not in allowed_suffixes:
            return
        seen.add(resolved)
        discovered.append(resolved)

    if directory_path is not None:
        root = Path(directory_path).expanduser().resolve()
        if not root.exists():
            raise IngestionError(
                f"Ingestion directory not found: {root}",
                reason_code="INGESTION_DIR_MISSING",
            )
        for candidate in sorted(root.rglob("*")):
            _maybe_add(candidate)

    for supplied in file_paths or ():
        _maybe_add(Path(supplied))

    return discovered


def build_file_registry(
    *,
    source_type: SourceType | str,
    directory_path: Path | None = None,
    file_paths: Sequence[Path] | None = None,
    parser_hint: str | None = None,
    record_source: str = "filesystem",
) -> dict[str, list[FileRecord]]:
    """Return discovered files grouped by period."""

    resolved_source = _coerce_source_type(source_type)
    allowed_suffixes = _ALLOWED_SUFFIXES.get(resolved_source, ())
    paths = _iter_input_paths(
        directory_path=directory_path,
        file_paths=file_paths,
        allowed_suffixes=allowed_suffixes,
    )
    if not paths:
        raise IngestionError(
            f"No matching files found for {resolved_source.value}",
            reason_code="INGESTION_NO_FILES",
            details={"source_type": resolved_source.value},
        )

    records: list[FileRecord] = []
    for path in paths:
        period = _extract_period(path.name)
        if not period:
            continue
        is_split_part, split_group, split_kind = _split_metadata(path, resolved_source, period)
        try:
            stat = path.stat()
        except OSError as exc:
            raise IngestionError(
                f"Cannot read file metadata: {path}",
                reason_code="INGESTION_STAT_FAILED",
                details={"path": str(path)},
            ) from exc
        metadata = {
            "filename": path.name,
            "suffix": path.suffix.lower(),
            "size_bytes": str(stat.st_size),
            "mtime_ns": str(getattr(stat, "st_mtime_ns", int(stat.st_mtime * 1_000_000_000))),
        }
        if split_kind:
            metadata["split_kind"] = split_kind
        records.append(
            FileRecord(
                file_id=_build_file_id(resolved_source, path),
                path=path,
                source_type=resolved_source,
                period=period,
                fy=_period_to_fy(period),
                gstin=_extract_gstin(path),
                gstin_folder=next((part for part in path.parts if _GSTIN_RE.match(str(part).split("_", 1)[0].upper())), None),
                record_source=record_source,
                parser_hint=parser_hint,
                is_split_part=is_split_part,
                split_group=split_group,
                metadata=metadata,
            )
        )

    if not records:
        raise IngestionError(
            f"No period-tagged files found for {resolved_source.value}",
            reason_code="INGESTION_NO_PERIODS",
        )
    return group_file_records_by_period(records)
