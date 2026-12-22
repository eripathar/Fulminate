"""E-Way Bill workbook writer and formatting helpers.

Despite the filename, the app's E-Way Bill workbook exporter imports
formatting helpers from this module(will split/cleanup later).
"""

from __future__ import annotations
from Application.excel_metadata import excel_writer

from pathlib import Path
from typing import Callable

import pandas as pd
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.worksheet.datavalidation import DataValidation

from Application.processing.exporters.common.features import add_full_row_fill_rules
from Application.processing.exporters.common.layout import SheetOptions
from Application.processing.exporters.common.openpyxl_renderer import (
    finalize_dataframe_sheet,
    preserve_literal_cell,
    write_dataframe_sheet,
)
from Application.processing.exporters.common.styles import (
    STATUS_FILL_EXACT,
    STATUS_FILL_MISMATCH,
    STATUS_FILL_PROBABLE,
    STATUS_FILL_SECONDARY_ONLY,
    STATUS_FILL_STRONG,
)
from Application.processing.reco.gstr1_ewb_einv.ewb_demo import EwbDemoResult


TITLE_FILL = PatternFill(fill_type="solid", start_color="2E4057", end_color="2E4057")
SECTION_FILL = PatternFill(fill_type="solid", start_color="048A81", end_color="048A81")
RISK_FILL = PatternFill(fill_type="solid", start_color="C0392B", end_color="C0392B")
HEADER_FILL = PatternFill(fill_type="solid", start_color="34495E", end_color="34495E")
SOURCE_EWB_FILL = PatternFill(fill_type="solid", start_color="E9F7EF", end_color="E9F7EF")
SOURCE_GSTR1_FILL = PatternFill(fill_type="solid", start_color="D1ECF1", end_color="D1ECF1")
VOLUNTARY_FILL = PatternFill(fill_type="solid", start_color="E2F0D9", end_color="E2F0D9")
CANCELLED_FILL = PatternFill(fill_type="solid", start_color="F4CCCC", end_color="F4CCCC")
BELOW_THRESHOLD_FILL = PatternFill(fill_type="solid", start_color="D9EAD3", end_color="D9EAD3")
WHITE_FONT = Font(bold=True, color="FFFFFF")
BODY_FONT = Font(size=10)
BODY_BOLD_FONT = Font(bold=True, size=10)
CENTER = Alignment(horizontal="center", vertical="center")
RIGHT = Alignment(horizontal="right", vertical="center")
LEFT = Alignment(horizontal="left", vertical="center")
THIN_SIDE = Side(style="thin", color="D0D0D0")
BORDER = Border(left=THIN_SIDE, right=THIN_SIDE, top=THIN_SIDE, bottom=THIN_SIDE)

STATUS_FILLS = {
    "Exact": STATUS_FILL_EXACT,
    "Strong": STATUS_FILL_STRONG,
    "Probable": STATUS_FILL_PROBABLE,
    "Mismatch": STATUS_FILL_MISMATCH,
    "In EWB, Not in GSTR1": STATUS_FILL_MISMATCH,
    "EWB Missing (above threshold)": STATUS_FILL_SECONDARY_ONLY,
    "EWB Not Required - below threshold": BELOW_THRESHOLD_FILL,
    "Voluntary EWB - below threshold - no GSTR1 match": VOLUNTARY_FILL,
    "Voluntary EWB - exempt HSN - no GSTR1 match": VOLUNTARY_FILL,
    "Matched through Document Alias - Review": STATUS_FILL_PROBABLE,
    "Matched - Non-standard EWB - Review": STATUS_FILL_PROBABLE,
    "Matched - Identical Active EWB Duplicate": STATUS_FILL_STRONG,
    "Conflicting EWB Duplicate - Manual Decision": STATUS_FILL_MISMATCH,
    "Cancelled EWB": CANCELLED_FILL,
    "Cancelled EWB found in comparison - Review": CANCELLED_FILL,
    "EWB Raised for Service - Review": STATUS_FILL_PROBABLE,
    "Goods/Service Classification Conflict": STATUS_FILL_MISMATCH,
    "EWB N/A - Service": STATUS_FILL_SECONDARY_ONLY,
    "EWB Missing - Export Review": STATUS_FILL_PROBABLE,
    "EWB Only - Non-standard Document": STATUS_FILL_PROBABLE,
}


