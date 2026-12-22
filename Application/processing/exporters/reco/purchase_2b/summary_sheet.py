"""Purchase-vs-2B summary sheet."""

from __future__ import annotations

from collections.abc import Sequence

import pandas as pd
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter

from Application.processing.clients.identity import ClientIdentity
from Application.processing.exporters.reco.summary_header import SUMMARY_BORDER as _SUMMARY_BORDER, write_reco_summary_header
from Application.processing.reco.purchase_2b.trace_formatter import (
    DISPLAY_TIER_BOOKS_ONLY,
    DISPLAY_TIER_EXACT,
    DISPLAY_TIER_MISMATCH,
    DISPLAY_TIER_PROBABLE,
    DISPLAY_TIER_STRONG,
    DISPLAY_TIER_TWO_B_ONLY,
)

_SUMMARY_LEFT_ALIGNMENT = Alignment(horizontal="left", vertical="center")
_SUMMARY_CENTER_ALIGNMENT = Alignment(horizontal="center", vertical="center")
_SUMMARY_RIGHT_ALIGNMENT = Alignment(horizontal="right", vertical="center")
# Annual 8A Summary: the annual service writes sections 1-2 above this table (rows 3-25) and section 4 into the
# reserved gap after the matching breakdown; it checks both sizes against its own layout at import.
ANNUAL_8A_SUMMARY_START_ROW = 27
ANNUAL_8A_UNMATCHED_ROWS = 22
_SUMMARY_SECTION_FILL = PatternFill(fill_type="solid", start_color="048A81", end_color="048A81")
_SUMMARY_RISK_FILL = PatternFill(fill_type="solid", start_color="C0392B", end_color="C0392B")
_SUMMARY_HEADER_FILL = PatternFill(fill_type="solid", start_color="34495E", end_color="34495E")
_SUMMARY_BOOKS_FILL = PatternFill(fill_type="solid", start_color="E9F7EF", end_color="E9F7EF")
_SUMMARY_TWO_B_FILL = PatternFill(fill_type="solid", start_color="D1ECF1", end_color="D1ECF1")
_SUMMARY_RCM_FILL = PatternFill(fill_type="solid", start_color="FCE5CD", end_color="FCE5CD")
_SUMMARY_UNAVAILABLE_FILL = PatternFill(fill_type="solid", start_color="F8D7DA", end_color="F8D7DA")
_SUMMARY_STATUS_FILLS = {
    DISPLAY_TIER_EXACT: PatternFill(fill_type="solid", start_color="E9F7EF", end_color="E9F7EF"),
    DISPLAY_TIER_STRONG: PatternFill(fill_type="solid", start_color="FFF2CC", end_color="FFF2CC"),
    DISPLAY_TIER_PROBABLE: PatternFill(fill_type="solid", start_color="FCE5CD", end_color="FCE5CD"),
    DISPLAY_TIER_MISMATCH: PatternFill(fill_type="solid", start_color="F4CCCC", end_color="F4CCCC"),
    DISPLAY_TIER_BOOKS_ONLY: PatternFill(fill_type="solid", start_color="F8D7DA", end_color="F8D7DA"),
    DISPLAY_TIER_TWO_B_ONLY: PatternFill(fill_type="solid", start_color="D1ECF1", end_color="D1ECF1"),
}
_SUMMARY_SECTION_FONT = Font(bold=True, color="FFFFFF", size=10)
_SUMMARY_HEADER_FONT = Font(bold=True, color="FFFFFF", size=10)
_SUMMARY_BODY_FONT = Font(size=10)
_SUMMARY_BODY_BOLD_FONT = Font(bold=True, size=10)
_SUMMARY_NOTE_FONT = Font(italic=True, color="666666", size=9)
_SUMMARY_COLUMNS = ("Particulars / Algo Tier", "Count", "IGST (₹)", "CGST (₹)", "SGST (₹)", "Total Tax (₹)", "%")
_SUMMARY_WIDTHS = {
    "A": 34.0,
    "B": 10.0,
    "C": 14.0,
    "D": 14.0,
    "E": 14.0,
    "F": 16.0,
    "G": 10.0,
}
_SUMMARY_MATCH_STATUSES = (
    DISPLAY_TIER_EXACT,
    DISPLAY_TIER_STRONG,
    DISPLAY_TIER_PROBABLE,
    DISPLAY_TIER_MISMATCH,
    DISPLAY_TIER_BOOKS_ONLY,
    DISPLAY_TIER_TWO_B_ONLY,
)
_SUMMARY_AT_RISK_STATUSES = (
    DISPLAY_TIER_PROBABLE,
    DISPLAY_TIER_MISMATCH,
    DISPLAY_TIER_BOOKS_ONLY,
    DISPLAY_TIER_TWO_B_ONLY,
)


