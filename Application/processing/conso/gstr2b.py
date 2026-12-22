from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Dict, List, Mapping, Optional, Sequence, Tuple, Union

from loguru import logger
from Application.processing.source_files.read_files import raw_file_run

from Application.processing.clients.folders import extract_gstin_from_folder


@dataclass(frozen=True)
class MissingTwoBDataError(Exception):
    missing_periods: Tuple[str, ...]
    source_mode: str

    def __str__(self) -> str:
        periods = ", ".join(self.missing_periods)
        return f"2B data missing for period(s): {periods}"


def _normalize_source_mode(source_mode: str) -> str:
    value = str(source_mode or "ask").strip().lower()
    if value in {"duckdb", "db", "database"}:
        return "json"
    if value in {"json", "filesystem", "fs"}:
        return "json"
    return "ask"


def _report(msg: str, progress_callback: Optional[Callable[[str], None]]) -> None:
    logger.info(msg)
    if progress_callback:
        progress_callback(msg)






def _resolve_execution_source(*, base_dir: Path, gstin_folder: str, periods: Sequence[str], source_mode: str, db_path: Optional[Path], progress_callback: Optional[Callable[[str], None]], allow_missing_periods: bool, validate_selected: Callable[..., None] | None = None) -> str:
    if validate_selected is None:
        from Application.processing.exporters.returns.shared import find_gstr2b_json_sets
        files = find_gstr2b_json_sets(base_dir, gstin_folder, list(periods), complete_only=True)
    else:
        from Application.processing.source_files.select_files import select_files
        selected = select_files(base_dir, gstin_folder, list(periods), "GSTR2B", "json")
        files = selected.files
        for period, paths in files.items():
            for path in paths:
                validate_selected(selected.validated[path].payload, period=period, source=path.name)
    missing = [period for period in periods if period not in files]
    if missing and not allow_missing_periods:
        raise MissingTwoBDataError(tuple(missing), "filesystem")
    return "filesystem"


@raw_file_run
def collect_gstr2b_conso_rows(
    base_dir: Path,
    gstin_folder: str,
    periods: List[str],
    progress_callback: Optional[Callable[[str], None]] = None,
    *,
    db_path: Optional[Path] = None,
    source_mode: str = "ask",
    allow_missing_periods: bool = False,
    return_source: bool = False,
    return_diagnostics: bool = False,
    validate_selected: Callable[..., None] | None = None,
    preserve_document_identity: bool = False,
) -> Union[List[dict], Tuple[List[dict], str], Tuple[List[dict], List[dict]], Tuple[List[dict], str, List[dict]]]:
    from Application.processing.exporters.returns.gstr2b_conso import collect_gstr2b_conso_rows as _legacy_collect

    execution_source = _resolve_execution_source(
        base_dir=base_dir,
        gstin_folder=gstin_folder,
        periods=periods,
        source_mode=source_mode,
        db_path=db_path,
        progress_callback=progress_callback,
        allow_missing_periods=allow_missing_periods,
        validate_selected=validate_selected,
    )

    return _legacy_collect(
        base_dir=base_dir,
        gstin_folder=gstin_folder,
        periods=periods,
        progress_callback=progress_callback,
        db_path=db_path,
        source=execution_source,
        return_source=return_source,
        return_diagnostics=return_diagnostics,
        preserve_document_identity=preserve_document_identity,
    )


@raw_file_run
def export_gstr2b_conso(
    base_dir: Path,
    gstin_folder: str,
    periods: List[str],
    progress_callback: Optional[Callable[[str], None]] = None,
    *,
    db_path: Optional[Path] = None,
    source_mode: str = "ask",
    allow_missing_periods: bool = False,
    return_source: bool = False,
    hide_zero_rows: bool = False,
    hide_cess_column: bool = False,
    amendment_mode: str = "final",
    amendment_trace_rows: Sequence[Mapping[str, object]] = (),
    searched_amendment_periods: Sequence[str] = (),
    output_path_callback: Optional[Callable[[Path], None]] = None,
    include_first_row_subtotals: bool = False,
    include_type_slicer: bool = False,
    hide_empty_amendment_columns: bool = True,
    filed_3b_root: Path | None = None,
    sysgen_records=None,
    validation_result=None,
) -> Union[Optional[Path], Tuple[Optional[Path], str]]:
    from Application.processing.exporters.returns.gstr2b_conso import export_gstr2b_conso as _legacy_export

    execution_source = _resolve_execution_source(
        base_dir=base_dir,
        gstin_folder=gstin_folder,
        periods=periods,
        source_mode=source_mode,
        db_path=db_path,
        progress_callback=progress_callback,
        allow_missing_periods=allow_missing_periods,
    )

    return _legacy_export(
        base_dir=base_dir,
        gstin_folder=gstin_folder,
        periods=periods,
        progress_callback=progress_callback,
        db_path=db_path,
        source=execution_source,
        return_source=return_source,
        hide_zero_rows=hide_zero_rows,
        hide_cess_column=hide_cess_column,
        amendment_mode=amendment_mode,
        amendment_trace_rows=amendment_trace_rows,
        searched_amendment_periods=searched_amendment_periods,
        output_path_callback=output_path_callback,
        include_first_row_subtotals=include_first_row_subtotals,
        include_type_slicer=include_type_slicer,
        hide_empty_amendment_columns=hide_empty_amendment_columns,
        filed_3b_root=filed_3b_root,
        sysgen_records=sysgen_records,
        validation_result=validation_result,
    )