def write_ewb_demo_workbook(
    result: EwbDemoResult,
    out_path: Path,
    *,
    progress_callback: Callable[[str], None] | None = None,
) -> Path:
    out_path = Path(out_path)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    writer = excel_writer(out_path, 'reco', engine="openpyxl")
    try:
        _report(progress_callback, "EWB demo export: Writing Summary...")
        ws_summary = _write_summary(writer, result)
        _report(progress_callback, "EWB demo export: Writing Partywise...")
        ws_partywise = write_dataframe_sheet(writer, result.partywise, sheet_name="Partywise", literal_text=True)
        _report(progress_callback, "EWB demo export: Writing Full Reco...")
        ws_full = write_dataframe_sheet(writer, result.full_reco, sheet_name="Full Reco", literal_text=True)
        _report(progress_callback, "EWB demo export: Writing Exceptions...")
        ws_exceptions = write_dataframe_sheet(writer, result.exceptions, sheet_name="Exceptions", literal_text=True)
        _report(progress_callback, "EWB demo export: Writing Export Alias Review...")
        alias_review = _excel_safe(result.export_alias_review)
        ws_alias = write_dataframe_sheet(writer, alias_review, sheet_name="Export Alias Review", literal_text=True)
        _report(progress_callback, "EWB demo export: Writing Duplicate Review...")
        duplicate_review = _excel_safe(result.duplicate_review)
        ws_duplicates = write_dataframe_sheet(writer, duplicate_review, sheet_name="Duplicate Review", literal_text=True)
        _report(progress_callback, "EWB demo export: Writing EWB Source...")
        ewb_source = _excel_safe(result.ewb_source)
        ws_ewb = write_dataframe_sheet(writer, ewb_source, sheet_name="EWB Source", literal_text=True)
        _report(progress_callback, "EWB demo export: Writing comparison source...")
        gstr1_source = _excel_safe(result.gstr1_source)
        ws_gstr1 = write_dataframe_sheet(writer, gstr1_source, sheet_name="Comparison Source", literal_text=True)

        _format_summary(ws_summary)
        _format_partywise(ws_partywise, result.partywise)
        _format_full_reco(ws_full)
        _add_decision_dropdown(
            ws_full,
            "Manual Decision",
            ("Pending", "Count First", "Count Second", "Count Both", "Exclude Group"),
        )
        _format_exceptions(ws_exceptions)
        finalize_dataframe_sheet(ws_alias, alias_review, options=SheetOptions(hide_gridlines=True))
        finalize_dataframe_sheet(ws_duplicates, duplicate_review, options=SheetOptions(hide_gridlines=True))
        _add_decision_dropdown(ws_alias, "Decision", ("Pending", "Accept", "Reject"))
        _add_decision_dropdown(
            ws_duplicates,
            "Manual Decision",
            ("Pending", "Count First", "Count Second", "Count Both", "Exclude Group"),
        )
        finalize_dataframe_sheet(ws_ewb, ewb_source, options=SheetOptions(hide_gridlines=True))
        finalize_dataframe_sheet(ws_gstr1, gstr1_source, options=SheetOptions(hide_gridlines=True))
        for worksheet in (ws_partywise, ws_full, ws_exceptions, ws_alias, ws_duplicates, ws_ewb, ws_gstr1):
            if worksheet.max_row and worksheet.max_column:
                worksheet.auto_filter.ref = f"A1:{worksheet.cell(worksheet.max_row, worksheet.max_column).coordinate}"
        writer.close()
    finally:
        if getattr(writer, "_handles", None) is not None and not writer._handles.handle.closed:
            writer.close()
    return out_path