def write_purchase_summary_sheet(
    writer: pd.ExcelWriter,
    export_full_reco: pd.DataFrame,
    *,
    books_source: pd.DataFrame,
    two_b_source: pd.DataFrame,
    two_b_tax_warning: str | None = None,
    identity: ClientIdentity | None = None,
    periods: Sequence[str] = (), annual_8a_export: bool = False,
):
    book = writer.book
    if "Sheet" in book.sheetnames and len(book.sheetnames) == 1:
        default_sheet = book["Sheet"]
        if default_sheet.max_row <= 1 and default_sheet.max_column <= 1 and default_sheet["A1"].value is None:
            book.remove(default_sheet)
    ws = book.create_sheet("Summary", 0)
    writer.sheets[ws.title] = ws
    _build_summary_layout(
        ws, export_full_reco, books_source=books_source, two_b_source=two_b_source, two_b_tax_warning=two_b_tax_warning,
        identity=identity, periods=periods, annual_8a_export=annual_8a_export,
    )
    return ws


def finalize_purchase_summary_sheet(ws_summary) -> None:
    ws_summary.freeze_panes = "A4"
    ws_summary.sheet_view.showGridLines = False


def _build_summary_layout(
    ws, export_full_reco: pd.DataFrame, *, books_source: pd.DataFrame, two_b_source: pd.DataFrame,
    two_b_tax_warning: str | None, identity: ClientIdentity | None, periods: Sequence[str], annual_8a_export: bool,
) -> None:
    full_headers = _column_letter_map(export_full_reco.columns)
    status_label = "Match Status" if "Match Status" in full_headers else "Algo Tier"
    if status_label == "Match Status":
        full_headers["Algo Tier"] = full_headers[status_label]
    source_max_row = max(2, len(export_full_reco.index) + 1)
    two_b_headers = _column_letter_map(two_b_source.columns)
    two_b_source_max_row = max(2, len(two_b_source.index) + 1)
    books_itc = _source_value_formula_set("books", books_source)
    eligible_itc = _two_b_flag_formula_set(two_b_headers, source_max_row=two_b_source_max_row, flags=(("itc_available", "Y"), ("reverse_charge", "N")))
    rcm_payable = _two_b_flag_formula_set(two_b_headers, source_max_row=two_b_source_max_row, flags=(("reverse_charge", "Y"),))
    unavailable_itc = _two_b_flag_formula_set(two_b_headers, source_max_row=two_b_source_max_row, flags=(("itc_available", "N"), ("reverse_charge", "N")))
    status_rows: dict[str, int] = {}
    risk_rows: dict[str, int] = {}

    for column_letter, width in _SUMMARY_WIDTHS.items():
        ws.column_dimensions[column_letter].width = width

    write_reco_summary_header(ws, identity, periods, columns=len(_SUMMARY_COLUMNS))

    row = ANNUAL_8A_SUMMARY_START_ROW if annual_8a_export else 3
    for index, title in enumerate(_SUMMARY_COLUMNS, start=1):
        alignment = _SUMMARY_LEFT_ALIGNMENT if index == 1 else _SUMMARY_CENTER_ALIGNMENT
        _write_cell(
            ws,
            row,
            index,
            title.replace("Algo Tier", status_label),
            font=_SUMMARY_HEADER_FONT,
            fill=_SUMMARY_HEADER_FILL,
            alignment=alignment,
        )
    ws.row_dimensions[row].height = 20

    def write_itc_position(row: int) -> tuple[int, int]:
        _write_section_row(ws, row, "A. ITC POSITION", fill=_SUMMARY_SECTION_FILL)
        row = _write_summary_value_row(
            ws,
            row + 1,
            "ITC as per Books",
            count_formula=books_itc[0], tax_formulas=books_itc[1], extra_total_formula=books_itc[2],
            total_formula=_sum_formula("full_reco", full_headers["Books Total Tax"], source_max_row=source_max_row) if "Books Total Tax" in full_headers else None,
            fill=_SUMMARY_BOOKS_FILL,
            font=_SUMMARY_BODY_BOLD_FONT,
        )
        books_total_row = row - 1
        row = _write_summary_value_row(
            ws,
            row,
            "ITC flagged available in 2B (excl RCM)",
            count_formula=eligible_itc[0], tax_formulas=eligible_itc[1], extra_total_formula=eligible_itc[2],
            fill=_SUMMARY_TWO_B_FILL,
            font=_SUMMARY_BODY_BOLD_FONT,
        )
        row = _write_summary_value_row(
            ws,
            row,
            "RCM payable as per 2B (beta)",
            count_formula=rcm_payable[0], tax_formulas=rcm_payable[1], extra_total_formula=rcm_payable[2],
            fill=_SUMMARY_RCM_FILL,
            font=_SUMMARY_BODY_BOLD_FONT,
        )
        row = _write_summary_value_row(
            ws,
            row,
            "ITC unavailable as per 2B (beta)",
            count_formula=unavailable_itc[0], tax_formulas=unavailable_itc[1], extra_total_formula=unavailable_itc[2],
            fill=_SUMMARY_UNAVAILABLE_FILL,
            font=_SUMMARY_BODY_BOLD_FONT,
        )
        _write_summary_note(ws, row, "RCM rows are shown as RCM payable regardless of ITC availability; ITC unavailable excludes RCM.")
        if two_b_tax_warning:
            _write_summary_note(ws, row + 1, two_b_tax_warning)
        row += 2
        return row, books_total_row

    def write_status_breakdown(row: int) -> int:
        _write_section_row(ws, row, f"B. {status_label.upper()} BREAKDOWN", fill=_SUMMARY_SECTION_FILL)
        row += 1
        for status in _SUMMARY_MATCH_STATUSES:
            row = _write_summary_value_row(
                ws,
                row,
                status,
                count_formula=_status_count_formula(full_headers, source_max_row=source_max_row, status=status),
                tax_formulas=_status_tax_formulas(full_headers, source_max_row=source_max_row, status=status),
                total_formula=_status_total_tax_formula(full_headers, source_max_row=source_max_row, status=status, row=row),
                fill=_SUMMARY_STATUS_FILLS[status],
                font=_SUMMARY_BODY_FONT,
            )
            status_rows[status] = row - 1

        total_count_expr = f"SUM(B{status_rows[_SUMMARY_MATCH_STATUSES[0]]}:B{status_rows[_SUMMARY_MATCH_STATUSES[-1]]})"
        for status in _SUMMARY_MATCH_STATUSES:
            current_row = status_rows[status]
            ws.cell(row=current_row, column=7, value=f"=IF({total_count_expr}=0,0,B{current_row}/({total_count_expr}))")
            _apply_numeric_style(
                ws.cell(row=current_row, column=7),
                fill=_SUMMARY_STATUS_FILLS[status],
                number_format="0.0%",
                alignment=_SUMMARY_CENTER_ALIGNMENT,
                font=_SUMMARY_BODY_FONT,
            )
        return row

    row += 1
    if annual_8a_export:
        # Annual 8A: matching first, a gap the annual service fills with its unmatched explanation, then ITC position.
        write_itc_position(write_status_breakdown(row) + 1 + ANNUAL_8A_UNMATCHED_ROWS + 1)
        return
    row, books_total_row = write_itc_position(row)
    row = write_status_breakdown(row)
    row += 1
    _write_section_row(ws, row, "C. ITC AT RISK", fill=_SUMMARY_RISK_FILL)
    row += 1
    for status in _SUMMARY_AT_RISK_STATUSES:
        row = _write_summary_value_row(
            ws,
            row,
            status,
            count_formula=_status_count_formula(full_headers, source_max_row=source_max_row, status=status),
            tax_formulas=_status_tax_formulas(full_headers, source_max_row=source_max_row, status=status),
            total_formula=_status_total_tax_formula(full_headers, source_max_row=source_max_row, status=status, row=row),
            fill=_SUMMARY_STATUS_FILLS[status],
            font=_SUMMARY_BODY_FONT,
        )
        risk_rows[status] = row - 1

    for status in _SUMMARY_AT_RISK_STATUSES:
        current_row = risk_rows[status]
        ws.cell(row=current_row, column=7, value=f"=IF(F{books_total_row}=0,0,F{current_row}/F{books_total_row})")
        _apply_numeric_style(
            ws.cell(row=current_row, column=7),
            fill=_SUMMARY_STATUS_FILLS[status],
            number_format="0.0%",
            alignment=_SUMMARY_CENTER_ALIGNMENT,
            font=_SUMMARY_BODY_FONT,
        )


