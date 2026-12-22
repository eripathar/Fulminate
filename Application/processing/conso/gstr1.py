from __future__ import annotations
from Application.excel_metadata import save_export

from datetime import datetime
from Application.processing.source_files.read_files import raw_file_run
from pathlib import Path
from typing import Callable, List, Optional, Tuple, Union, cast

from loguru import logger
from openpyxl import Workbook

from Application.path_layout import consos_dir
from Application.processing.exporters.returns.returns_export import export_returns
from Application.processing.exporters.returns.shared import (
    filename_fy_tag,
    find_json_files,
    find_pdf_files,
    next_export_path,
    period_sort_key,
)
from Application.processing.exporters.returns.shared import _load_gstr1_json_from_zip as load_gstr1_json_from_zip
from Application.processing.validation.gstr1_pdf.artifacts import (
    extract_gstr1_pdf_validation_artifacts,
    extract_gstr1_zip_validation_artifacts,
)
from Application.processing.validation.gstr1_pdf.models import GSTR1ValidationWorkbookSummary
from Application.processing.validation.gstr1_pdf.workbook import write_gstr1_validation_sheet
from Application.processing.validation.gstr1_pdf.conso_formulas import (
    TABLE_10,
    apply_live_conso_formulas,
    apply_static_conso_values,
)
from Application.processing.exporters.returns.gstr1_conso_rows import GSTR1_SHEET_COLUMNS, apply_gstr1_workbook_format
from Application.processing.validation.gstr1_pdf.rows import (
    build_gstr1_validation_rows,
    summarize_gstr1_validation_rows,
)

def _build_period_validation_rows(
    *,
    period: str,
    zip_path: Optional[Path],
    pdf_path: Optional[Path],
    tolerance: float,
    pdf_artifact_loader,
    zip_artifact_loader,
    row_builder,
) -> List[dict]:
    if zip_path is None:
        return row_builder(period, None, None, tolerance=tolerance, error="ZIP missing")

    payload = load_gstr1_json_from_zip(zip_path)
    zip_artifacts = zip_artifact_loader(payload)
    if pdf_path is None:
        return row_builder(
            period,
            None,
            zip_artifacts.metrics,
            zip_metadata=zip_artifacts.metadata,
            tolerance=tolerance,
            error="PDF missing",
        )

    pdf_artifacts = pdf_artifact_loader(pdf_path)
    rows = row_builder(
        period,
        pdf_artifacts.metrics,
        zip_artifacts.metrics,
        pdf_metadata=pdf_artifacts.metadata,
        zip_metadata=zip_artifacts.metadata,
        tolerance=tolerance,
    )
    if payload.get("b2csa") and not any((row["table"], row["particulars"]) == TABLE_10 for row in rows):
        pdf_values = pdf_artifacts.metrics.get(TABLE_10, {})
        rows.append({
            "month": period, "table": TABLE_10[0], "particulars": TABLE_10[1],
            **{f"pdf_{key}": value for key, value in pdf_values.items() if value is not None},
        })
    return rows