def _write_summary(writer: pd.ExcelWriter, result: EwbDemoResult):
    ws = writer.book.create_sheet("Summary", 0)
    writer.sheets[ws.title] = ws
    row = 1
    _section_title(ws, row, "GSTR-1 vs EWB Reconciliation Summary", TITLE_FILL, size=13)
    row = 3
    _section_title(ws, row, "A. SOURCE POSITION", SECTION_FILL)
    row += 1
    _header_row(ws, row, ("Particulars", "Count", "Taxable Value", "IGST", "CGST", "SGST", "Cess", "%"))
    row += 1
    primary_count = int(result.ewb_source["Primary Reco"].sum())
    comparison_sections = {"B2B", "B2CL", "EXP", "CDNR", "CDNUR", "BOOKS"}
    comparison_mask = result.gstr1_source["section"].isin(comparison_sections)
    gstr1_count = int(comparison_mask.sum())
    ewb_values = _source_totals(result.ewb_source[result.ewb_source["Primary Reco"]], "Taxable value", "IGST", "CGST", "SGST", "Cess")
    gstr1_values = _source_totals(result.gstr1_source[comparison_mask], "Taxable value", "IGST", "CGST", "SGST", "Cess")
    _summary_value_row(ws, row, "Primary reconciliation EWBs", primary_count, ewb_values, SOURCE_EWB_FILL, 1.0)
    row += 1
    comparison_label = str(result.meta.get("comparison_label") or "GSTR-1")
    _summary_value_row(ws, row, f"{comparison_label} invoices and credit notes", gstr1_count, gstr1_values, SOURCE_GSTR1_FILL, None)

    row += 2
    _section_title(ws, row, "B. RECONCILIATION STATUS", SECTION_FILL)
    row += 1
    _header_row(ws, row, ("Status", "Count", "EWB Taxable", "EWB IGST", "EWB CGST", "EWB SGST", "EWB Cess", "%"))
    row += 1
    for item in result.status_summary.to_dict("records"):
        status = str(item.get("Status") or "")
        fill = STATUS_FILLS.get(status, STATUS_FILL_PROBABLE)
        values = (
            item.get("EWB Taxable", 0), item.get("EWB IGST", 0),
            item.get("EWB CGST", 0), item.get("EWB SGST", 0), item.get("EWB Cess", 0),
        )
        _summary_value_row(
            ws, row, status, int(item.get("Count") or 0), values, fill,
            float(item.get("% of EWB Reco Rows") or 0),
        )
        row += 1

    row += 1
    _section_title(ws, row, "C. AT RISK / REVIEW", RISK_FILL)
    row += 1
    _header_row(ws, row, ("Status", "Count", "Taxable Value", "IGST", "CGST", "SGST", "Cess", "Amount Source"))
    row += 1
    risk_mask = result.status_summary["Status"].astype(str).map(_is_risk_status) if not result.status_summary.empty else pd.Series(dtype=bool)
    for item in result.status_summary.loc[risk_mask].to_dict("records"):
        status = str(item.get("Status") or "")
        source = "GSTR1" if status.startswith("EWB Missing") else "EWB"
        values = tuple(item.get(f"{source} {head}", 0) for head in ("Taxable", "IGST", "CGST", "SGST", "Cess"))
        _summary_value_row(
            ws, row, status, int(item.get("Count") or 0), values,
            STATUS_FILLS.get(status, STATUS_FILL_MISMATCH), None,
        )
        ws.cell(row, 8, comparison_label if source == "GSTR1" else source).number_format = "General"
        row += 1
    cancelled_found = int(result.exceptions.get("Exception", pd.Series(dtype=str)).astype(str).str.contains("Cancelled EWB found in GSTR 1", regex=False).sum())
    _summary_value_row(ws, row, "Cancelled EWB found in GSTR 1", cancelled_found, (0, 0, 0, 0, 0), CANCELLED_FILL, None)

    row += 2
    _section_title(ws, row, "D. TURNOVER COVERAGE COMPARISON", SECTION_FILL)
    row += 1
    _write_dataframe_block(ws, row, result.department_comparison)
    row += len(result.department_comparison.index) + 1
    ws.merge_cells(start_row=row, start_column=1, end_row=row, end_column=8)
    ws.cell(row, 1, "Source coverage difference; transaction review is needed to explain it.")
    row += 2
    _section_title(ws, row, "E. NIL / ZERO-TAX COMPARISON", SECTION_FILL)
    row += 1
    _write_dataframe_block(ws, row, result.bill_of_supply_summary)
    row += len(result.bill_of_supply_summary.index) + 2
    _section_title(ws, row, "F. B2C AGGREGATE - PERIOD + POS + RATE", SECTION_FILL)
    row += 1
    _write_dataframe_block(ws, row, result.b2c_summary)
    return ws