def _write_section_row(ws, row: int, label: str, *, fill: PatternFill) -> None:
    _fill_row(ws, row, fill)
    _write_cell(ws, row, 1, label, font=_SUMMARY_SECTION_FONT, fill=fill)
    ws.row_dimensions[row].height = 20


def _write_summary_note(ws, row: int, text: str) -> None:
    ws.merge_cells(start_row=row, start_column=1, end_row=row, end_column=len(_SUMMARY_COLUMNS))
    cell = ws.cell(row=row, column=1, value=text)
    cell.font = _SUMMARY_NOTE_FONT
    cell.alignment = _SUMMARY_LEFT_ALIGNMENT
    ws.row_dimensions[row].height = 18


def _write_summary_value_row(
    ws,
    row: int,
    label: str,
    *,
    count_formula: str | None,
    tax_formulas: tuple[str, str, str],
    fill: PatternFill,
    font: Font,
    extra_total_formula: str | None = None,
    total_formula: str | None = None,
) -> int:
    _write_cell(ws, row, 1, label, font=font, fill=fill)
    count_cell = ws.cell(row=row, column=2, value=count_formula)
    _apply_numeric_style(count_cell, fill=fill, number_format="0", alignment=_SUMMARY_CENTER_ALIGNMENT, font=font)
    if count_formula is None:
        count_cell.value = None
    for column_index, formula in zip((3, 4, 5), tax_formulas):
        cell = ws.cell(row=row, column=column_index, value=formula)
        _apply_numeric_style(cell, fill=fill, number_format="#,##0.00", alignment=_SUMMARY_RIGHT_ALIGNMENT, font=font)
    extra_total_expr = str(extra_total_formula or "").lstrip("=")
    calculated_total = f"=SUM(C{row}:E{row})"
    if extra_total_expr and extra_total_expr != "0":
        calculated_total = f"{calculated_total}+{extra_total_expr}"
    total_cell = ws.cell(row=row, column=6, value=total_formula or calculated_total)
    _apply_numeric_style(total_cell, fill=fill, number_format="#,##0.00", alignment=_SUMMARY_RIGHT_ALIGNMENT, font=font)
    percent_cell = ws.cell(row=row, column=7, value=None)
    _apply_numeric_style(percent_cell, fill=fill, number_format="0.0%", alignment=_SUMMARY_CENTER_ALIGNMENT, font=font)
    ws.row_dimensions[row].height = 18
    return row + 1


