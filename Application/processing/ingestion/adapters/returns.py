"""Adapters for building registries from the app's download layout."""

from __future__ import annotations

from pathlib import Path
from typing import Sequence

from Application.path_layout import raw_return_type_dir

from ...core.enums import SourceType
from ...core.exceptions import IngestionError
from ..file_registry import build_file_registry
from ..period_grouping import period_sort_key

_RETURN_FOLDERS: dict[SourceType, str] = {
    SourceType.GSTR1: "GSTR1",
    SourceType.GSTR2B: "GSTR2B",
    SourceType.GSTR3B: "GSTR3B",
}


def _period_to_fy(period: str) -> str:
    month = int(period[:2])
    year = int(period[2:])
    fy_start = year if month >= 4 else year - 1
    return f"{fy_start}-{str(fy_start + 1)[2:]}"


def registry_from_downloads(
    *,
    base_dir: Path,
    gstin_folder: str,
    periods: Sequence[str],
    source_type: SourceType | str,
) -> dict[str, list]:
    resolved_source = source_type if isinstance(source_type, SourceType) else SourceType(str(source_type).strip().lower())
    return_folder = _RETURN_FOLDERS.get(resolved_source)
    if not return_folder:
        raise IngestionError(
            f"Unsupported download registry source: {resolved_source.value}",
            reason_code="INGESTION_UNSUPPORTED_SOURCE",
        )

    roots: list[Path] = []
    for period in sorted({str(period).strip() for period in periods if str(period).strip()}, key=period_sort_key):
        fy = _period_to_fy(period)
        for candidate in (
            raw_return_type_dir(Path(base_dir), gstin_folder, fy, return_folder),
            Path(base_dir) / str(gstin_folder) / fy / return_folder,
        ):
            if candidate.exists() and candidate not in roots:
                roots.append(candidate)

    if not roots:
        raise IngestionError(
            f"No download folders found for {resolved_source.value}",
            reason_code="INGESTION_NO_ROOTS",
            details={"gstin_folder": gstin_folder},
        )

    registry = build_file_registry(source_type=resolved_source, file_paths=[path for root in roots for path in root.iterdir()])
    requested = {str(period).strip() for period in periods if str(period).strip()}
    return {period: records for period, records in registry.items() if period in requested}