def _format_summary(ws, *, amount_format: str | None = None) -> None:
    ws.freeze_panes = "A4"
    ws.sheet_view.showGridLines = False
    widths = {"A": 48, "B": 20, "C": 20, "D": 20, "E": 16, "F": 16, "G": 16, "H": 15}
    for column, width in widths.items():
        ws.column_dimensions[column].width = width
    for row in ws.iter_rows():
        for cell in row:
            if amount_format and cell.number_format == "#,##0.00":
                cell.number_format = amount_format
            if isinstance(cell.value, str):
                if cell.fill == TITLE_FILL or cell.fill == SECTION_FILL or cell.fill == RISK_FILL:
                    continue
                cell.alignment = Alignment(horizontal=cell.alignment.horizontal, vertical="center", wrap_text=True)
                if cell.fill == HEADER_FILL or len(cell.value) > (45 if cell.column == 1 else 18):
                    ws.row_dimensions[cell.row].height = 36


def _format_partywise(ws, frame: pd.DataFrame) -> None:
    finalize_dataframe_sheet(ws, frame, options=SheetOptions(hide_gridlines=True), include_default_width_overrides=False)
    ws.freeze_panes = "A2"
    header = _header_map(ws)
    for name, fill in (
        ("Exact", STATUS_FILL_EXACT), ("Strong", STATUS_FILL_STRONG),
        ("Probable", STATUS_FILL_PROBABLE), ("Mismatch", STATUS_FILL_MISMATCH),
        ("EWB Only", STATUS_FILL_MISMATCH), ("GSTR1 Only", STATUS_FILL_SECONDARY_ONLY),
        ("Voluntary", VOLUNTARY_FILL), ("Cancelled", CANCELLED_FILL),
    ):
        column = header.get(name)
        if not column:
            continue
        for row in range(2, ws.max_row + 1):
            ws.cell(row, column).fill = fill
            ws.cell(row, column).alignment = CENTER
    for column in range(1, ws.max_column + 1):
        ws.cell(1, column).fill = HEADER_FILL
        ws.cell(1, column).font = WHITE_FONT
    for name in ("Customer Name", "Customer Address", "Action"):
        column = header.get(name)
        if column:
            ws.column_dimensions[ws.cell(1, column).column_letter].width = 40 if name == "Customer Address" else 28


def _format_full_reco(ws, *, status_color_scope: str = "row") -> None:
    frame_columns = [ws.cell(1, column).value for column in range(1, ws.max_column + 1)]
    finalize_dataframe_sheet(
        ws,
        pd.DataFrame(columns=frame_columns),
        options=SheetOptions(hide_gridlines=False),
        include_default_width_overrides=False,
    )
    header = _header_map(ws)
    status_column = header.get("Status")
    if status_column:
        add_full_row_fill_rules(
            ws,
            start_row=2,
            end_row=ws.max_row,
            end_column=ws.max_column,
            status_column=status_column,
            fill_by_status=STATUS_FILLS,
            scope=status_color_scope,
        )


def _format_exceptions(ws) -> None:
    frame_columns = [ws.cell(1, column).value for column in range(1, ws.max_column + 1)]
    finalize_dataframe_sheet(
        ws,
        pd.DataFrame(columns=frame_columns),
        options=SheetOptions(hide_gridlines=False),
        include_default_width_overrides=False,
    )
    header = _header_map(ws)
    exception_column = header.get("Exception")
    if exception_column:
        for row in range(2, ws.max_row + 1):
            text = str(ws.cell(row, exception_column).value or "")
            fill = CANCELLED_FILL if "Cancelled" in text else STATUS_FILL_PROBABLE
            for column in range(1, ws.max_column + 1):
                ws.cell(row, column).fill = fill


