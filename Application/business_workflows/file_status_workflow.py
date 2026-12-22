from __future__ import annotations

from datetime import date
from pathlib import Path
from typing import Dict, Iterable, List, Optional, Sequence, Set, Tuple

from Application.business_records.file_status_records import (
    FileStatusCellRecord,
    FileStatusPeriodRowRecord,
    FileStatusSectionRecord,
    FileStatusSnapshot,
)
from Application.business_rules.period_rules import format_period_label, get_fy_periods, period_to_fy
from Application.file_status_catalog import DATABASE_STATUS_KEYS, FILE_STATUS_KEYS


def get_status_periods(today: Optional[date], existing_fys: Iterable[str]) -> List[str]:
    current = today or date.today()
    current_start = current.year if current.month >= 4 else current.year - 1
    earliest_start = current_start - 2
    for fy in existing_fys:
        try:
            fy_start = int(str(fy).split("-")[0])
        except Exception:
            continue
        if fy_start < earliest_start:
            earliest_start = fy_start

    periods: List[str] = []
    for fy_start in range(earliest_start, current_start + 1):
        periods.extend(get_fy_periods(fy_start))
    return periods


def normalize_status_source(source: str) -> str:
    # Preserve old settings aliases while all availability is based on originals.
    return "files"


def status_key_enabled_for_source(status_key: str, source_mode: str) -> bool:
    normalized_source = normalize_status_source(source_mode)
    if normalized_source != "database":
        return True
    return status_key in DATABASE_STATUS_KEYS


def filter_selections_for_source(
    selected_cells: Set[Tuple[str, str]],
    source_mode: str,
) -> Set[Tuple[str, str]]:
    if normalize_status_source(source_mode) != "database":
        return set(selected_cells)
    return {(period, key) for period, key in selected_cells if key in DATABASE_STATUS_KEYS}


def fetch_status_data_from_database(*, download_root: Path, gstin: str, periods: Sequence[str]) -> Dict[str, Dict[str, bool]]:
    """Compatibility entry point: legacy database settings select raw originals."""
    from Application.processing.clients.folders import resolve_existing_folder_for_gstin
    from Application.processing.source_files.select_files import select_files
    folder = resolve_existing_folder_for_gstin(download_root, gstin)
    output = {str(period): {key: False for key in FILE_STATUS_KEYS} for period in periods}
    if not folder:
        return output
    for kind, column in (("GSTR1", "GSTR1_zip"), ("GSTR2B", "GSTR2B_json"), ("GSTR3B", "GSTR3B_json")):
        chosen = select_files(download_root, folder, list(periods), kind, "json", register=False)
        for period in chosen.files:
            if period in output:
                output[period][column] = True
    return output


def build_file_status_snapshot(
    *,
    all_data: Dict[str, Dict[str, bool]],
    periods: Sequence[str],
    source_mode: str,
    selected_cells: Set[Tuple[str, str]],
) -> FileStatusSnapshot:
    enabled_by_key = {
        key: status_key_enabled_for_source(key, source_mode)
        for key in FILE_STATUS_KEYS
    }
    has_downloads = any(
        any(availability.get(key, False) for key in FILE_STATUS_KEYS)
        for availability in all_data.values()
    )
    if not has_downloads:
        return FileStatusSnapshot(source_mode=normalize_status_source(source_mode), sections=[])

    sections: List[FileStatusSectionRecord] = []
    current_fy: Optional[str] = None
    current_rows: List[FileStatusPeriodRowRecord] = []
    for period in reversed(list(periods)):
        fy = period_to_fy(period)
        if current_fy is None:
            current_fy = fy
        if fy != current_fy:
            sections.append(FileStatusSectionRecord(fy=current_fy, rows=current_rows))
            current_fy = fy
            current_rows = []

        availability = all_data.get(period, {})
        cells = {
            key: FileStatusCellRecord(
                enabled=enabled_by_key[key],
                available=bool(availability.get(key, False)),
                selected=(period, key) in selected_cells,
            )
            for key in FILE_STATUS_KEYS
        }
        current_rows.append(
            FileStatusPeriodRowRecord(
                period=period,
                period_label=format_period_label(period),
                fy=fy,
                cells=cells,
            )
        )
    if current_fy is not None:
        sections.append(FileStatusSectionRecord(fy=current_fy, rows=current_rows))

    return FileStatusSnapshot(source_mode=normalize_status_source(source_mode), sections=sections)