def _export_gstr1_conso_impl(
    *,
    base_dir: Path,
    gstin_folder: str,
    periods: List[str],
    progress_callback: Optional[Callable[[str], None]],
    db_path: Optional[Path],
    source: str,
    return_source: bool,
    pdf_artifact_loader,
    zip_artifact_loader,
    row_builder,
    row_summarizer,
    include_first_row_subtotals: bool,
    gstr1_validation_mode: str,
    gstr1_zero_rows: str,
    gstr1_zero_columns: str,
    gstr1_originals_dir: Optional[Path],
    failed_periods: Optional[dict[str, list[str]]],
) -> Union[Optional[Path], Tuple[Optional[Path], str, GSTR1ValidationWorkbookSummary]]:
    def _report(message: str) -> None:
        logger.info(message)
        if progress_callback:
            progress_callback(message)

    sorted_periods = sorted(periods, key=period_sort_key)
    export_result = export_returns(
        base_dir=base_dir,
        gstin_folder=gstin_folder,
        periods=sorted_periods,
        return_types=["GSTR1"],
        progress_callback=progress_callback,
        db_path=db_path,
        source=source,
        return_sources=True,
        include_first_row_subtotals=include_first_row_subtotals,
        gstr1_zero_rows=gstr1_zero_rows,
        gstr1_zero_columns=gstr1_zero_columns,
        gstr1_originals_dir=gstr1_originals_dir,
        failed_periods=failed_periods,
    )
    created_files, sources = cast(Tuple[List[Path], dict[str, str]], export_result)
    workbook_path = created_files[0] if created_files else None
    source_desc = sources.get("GSTR1", "filesystem")

    if workbook_path is None:
        output_dir = consos_dir(base_dir, gstin_folder)
        output_dir.mkdir(parents=True, exist_ok=True)
        workbook_path = next_export_path(
            output_dir=output_dir,
            return_type="GSTR1",
            fy_tag=filename_fy_tag(sorted_periods),
            date_tag=datetime.now().strftime("%d%m%Y"),
        )
        workbook = Workbook()
        workbook.remove(workbook.active)
        for sheet_name, headers in GSTR1_SHEET_COLUMNS.items():
            worksheet = workbook.create_sheet(sheet_name)
            worksheet.append(headers)
        apply_gstr1_workbook_format(workbook, include_first_row_subtotals=include_first_row_subtotals)
        save_export(workbook, workbook_path, 'conso', folder=gstin_folder, periods=periods, base_dir=base_dir)
        _report("GSTR1 validation conso: no source workbook created; generated validation shell workbook")

    zip_files = find_json_files(base_dir, gstin_folder, sorted_periods, "GSTR1")
    pdf_files = find_pdf_files(base_dir, gstin_folder, sorted_periods, "GSTR1")

    rows: List[dict] = []
    for period in sorted_periods:
        rows.extend(
            _build_period_validation_rows(
                period=period,
                zip_path=zip_files.get(period),
                pdf_path=pdf_files.get(period),
                tolerance=1.0,
                pdf_artifact_loader=pdf_artifact_loader,
                zip_artifact_loader=zip_artifact_loader,
                row_builder=row_builder,
            )
        )

    apply_static_conso_values(workbook_path, rows, tolerance=1.0)
    summary = row_summarizer(rows)
    write_gstr1_validation_sheet(workbook_path, rows)
    if gstr1_validation_mode == "live_formulas":
        apply_live_conso_formulas(workbook_path, tolerance=1.0)

    if return_source:
        return workbook_path, source_desc, summary
    return workbook_path


@raw_file_run
def export_gstr1_conso(
    base_dir: Path,
    gstin_folder: str,
    periods: List[str],
    progress_callback: Optional[Callable[[str], None]] = None,
    *,
    db_path: Optional[Path] = None,
    source: str = "auto",
    return_source: bool = False,
    include_first_row_subtotals: bool = False,
    gstr1_validation_mode: str = "live_formulas",
    gstr1_zero_rows: str = "show",
    gstr1_zero_columns: str = "show",
    gstr1_originals_dir: Optional[Path] = None,
    failed_periods: Optional[dict[str, list[str]]] = None,
) -> Union[Optional[Path], Tuple[Optional[Path], str, GSTR1ValidationWorkbookSummary]]:
    return _export_gstr1_conso_impl(
        base_dir=base_dir,
        gstin_folder=gstin_folder,
        periods=periods,
        progress_callback=progress_callback,
        db_path=db_path,
        source=source,
        return_source=return_source,
        pdf_artifact_loader=extract_gstr1_pdf_validation_artifacts,
        zip_artifact_loader=extract_gstr1_zip_validation_artifacts,
        row_builder=build_gstr1_validation_rows,
        row_summarizer=summarize_gstr1_validation_rows,
        include_first_row_subtotals=include_first_row_subtotals,
        gstr1_validation_mode=gstr1_validation_mode,
        gstr1_zero_rows=gstr1_zero_rows,
        gstr1_zero_columns=gstr1_zero_columns,
        gstr1_originals_dir=gstr1_originals_dir,
        failed_periods=failed_periods,
    )