def _write_cell(
    ws,
    row: int,
    column: int,
    value,
    *,
    font: Font,
    fill: PatternFill,
    alignment: Alignment = _SUMMARY_LEFT_ALIGNMENT,
) -> None:
    cell = ws.cell(row=row, column=column, value=value)
    cell.font = font
    cell.fill = fill
    cell.alignment = alignment
    cell.border = _SUMMARY_BORDER


def _apply_numeric_style(
    cell,
    *,
    fill: PatternFill,
    number_format: str,
    alignment: Alignment,
    font: Font,
) -> None:
    cell.font = font
    cell.fill = fill
    cell.alignment = alignment
    cell.border = _SUMMARY_BORDER
    cell.number_format = number_format


def _fill_row(ws, row: int, fill: PatternFill) -> None:
    for column_index in range(1, len(_SUMMARY_COLUMNS) + 1):
        cell = ws.cell(row=row, column=column_index)
        cell.fill = fill
        cell.border = _SUMMARY_BORDER


def _column_letter_map(columns) -> dict[str, str]:
    return {str(column): get_column_letter(index) for index, column in enumerate(columns, start=1)}


def _status_tax_formulas(full_headers: dict[str, str], *, source_max_row: int, status: str) -> tuple[str, str, str]:
    prefix = "2B" if status == DISPLAY_TIER_TWO_B_ONLY else "Books"
    return (
        _sumif_formula("full_reco", full_headers.get("Algo Tier"), status, full_headers.get(f"{prefix} IGST"), source_max_row=source_max_row),
        _sumif_formula("full_reco", full_headers.get("Algo Tier"), status, full_headers.get(f"{prefix} CGST"), source_max_row=source_max_row),
        _sumif_formula("full_reco", full_headers.get("Algo Tier"), status, full_headers.get(f"{prefix} SGST"), source_max_row=source_max_row),
    )