def _section_title(ws, row: int, text: str, fill: PatternFill, *, size: int = 10) -> None:
    for column in range(1, 9):
        cell = ws.cell(row, column)
        cell.fill = fill
        cell.border = BORDER
    cell = ws.cell(row, 1, text)
    cell.font = Font(bold=True, color="FFFFFF", size=size)
    cell.alignment = LEFT
    ws.row_dimensions[row].height = 24 if size > 10 else 20


def _header_row(ws, row: int, columns: tuple[str, ...]) -> None:
    for index, value in enumerate(columns, start=1):
        cell = ws.cell(row, index, value)
        cell.fill = HEADER_FILL
        cell.font = WHITE_FONT
        cell.alignment = LEFT if index == 1 else CENTER
        cell.border = BORDER


def _summary_value_row(
    ws,
    row: int,
    label: str,
    count: int,
    values: tuple[object, ...],
    fill: PatternFill,
    percentage: float | None,
) -> None:
    payload = (label, count, *values, percentage)
    for index, value in enumerate(payload, start=1):
        cell = ws.cell(row, index, value)
        cell.fill = fill
        cell.border = BORDER
        cell.font = BODY_BOLD_FONT if index <= 2 else BODY_FONT
        cell.alignment = LEFT if index == 1 else RIGHT
        if index == 2:
            cell.number_format = "0"
            cell.alignment = CENTER
        elif index == 8:
            cell.number_format = "0.0%"
            cell.alignment = CENTER
        elif index >= 3:
            cell.number_format = "#,##0.00"


def _write_dataframe_block(ws, start_row: int, frame: pd.DataFrame) -> None:
    for column_index, column in enumerate(frame.columns, start=1):
        cell = preserve_literal_cell(ws.cell(start_row, column_index, str(column)))
        cell.fill = HEADER_FILL
        cell.font = WHITE_FONT
        cell.alignment = CENTER
        cell.border = BORDER
    for row_offset, record in enumerate(frame.to_dict("records"), start=1):
        for column_index, column in enumerate(frame.columns, start=1):
            cell = preserve_literal_cell(ws.cell(start_row + row_offset, column_index, record.get(column)))
            cell.border = BORDER
            cell.alignment = LEFT if column_index == 1 else RIGHT
            if record.get(frame.columns[0]) == "Total":
                cell.font = BODY_BOLD_FONT
                cell.fill = SOURCE_GSTR1_FILL
            if column == "Period":
                cell.number_format = "000000"
            if isinstance(record.get(column), (int, float)):
                cell.number_format = "#,##0.00"


def _source_totals(frame: pd.DataFrame, *columns: str) -> tuple[float, ...]:
    return tuple(
        round(float(pd.to_numeric(frame.get(column, 0), errors="coerce").fillna(0).sum()), 2)
        for column in columns
    )


def _is_risk_status(status: object) -> bool:
    text = str(status or "")
    return text in {"Strong", "Probable", "Mismatch", "In EWB, Not in GSTR1", "EWB Missing (above threshold)"}


def _header_map(ws) -> dict[str, int]:
    return {
        str(ws.cell(1, column).value or "").strip(): column
        for column in range(1, ws.max_column + 1)
    }


def _excel_safe(frame: pd.DataFrame) -> pd.DataFrame:
    safe = frame.copy()
    for column in safe.columns:
        if safe[column].map(lambda value: isinstance(value, (list, dict, tuple, set))).any():
            safe[column] = safe[column].map(lambda value: str(value))
    return safe


def _add_decision_dropdown(ws, header_name: str, values: tuple[str, ...]) -> None:
    header = _header_map(ws)
    column = header.get(header_name)
    if not column or ws.max_row < 2:
        return
    validation = DataValidation(type="list", formula1=f'"{",".join(values)}"', allow_blank=False)
    validation.error = f"Select one of: {', '.join(values)}"
    validation.errorTitle = "Invalid review decision"
    validation.add(f"{ws.cell(2, column).coordinate}:{ws.cell(ws.max_row, column).coordinate}")
    ws.add_data_validation(validation)


def _report(callback: Callable[[str], None] | None, message: str) -> None:
    if callback:
        callback(message)


__all__ = ["write_ewb_demo_workbook"]