def _status_total_tax_formula(full_headers: dict[str, str], *, source_max_row: int, status: str, row: int) -> str | None:
    prefix = "2B" if status == DISPLAY_TIER_TWO_B_ONLY else "Books"
    total_column = full_headers.get(f"{prefix} Total Tax")
    column = total_column or full_headers.get(f"{prefix} Cess")
    if not column:
        return None
    formula = _sumif_formula("full_reco", full_headers.get("Algo Tier"), status, column, source_max_row=source_max_row)
    return formula if total_column else f"=SUM(C{row}:E{row})+{formula[1:]}"


def _status_count_formula(full_headers: dict[str, str], *, source_max_row: int, status: str) -> str:
    return _countif_formula("full_reco", full_headers.get("Algo Tier"), status, source_max_row=source_max_row)


def _sum_formula(sheet_name: str, column_letter: str | None, *, source_max_row: int) -> str:
    if not column_letter:
        return "=0"
    return f"=SUM('{sheet_name}'!${column_letter}$2:${column_letter}${source_max_row})"


def _sumif_formula(sheet_name: str, criteria_column: str | None, criteria: str, sum_column: str | None, *, source_max_row: int) -> str:
    if not criteria_column or not sum_column:
        return "=0"
    return (
        f'=SUMIF('
        f"'{sheet_name}'!${criteria_column}$2:${criteria_column}${source_max_row},"
        f'"{criteria}",'
        f"'{sheet_name}'!${sum_column}$2:${sum_column}${source_max_row})"
    )


def _countif_formula(sheet_name: str, criteria_column: str | None, criteria: str, *, source_max_row: int) -> str:
    if not criteria_column:
        return "=0"
    return f'=COUNTIF(\'{sheet_name}\'!${criteria_column}$2:${criteria_column}${source_max_row},"{criteria}")'


def _source_value_formula_set(sheet_name: str, source: pd.DataFrame) -> tuple[str, tuple[str, str, str], str]:
    headers = _column_letter_map(source.columns)
    source_max_row = max(2, len(source.index) + 1)
    if source.empty:
        return "=0", ("=0", "=0", "=0"), "=0"
    def sum_for(column_name: str) -> str:
        return _sum_formula(sheet_name, headers.get(column_name), source_max_row=source_max_row)
    return f"=ROWS('{sheet_name}'!$A$2:$A${source_max_row})", tuple(sum_for(column) for column in ("IGST", "CGST", "SGST")), sum_for("Cess")


def _two_b_flag_formula_set(headers: dict[str, str], *, source_max_row: int, flags: tuple[tuple[str, str], ...]) -> tuple[str, tuple[str, str, str], str]:
    criteria_columns = [headers.get(column_name) for column_name, _ in flags]
    if not all(criteria_columns):
        return "=0", ("=0", "=0", "=0"), "=0"
    criteria = ",".join(f"'2b_conso'!${column}$2:${column}${source_max_row},\"{value}\"" for column, (_, value) in zip(criteria_columns, flags))
    count = f"=COUNTIFS({criteria})"
    def sum_for(column_name: str) -> str:
        column = headers.get(column_name)
        return f"=SUMIFS('2b_conso'!${column}$2:${column}${source_max_row},{criteria})" if column else "=0"
    return count, tuple(sum_for(column) for column in ("IGST", "CGST", "SGST")), sum_for("Cess")
