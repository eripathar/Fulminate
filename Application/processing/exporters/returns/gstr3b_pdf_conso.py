from __future__ import annotations
from Application.excel_metadata import company_name, save_export
from Application.processing.source_files.read_files import raw_file_run

import json
from dataclasses import fields
from datetime import datetime
from decimal import Decimal, ROUND_HALF_UP
from pathlib import Path
from typing import Callable, Optional, Union
from uuid import uuid4

from loguru import logger
from openpyxl import Workbook, load_workbook
from openpyxl.comments import Comment
from openpyxl.cell.rich_text import CellRichText, TextBlock
from openpyxl.cell.text import InlineFont
from openpyxl.formatting.rule import CellIsRule
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter
from openpyxl.worksheet.page import PageMargins

from Application.processing.exporters.returns.shared import (
    _filename_fy_tag,
    _next_export_path,
    _period_sort_key,
    consos_dir,
    extract_gstin_from_folder,
    find_json_files,
    find_pdf_files,
)
from Application.processing.parsers.gstr3b_filed_pdf import FiledGSTR3BPDF, parse_filed_gstr3b_pdf
from Application.processing.parsers.gstr3bjson_full import GSTR3BRecord, parse_dict as parse_gstr3b_json
from Application.processing.parsers.sysgen_record import CellState, TAX_HEADS


ROW_SECTION_HEADER = "section"
ROW_SUBSECTION_HEADER = "subsection"
ROW_DATA = "data"
ROW_TOTAL = "total"

MONTHS = ["04", "05", "06", "07", "08", "09", "10", "11", "12", "01", "02", "03"]
MONTH_LABELS = {"01": "Jan", "02": "Feb", "03": "Mar", "04": "Apr", "05": "May", "06": "Jun", "07": "Jul", "08": "Aug", "09": "Sep", "10": "Oct", "11": "Nov", "12": "Dec"}

COL_HDR_PRIMARY = "2D3748"
COL_HDR_SECONDARY = "4A5568"
COL_HDR_TERTIARY = "718096"
COL_ROW_ALT = "F7FAFC"
COL_ROW_WHITE = "FFFFFF"
COL_TOTAL_BG = "FEFCE8"
COL_TOTAL_BORDER = "CA8A04"
COL_TOTAL_TEXT = "713F12"
COL_HEADER_TEXT = "FFFFFF"
COL_DATA_TEXT = "1A202C"
COL_GRID = "E2E8F0"
COL_CF_LATEFEE = "FECACA"
COL_CF_CROSSUTIL = "BBF7D0"
COL_CF_DIFF = "FEF08A"
NUM = '[>=0]#,##,##0.00;[Red]-#,##,##0.00;"-"'

# GSTR 3B Conso v0.2 first-sheet design.  The SysGen sheet deliberately keeps
# using the legacy constants and helpers above.
V02_TITLE_BG = "222B35"
V02_HEADER_BG = "3B4652"
V02_SECTION_BG = "414C58"
V02_SUBSECTION_BG = "E9ECEF"
V02_DATA_ALT_BG = "FAFAFB"
V02_DATA_BG = "FFFFFF"
V02_TOTAL_BG = "EDEFF1"
V02_FY_TOTAL_BG = "F0F2F4"
V02_GRAND_TOTAL_BG = "E6E9EC"
V02_IDENTITY_BG = "F1F3F5"
V02_TEXT = "2D333A"
V02_SUBSECTION_TEXT = "343C45"
V02_TOTAL_TEXT = "31691D"
V02_GRID = "BFC5CB"
V02_UNSELECTED_HEADER_BG = "D9DEE3"
V02_UNSELECTED_DATA_BG = "F3F5F7"
V02_UNSELECTED_TEXT = "667085"
V02_MISSING_HEADER_BG = "F6CACA"
V02_MISSING_DATA_BG = "FFF1F1"
V02_MISSING_TEXT = "8B1E1E"
V02_NUM = '#,##,##0.00;[Red]-#,##,##0.00;"-"'
V02_STATUS_AVAILABLE = "available"
V02_STATUS_UNSELECTED = "unselected"
V02_STATUS_MISSING = "missing"
V02_MONTH_WIDTHS = {
    "04": 8.375,
    "05": 8.75,
    "06": 9.25,
    "07": 8.5,
    "08": 8.75,
    "09": 13.0,
    "10": 13.0,
    "11": 8.375,
    "12": 8.875,
    "01": 8.625,
    "02": 8.75,
    "03": 9.125,
}
V02_TABLE_MIN_WIDTH = 10.0
V02_TABLE_MAX_WIDTH = 18.0
V02_DESCRIPTION_MIN_WIDTH = 27.0
V02_DESCRIPTION_MAX_WIDTH = 48.0
V02_MONTH_MIN_WIDTH = 9.0
V02_MONTH_MAX_WIDTH = 14.0
V02_TOTAL_MIN_WIDTH = 15.0
V02_TOTAL_MAX_WIDTH = 18.0
V02_FORMULA_WIDTH_SAMPLE = "12,34,56,789.00"


def _fy_of(period: str) -> str:
    year = int(period[2:])
    start = year if int(period[:2]) >= 4 else year - 1
    return f"{start}-{str(start + 1)[-2:]}"


def _period_for(fy: str, mm: str) -> str:
    start = int(fy[:4])
    year = start if int(mm) >= 4 else start + 1
    return f"{mm}{year}"


def _all_fy_periods(periods: list[str]) -> list[str]:
    return [_period_for(fy, mm) for fy in sorted({_fy_of(p) for p in periods}) for mm in MONTHS]


def _columns(periods: list[str]) -> list[dict[str, str]]:
    cols: list[dict[str, str]] = []
    current_fy = ""
    for period in _all_fy_periods(periods):
        fy = _fy_of(period)
        if current_fy and fy != current_fy:
            cols.append({"kind": "fy_total", "period": "", "label": f"{current_fy} Total", "fy": current_fy})
        current_fy = fy
        cols.append({"kind": "period", "period": period, "label": f"{MONTH_LABELS[period[:2]]}-{period[4:]}", "fy": fy})
    if current_fy:
        cols.append({"kind": "fy_total", "period": "", "label": f"{current_fy} Total", "fy": current_fy})
    cols.append({"kind": "grand_total", "period": "", "label": "Grand Total", "fy": ""})
    return cols


def _summary_columns(periods: list[str], records: dict[str, GSTR3BRecord]) -> list[dict[str, str]]:
    """Build v0.2 columns without changing the legacy SysGen column contract."""
    selected = set(periods)
    financial_years = sorted({_fy_of(period) for period in periods})
    multiple_fys = len(financial_years) > 1
    cols: list[dict[str, str]] = []
    for fy in financial_years:
        for month in MONTHS:
            period = _period_for(fy, month)
            if period in records:
                status = V02_STATUS_AVAILABLE
            elif period in selected:
                status = V02_STATUS_MISSING
            else:
                status = V02_STATUS_UNSELECTED
            cols.append(
                {
                    "kind": "period",
                    "period": period,
                    "label": f"{MONTH_LABELS[month]}-{period[4:]}",
                    "fy": fy,
                    "status": status,
                }
            )
        cols.append(
            {
                "kind": "fy_total",
                "period": "",
                "label": f"{fy} Total" if multiple_fys else "Total",
                "fy": fy,
                "status": "",
            }
        )
    if multiple_fys:
        cols.append(
            {
                "kind": "grand_total",
                "period": "",
                "label": "Grand Total",
                "fy": "",
                "status": "",
            }
        )
    return cols


def _v02_font(
    *,
    bold: bool = False,
    size: float = 9,
    color: str = V02_TEXT,
    italic: bool = False,
) -> Font:
    return Font(name="Ubuntu", bold=bold, size=size, color=color, italic=italic)


def _v02_fill(color: str) -> PatternFill:
    return PatternFill("solid", fgColor=color)


def _v02_side(style: str = "thin", color: str = V02_GRID) -> Side:
    return Side(style=style, color=color)


def _v02_border(
    *,
    left: str = "thin",
    right: str = "thin",
    top: str = "thin",
    bottom: str = "thin",
) -> Border:
    return Border(
        left=_v02_side(left),
        right=_v02_side(right),
        top=_v02_side(top),
        bottom=_v02_side(bottom),
    )


def _set_literal_text(cell, value: object) -> None:
    """Write untrusted/source text without allowing Excel formula interpretation."""
    cell.value = "" if value is None else str(value)
    cell.data_type = "s"


def _v02_decimal(value: object) -> float:
    rounded = Decimal(str(value)).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
    if not rounded.is_finite():
        raise ValueError(f"Invalid non-finite numeric value: {value!r}")
    if rounded == Decimal("-0.00"):
        rounded = Decimal("0.00")
    return float(rounded)


def _validate_record(record: GSTR3BRecord, expected_gstin: str, period: str) -> GSTR3BRecord:
    actual_gstin = str(record.gstin or "").strip().upper()
    if expected_gstin and actual_gstin != expected_gstin.upper():
        found = actual_gstin or "missing"
        raise ValueError(f"GSTIN mismatch for {period}: expected {expected_gstin}, found {found}")
    for item in fields(record):
        if not item.name.startswith("t"):
            continue
        value = getattr(record, item.name)
        try:
            number = Decimal(str(value))
        except (ValueError, TypeError, ArithmeticError) as exc:
            raise ValueError(f"Invalid numeric value for {period} {item.name}: {value!r}") from exc
        if not number.is_finite():
            raise ValueError(f"Invalid numeric value for {period} {item.name}: {value!r}")
    return record


def _v02_set_cell(
    ws,
    row: int,
    col: int,
    value: object = None,
    *,
    bg: str = V02_DATA_BG,
    bold: bool = False,
    size: float = 9,
    color: str = V02_TEXT,
    align: str = "left",
    wrap: bool = True,
    num: bool = False,
    literal: bool = False,
    border: Border | None = None,
    italic: bool = False,
):
    cell = ws.cell(row, col)
    if literal:
        _set_literal_text(cell, value)
    else:
        cell.value = value
    cell.fill = _v02_fill(bg)
    cell.font = _v02_font(bold=bold, size=size, color=color, italic=italic)
    cell.alignment = Alignment(horizontal=align, vertical="center", wrap_text=wrap)
    cell.border = border or _v02_border()
    if num:
        cell.number_format = V02_NUM
    return cell


def _v02_period_indexes(cols: list[dict[str, str]], fy: str) -> list[int]:
    return [
        idx
        for idx, col in enumerate(cols, start=3)
        if col["kind"] == "period" and col["fy"] == fy
    ]


def _v02_total_formula(row: int, cols: list[dict[str, str]], col: dict[str, str]) -> str:
    if col["kind"] == "fy_total":
        indexes = _v02_period_indexes(cols, col["fy"])
        start = get_column_letter(indexes[0])
        end = get_column_letter(indexes[-1])
        return f"=SUM({start}{row}:{end}{row})"
    refs = [
        f"{get_column_letter(idx)}{row}"
        for idx, item in enumerate(cols, start=3)
        if item["kind"] == "fy_total"
    ]
    return f"=SUM({','.join(refs)})"


def _v02_status_colors(status: str) -> tuple[str, str]:
    if status == V02_STATUS_MISSING:
        return V02_MISSING_DATA_BG, V02_MISSING_TEXT
    return V02_UNSELECTED_DATA_BG, V02_UNSELECTED_TEXT


def _v02_fully_selected_fys(periods: list[str]) -> list[str]:
    selected = set(periods)
    return [
        fy
        for fy in sorted({_fy_of(period) for period in periods})
        if all(_period_for(fy, month) in selected for month in MONTHS)
    ]


def _v02_autofit_columns(ws) -> None:
    """Apply bounded content-fit widths without widening the merged title."""
    merged_coordinates = {
        cell.coordinate
        for merged_range in ws.merged_cells.ranges
        for row in ws[merged_range.coord]
        for cell in row
    }
    merged_top_left_coordinates = {
        ws.cell(merged_range.min_row, merged_range.min_col).coordinate
        for merged_range in ws.merged_cells.ranges
    }
    total_columns = {
        column
        for column in range(3, ws.max_column + 1)
        if str(ws.cell(7, column).value or "").endswith("Total")
    }
    month_columns = [
        column
        for column in range(3, ws.max_column + 1)
        if column not in total_columns
    ]
    for column in [1, 2, *month_columns, *sorted(total_columns)]:
        widest = 0.0
        for row in range(1, ws.max_row + 1):
            cell = ws.cell(row, column)
            include_merged_description = (
                column == 2 and cell.coordinate in merged_top_left_coordinates
            )
            if (
                (cell.coordinate in merged_coordinates and not include_merged_description)
                or cell.value in (None, "")
            ):
                continue
            if cell.data_type == "f":
                text = V02_FORMULA_WIDTH_SAMPLE
            elif isinstance(cell.value, (int, float)):
                text = "-" if cell.value == 0 else f"{cell.value:.2f}"
            else:
                text = max(str(cell.value).splitlines(), key=len)
            font_size = float(cell.font.sz or 9)
            widest = max(widest, len(text) * (font_size / 11))
        letter = get_column_letter(column)
        if column == 1:
            minimum, maximum = V02_TABLE_MIN_WIDTH, V02_TABLE_MAX_WIDTH
        elif column == 2:
            minimum, maximum = V02_DESCRIPTION_MIN_WIDTH, V02_DESCRIPTION_MAX_WIDTH
        elif column in total_columns:
            minimum, maximum = V02_TOTAL_MIN_WIDTH, V02_TOTAL_MAX_WIDTH
        else:
            minimum, maximum = V02_MONTH_MIN_WIDTH, V02_MONTH_MAX_WIDTH
        ws.column_dimensions[letter].width = max(minimum, min(maximum, widest + 2.0))


def _v02_set_table5_description(cell, first_line: str, second_line: str) -> None:
    """Use the approved two-line Table 5 treatment with the State line emphasised."""
    cell.value = CellRichText(
        first_line,
        TextBlock(InlineFont(rFont="Ubuntu", sz=9, b=True, color=V02_TEXT), f"\n{second_line}"),
    )
    cell.alignment = Alignment(horizontal="left", vertical="center", wrap_text=True)


def _font(bold: bool = False, size: float = 9.5, color: str = COL_DATA_TEXT, italic: bool = False) -> Font:
    return Font(name="Calibri", bold=bold, size=size, color=color, italic=italic)


def _fill(color: str) -> PatternFill:
    return PatternFill("solid", fgColor=color)


def _side(style: str = "thin", color: str = COL_GRID) -> Side:
    return Side(style=style, color=color)


def _border(style: str = "thin", color: str = COL_GRID) -> Border:
    side = _side(style, color)
    return Border(left=side, right=side, top=side, bottom=side)


def _cell(ws, row: int, col: int, value=None, *, bg=COL_ROW_WHITE, bold=False, color=COL_DATA_TEXT, align="left", size=9.5, italic=False, num=False, wrap=False):
    cell = ws.cell(row, col, value)
    cell.fill = _fill(bg)
    cell.font = _font(bold=bold, size=size, color=color, italic=italic)
    cell.alignment = Alignment(horizontal=align, vertical="center", wrap_text=wrap)
    cell.border = _border()
    if num:
        cell.number_format = NUM
    return cell


def _period_col_indexes(cols: list[dict[str, str]], fy: str | None = None) -> list[int]:
    return [idx for idx, col in enumerate(cols, start=3) if col["kind"] == "period" and (fy is None or col["fy"] == fy)]


def _sum_formula(row: int, cols: list[dict[str, str]], fy: str | None = None) -> str:
    refs = [f"{get_column_letter(idx)}{row}" for idx in _period_col_indexes(cols, fy)]
    return f"=SUM({','.join(refs)})" if refs else ""


def _value_cells(row: int, cols: list[dict[str, str]]) -> list[tuple[int, dict[str, str]]]:
    return list(enumerate(cols, start=3))


def _setup_sheet(ws, cols: list[dict[str, str]], title: str, gstin: str, trade_name: str, legal_name: str, metadata: dict[str, dict[str, str]], tab_color: str) -> None:
    total_cols = len(cols) + 2
    ws.sheet_properties.tabColor = tab_color
    ws.freeze_panes = "C16"
    ws.column_dimensions["A"].width = 10
    ws.column_dimensions["B"].width = 48
    for col in range(3, total_cols + 1):
        ws.column_dimensions[get_column_letter(col)].width = 16 if col == total_cols else 14

    ws.merge_cells(start_row=1, start_column=1, end_row=1, end_column=total_cols)
    title_cell = _cell(ws, 1, 1, f"{trade_name or legal_name or gstin}   |   {title}", bg=COL_HDR_PRIMARY, bold=True, color=COL_HEADER_TEXT, size=13, align="center")
    _set_literal_text(title_cell, title_cell.value)
    ws.row_dimensions[1].height = 28

    mid = max(5, total_cols // 2)
    ws.merge_cells(start_row=2, start_column=1, end_row=2, end_column=mid)
    ws.merge_cells(start_row=2, start_column=mid + 1, end_row=2, end_column=total_cols)
    _cell(ws, 2, 1, f"GSTIN: {gstin}", bg=COL_HDR_SECONDARY, color=COL_HEADER_TEXT, size=10)
    _cell(ws, 2, mid + 1, f"Legal Name: {legal_name}", bg=COL_HDR_SECONDARY, color=COL_HEADER_TEXT, size=10)
    ws.row_dimensions[2].height = 18

    _cell(ws, 3, 1, "Hidden ARN metadata", bg=COL_HDR_TERTIARY, color=COL_HEADER_TEXT, size=9)
    for idx, col in _value_cells(3, cols):
        if col["kind"] == "period":
            meta = metadata.get(col["period"], {})
            value = meta.get("arn", "")
        else:
            value = ""
        cell = _cell(ws, 3, idx, value, bg=COL_HDR_TERTIARY, color=COL_HEADER_TEXT, size=9)
        _set_literal_text(cell, value)
    ws.row_dimensions[3].hidden = True

    _cell(ws, 4, 1, "Hidden Date metadata", bg=COL_HDR_TERTIARY, color=COL_HEADER_TEXT, size=9)
    for idx, col in _value_cells(4, cols):
        if col["kind"] == "period":
            meta = metadata.get(col["period"], {})
            value = meta.get("arn_date", "")
        else:
            value = ""
        cell = _cell(ws, 4, idx, value, bg=COL_HDR_TERTIARY, color=COL_HEADER_TEXT, size=9)
        _set_literal_text(cell, value)
    ws.row_dimensions[4].hidden = True

    for c in range(1, 3):
        _cell(ws, 5, c, "", bg=COL_HDR_SECONDARY, bold=True, color=COL_HEADER_TEXT, align="center")
    fy_start = 3
    active_fy = cols[0]["fy"] if cols else ""
    for idx, col in _value_cells(5, cols):
        if col["kind"] == "period" and col["fy"] != active_fy:
            ws.merge_cells(start_row=5, start_column=fy_start, end_row=5, end_column=idx - 2)
            _cell(ws, 5, fy_start, f"FY {active_fy}", bg=COL_HDR_SECONDARY, bold=True, color=COL_HEADER_TEXT, align="center")
            fy_start = idx
            active_fy = col["fy"]
        if col["kind"] != "period" and active_fy:
            ws.merge_cells(start_row=5, start_column=fy_start, end_row=5, end_column=idx - 1)
            _cell(ws, 5, fy_start, f"FY {active_fy}", bg=COL_HDR_SECONDARY, bold=True, color=COL_HEADER_TEXT, align="center")
            active_fy = ""
        _cell(ws, 5, idx, "" if col["kind"] == "period" else col["label"], bg=COL_HDR_SECONDARY, bold=True, color=COL_HEADER_TEXT, align="center")

    for col, label in enumerate(["Table", "Description"], start=1):
        _cell(ws, 6, col, label, bg=COL_HDR_PRIMARY, bold=True, color=COL_HEADER_TEXT, align="center")
    for idx, col in _value_cells(6, cols):
        _cell(ws, 6, idx, col["label"], bg=COL_TOTAL_BG if col["kind"] != "period" else COL_HDR_PRIMARY, bold=True, color=COL_TOTAL_TEXT if col["kind"] != "period" else COL_HEADER_TEXT, align="center", wrap=True)
    ws.row_dimensions[6].height = 20
    ws.print_title_rows = "1:6"
    ws.page_setup.orientation = "landscape"
    ws.page_setup.fitToWidth = 1
    ws.page_setup.fitToHeight = 0


def _apply_row_style(ws, row: int, row_type: str, total_cols: int) -> None:
    if row_type == ROW_SECTION_HEADER:
        for c in range(1, total_cols + 1):
            cell = ws.cell(row, c)
            cell.fill = _fill(COL_HDR_PRIMARY)
            cell.font = _font(True, 10, COL_HEADER_TEXT)
            cell.border = Border(top=_side("medium", COL_ROW_WHITE), bottom=_side("thin", COL_TOTAL_BORDER))
        ws.row_dimensions[row].height = 18
    elif row_type == ROW_SUBSECTION_HEADER:
        for c in range(1, total_cols + 1):
            cell = ws.cell(row, c)
            cell.fill = _fill(COL_HDR_SECONDARY)
            cell.font = _font(True, 9.5, COL_HEADER_TEXT)
        ws.row_dimensions[row].height = 16
    elif row_type == ROW_TOTAL:
        for c in range(1, total_cols + 1):
            cell = ws.cell(row, c)
            cell.fill = _fill(COL_TOTAL_BG)
            cell.font = _font(True, 9.5, COL_TOTAL_TEXT)
            cell.border = Border(top=_side("thin", COL_TOTAL_BORDER), bottom=_side("medium", COL_TOTAL_BORDER), left=_side("thin", COL_GRID), right=_side("thin", COL_GRID))
        ws.row_dimensions[row].height = 16
    else:
        bg = COL_ROW_ALT if row % 2 else COL_ROW_WHITE
        for c in range(1, total_cols + 1):
            cell = ws.cell(row, c)
            cell.fill = _fill(bg)
            cell.font = _font(False, 9.5, COL_DATA_TEXT)
            cell.border = _border()
        ws.row_dimensions[row].height = 15


def _write_structure_row(ws, row: int, row_type: str, ref: str, desc: str, tax: str, cols: list[dict[str, str]], values: dict[str, object] | None = None, *, unavailable: set[str] = frozenset()) -> None:
    _cell(ws, row, 1, ref)
    _cell(ws, row, 2, " - ".join(filter(None, (desc, tax))), wrap=True)
    _apply_row_style(ws, row, row_type, len(cols) + 2)
    values = values or {}
    for idx, col in _value_cells(row, cols):
        partial = False
        if col["kind"] == "period":
            value = values.get(col["period"], "")
        else:
            fy = col["fy"] if col["kind"] == "fy_total" else None
            periods = [cols[i - 3]["period"] for i in _period_col_indexes(cols, fy)]
            amounts = [values.get(period) for period in periods]
            has_values = any(isinstance(amount, (int, float)) or isinstance(amount, str) and amount.startswith("=") for amount in amounts)
            value = _sum_formula(row, cols, fy) if has_values and row_type in {ROW_DATA, ROW_TOTAL} else ""
            partial = bool(value and unavailable.intersection(periods))
        cell = _cell(ws, row, idx, value, bg=ws.cell(row, 1).fill.fgColor.rgb[-6:], bold=row_type == ROW_TOTAL, color=COL_TOTAL_TEXT if row_type == ROW_TOTAL else COL_DATA_TEXT, align="right", num=row_type in {ROW_DATA, ROW_TOTAL})
        if partial:
            cell.number_format = '#,##,##0.00" (Partial)";[Red]-#,##,##0.00" (Partial)";0.00" (Partial)"'
            ws.column_dimensions[cell.column_letter].width = max(ws.column_dimensions[cell.column_letter].width, 24)
    if row_type == ROW_DATA and tax:
        ws.cell(row, 2).font = _font(False, 9, COL_HDR_TERTIARY, True)


def _attr_values(cols: list[dict[str, str]], records: dict[str, GSTR3BRecord], attr: str) -> dict[str, object]:
    return {col["period"]: getattr(records[col["period"]], attr, 0.0) if col["kind"] == "period" and col["period"] in records else "" for col in cols if col["kind"] == "period"}


def _sum_row_values(cols: list[dict[str, str]], rows: list[int]) -> dict[str, str]:
    return {col["period"]: f"=SUM({','.join(f'{get_column_letter(idx)}{r}' for r in rows)})" for idx, col in _value_cells(0, cols) if col["kind"] == "period"}


def _build_summary(
    ws,
    cols: list[dict[str, str]],
    records: dict[str, GSTR3BRecord],
    gstin: str,
    trade_name: str,
    legal_name: str,
    metadata: dict[str, dict[str, str]],
) -> None:
    """Build the code-defined v0.2-style GSTR 3B Conso first sheet."""
    last_col = len(cols) + 2
    single_fy_total = len([col for col in cols if col["kind"] == "fy_total"]) == 1
    ws.sheet_properties.tabColor = V02_TITLE_BG
    ws.column_dimensions["A"].width = 5.625
    ws.column_dimensions["B"].width = 27.0
    for idx, col in enumerate(cols, start=3):
        if col["kind"] == "period":
            width = V02_MONTH_WIDTHS[col["period"][:2]]
        elif col["kind"] == "grand_total":
            width = 9.5
        else:
            width = 9.25
        ws.column_dimensions[get_column_letter(idx)].width = width

    for idx in range(1, last_col + 1):
        _v02_set_cell(ws, 1, idx, "", bg=V02_TITLE_BG, bold=True, size=15, color="FFFFFF", align="center")
    ws.merge_cells(start_row=1, start_column=1, end_row=1, end_column=last_col)
    completed_fys = _v02_fully_selected_fys(list(records))
    fy_tag = f"  |  FY {' & '.join(completed_fys)}" if completed_fys else ""
    title = f"{trade_name or legal_name or gstin}  |  GSTIN: {gstin}{fy_tag}  |  Consolidated GSTR 3B"
    _v02_set_cell(ws, 1, 1, title, bg=V02_TITLE_BG, bold=True, size=15, color="FFFFFF", align="center", literal=True)
    ws.row_dimensions[1].height = 29.1

    identity = [
        (2, "1", "GSTIN", gstin),
        (3, "2(a)", "Legal Name", legal_name),
        (4, "2(b)", "Trade Name", trade_name),
    ]
    for row, ref, label, value in identity:
        for idx in range(1, last_col + 1):
            _v02_set_cell(ws, row, idx, "", bg=V02_IDENTITY_BG, bold=True, size=10, color="303842", literal=True)
        _v02_set_cell(ws, row, 1, ref, bg=V02_IDENTITY_BG, bold=True, size=10, color="303842", align="center", literal=True)
        ws.merge_cells(start_row=row, start_column=2, end_row=row, end_column=3)
        _v02_set_cell(ws, row, 2, label, bg=V02_IDENTITY_BG, bold=True, size=10, color="303842", literal=True)
        ws.merge_cells(start_row=row, start_column=4, end_row=row, end_column=last_col)
        _v02_set_cell(ws, row, 4, value, bg=V02_IDENTITY_BG, bold=True, size=10, color="303842", literal=True)
        ws.row_dimensions[row].height = 21
        ws.row_dimensions[row].hidden = True

    for row, ref, label, key, height, metadata_size in [
        (5, "2(c)", "Application Reference Number", "arn", 21, 4),
        (6, "2(d)", "Date of ARN", "arn_date", 25.5, 8),
    ]:
        for idx in range(1, last_col + 1):
            _v02_set_cell(ws, row, idx, "", bg=V02_DATA_BG, size=9, literal=True)
        _v02_set_cell(ws, row, 1, ref, bg=V02_DATA_BG, size=9, align="center", literal=True)
        _v02_set_cell(ws, row, 2, label, bg=V02_DATA_BG, size=9, literal=True)
        for idx, col in enumerate(cols, start=3):
            value = metadata.get(col["period"], {}).get(key, "") if col["kind"] == "period" else ""
            _v02_set_cell(ws, row, idx, value, bg=V02_DATA_BG, size=metadata_size, literal=True)
        ws.row_dimensions[row].height = height
        ws.row_dimensions[row].hidden = True

    _v02_set_cell(ws, 7, 1, "Table", bg=V02_HEADER_BG, bold=True, color="FFFFFF", align="center", literal=True)
    _v02_set_cell(ws, 7, 2, "Description", bg=V02_HEADER_BG, bold=True, color="FFFFFF", align="center", literal=True)
    for idx, col in enumerate(cols, start=3):
        bg = V02_HEADER_BG
        color = "FFFFFF"
        comment = None
        if col["kind"] == "period" and col["status"] == V02_STATUS_UNSELECTED:
            bg, color = V02_UNSELECTED_HEADER_BG, V02_UNSELECTED_TEXT
            comment = "This period was not selected for this export."
        elif col["kind"] == "period" and col["status"] == V02_STATUS_MISSING:
            bg, color = V02_MISSING_HEADER_BG, V02_MISSING_TEXT
            comment = "This period was selected, but filed GSTR 3B data was unavailable or could not be parsed."
        elif col["kind"] == "fy_total" and single_fy_total:
            bg, color = V02_HEADER_BG, "FFFFFF"
        elif col["kind"] == "fy_total":
            bg, color = V02_FY_TOTAL_BG, "313940"
        elif col["kind"] == "grand_total":
            bg, color = V02_GRAND_TOTAL_BG, "313940"
        cell = _v02_set_cell(ws, 7, idx, col["label"], bg=bg, bold=True, color=color, align="center", literal=True)
        if comment:
            cell.comment = Comment(comment, "User")
    ws.row_dimensions[7].height = 24

    r = 8

    def style_row(row: int, row_type: str, ref: str, desc: str, *, height: float | None = None) -> None:
        if row_type == "section":
            bg, color, bold, size, top, bottom = V02_SECTION_BG, "FFFFFF", True, 10, "thin", "thin"
            row_height = height or 23.1
        elif row_type in {"subsection", "computed_header"}:
            bg, color, bold, size, top, bottom = V02_SUBSECTION_BG, V02_SUBSECTION_TEXT, True, 9, "thin", "thin"
            row_height = height or 20.1
        elif row_type == "itc_total":
            bg, color, bold, size, top, bottom = V02_TOTAL_BG, V02_TOTAL_TEXT, True, 9, "medium", "thin"
            row_height = height or 20.1
        elif row_type == "itc_reversed_total":
            bg, color, bold, size, top, bottom = V02_TOTAL_BG, V02_TEXT, True, 9, "medium", "thin"
            row_height = height or 20.1
        elif row_type == "computed_data":
            bg = V02_DATA_ALT_BG if row % 2 == 0 else V02_DATA_BG
            color, bold, size, top, bottom = V02_TEXT, True, 9, "thin", "thin"
            row_height = height or 18
        elif row_type == "wip":
            bg, color, bold, size, top, bottom = V02_SUBSECTION_BG, V02_SUBSECTION_TEXT, True, 9, "thin", "thin"
            row_height = height or 15
        elif row_type == "note":
            bg, color, bold, size, top, bottom = V02_DATA_ALT_BG, V02_TEXT, False, 9, "thin", "thin"
            row_height = height
        else:
            bg = V02_DATA_ALT_BG if row % 2 == 0 else V02_DATA_BG
            color, bold, size, top, bottom = V02_TEXT, False, 9, "thin", "thin"
            row_height = height or 18
        border = _v02_border(top=top, bottom=bottom)
        for idx in range(1, last_col + 1):
            _v02_set_cell(ws, row, idx, "", bg=bg, bold=bold, size=size, color=color, border=border, literal=True)
        _v02_set_cell(ws, row, 1, ref, bg=bg, bold=bold, size=size, color=color, border=border, literal=True)
        _v02_set_cell(ws, row, 2, desc, bg=bg, bold=bold, size=size, color=color, border=border, literal=True)
        ref_cell = ws.cell(row, 1)
        ref_size = 10 if row_type == "section" else (9 if row_type in {"itc_total", "itc_reversed_total"} else 8)
        ref_cell.font = _v02_font(bold=bold, size=ref_size, color=color)
        ref_cell.alignment = Alignment(horizontal="center", vertical="center", wrap_text=False)
        if row_type in {"section", "subsection", "computed_header", "wip", "note"}:
            ws.merge_cells(start_row=row, start_column=2, end_row=row, end_column=last_col)
        if row_height is not None:
            ws.row_dimensions[row].height = row_height

    def write_values(
        row: int,
        *,
        attr: str | None = None,
        monthly_formula=None,
        intentionally_empty: bool = False,
        normal_total_text: bool = False,
    ) -> None:
        base_bg = ws.cell(row, 1).fill.fgColor.rgb[-6:]
        base_bold = bool(ws.cell(row, 1).font.bold)
        base_color = ws.cell(row, 1).font.color.rgb[-6:] if ws.cell(row, 1).font.color and ws.cell(row, 1).font.color.type == "rgb" else V02_TEXT
        for idx, col in enumerate(cols, start=3):
            if intentionally_empty:
                _v02_set_cell(ws, row, idx, "", bg=base_bg, bold=base_bold, color=base_color, align="center", literal=True)
                continue
            if col["kind"] == "period":
                if col["status"] != V02_STATUS_AVAILABLE:
                    bg, color = _v02_status_colors(col["status"])
                    _v02_set_cell(ws, row, idx, "-", bg=bg, bold=base_bold, color=color, align="center", literal=True)
                elif monthly_formula is not None:
                    formula = monthly_formula(get_column_letter(idx))
                    _v02_set_cell(ws, row, idx, formula, bg=base_bg, bold=base_bold, color=base_color, align="right", num=True)
                else:
                    record = records[col["period"]]
                    value = _v02_decimal(getattr(record, attr, 0.0)) if attr else 0.0
                    align = "center" if value == 0 else "right"
                    _v02_set_cell(ws, row, idx, value, bg=base_bg, bold=base_bold, color=base_color, align=align, num=True)
            else:
                bg = base_bg if single_fy_total and col["kind"] == "fy_total" else (V02_GRAND_TOTAL_BG if col["kind"] == "grand_total" else V02_FY_TOTAL_BG)
                border = _v02_border(
                    left="medium" if col["kind"] == "fy_total" else "thin",
                    right="medium" if col["kind"] == "grand_total" else "thin",
                    top="medium" if ws.cell(row, 1).border.top.style == "medium" else "thin",
                )
                _v02_set_cell(
                    ws,
                    row,
                    idx,
                    _v02_total_formula(row, cols, col),
                    bg=bg,
                    bold=base_bold if single_fy_total and col["kind"] == "fy_total" else True,
                    color=base_color if normal_total_text or (single_fy_total and col["kind"] == "fy_total") else ("313940" if ws.cell(row, 1).font.color.rgb[-6:] != V02_TOTAL_TEXT else V02_TOTAL_TEXT),
                    align="right",
                    num=True,
                    border=border,
                )

    def add(
        row_type: str,
        ref: str,
        desc: str,
        *,
        attr: str | None = None,
        formula=None,
        empty: bool = False,
        height: float | None = None,
    ) -> int:
        nonlocal r
        style_row(r, row_type, ref, desc, height=height)
        current = r
        if row_type in {"data", "computed_data", "itc_total", "itc_reversed_total"}:
            write_values(
                r,
                attr=attr,
                monthly_formula=formula,
                intentionally_empty=empty,
                normal_total_text=row_type == "itc_reversed_total",
            )
        r += 1
        return current

    add("section", "3.1", "Details of Outward supplies and inward supplies liable to reverse charge", height=24)
    add("subsection", "3.1(a)", "Outward Taxable Supplies")
    r31a_txval = add("data", "3.1(a)", "Taxable Value", attr="t31a_txval")
    r31a_igst = add("data", "3.1(a)", "IGST", attr="t31a_igst")
    r31a_cgst = add("data", "3.1(a)", "CGST", attr="t31a_cgst")
    r31a_sgst = add("data", "3.1(a)", "SGST", attr="t31a_sgst")
    r31a_cess = add("data", "3.1(a)", "Cess", attr="t31a_cess")
    add("subsection", "3.1(b)", "Zero Rated Outward Supplies")
    r31b_txval = add("data", "3.1(b)", "Taxable Value", attr="t31b_txval")
    r31b_igst = add("data", "3.1(b)", "IGST", attr="t31b_igst")
    r31b_cess = add("data", "3.1(b)", "Cess", attr="t31b_cess")
    add("subsection", "3.1(c)", "Nil Rated / Exempt Outward Supplies")
    r31c_txval = add("data", "3.1(c)", "Taxable Value", attr="t31c_txval")
    add("subsection", "3.1(d)", "Inward Supplies Liable to RCM")
    r31d_txval = add("data", "3.1(d)", "Taxable Value", attr="t31d_txval")
    r31d_igst = add("data", "3.1(d)", "IGST", attr="t31d_igst")
    r31d_cgst = add("data", "3.1(d)", "CGST", attr="t31d_cgst")
    r31d_sgst = add("data", "3.1(d)", "SGST", attr="t31d_sgst")
    r31d_cess = add("data", "3.1(d)", "Cess", attr="t31d_cess")
    add("subsection", "3.1(e)", "Non-GST Outward Supplies")
    r31e_txval = add("data", "3.1(e)", "Taxable Value", attr="t31e_txval")
    add("subsection", "3.1.1(i)", "Supplies Notified under Section 9(5) - where ECO Pays Tax*")
    r311i_igst = add("data", "3.1.1(i)", "IGST", attr="t311i_igst")
    r311i_cgst = add("data", "3.1.1(i)", "CGST", attr="t311i_cgst")
    r311i_sgst = add("data", "3.1.1(i)", "SGST", attr="t311i_sgst")
    r311i_cess = add("data", "3.1.1(i)", "Cess", attr="t311i_cess")
    add("subsection", "3.1.1(ii)", "Supplies Notified under Section 9(5) - where Registered Person through ECO")
    r311ii_txval = add("data", "3.1.1(ii)", "Taxable Value", attr="t311ii_txval")

    r_out_excl_header = add("computed_header", "Σ", "Total Outward Supplies (excl. RCM)")
    row_refs_excl = [r31a_txval, r31b_txval, r31c_txval, r31e_txval, r311ii_txval]
    r_out_excl_tx = add("computed_data", "Σ", "Taxable Value", formula=lambda c: f"=SUM({','.join(f'{c}{row}' for row in row_refs_excl)})")
    r_out_excl_igst = add("computed_data", "Σ", "IGST", formula=lambda c: f"=SUM({c}{r31a_igst},{c}{r31b_igst},{c}{r311i_igst})")
    r_out_excl_cgst = add("computed_data", "Σ", "CGST", formula=lambda c: f"=SUM({c}{r31a_cgst},{c}{r311i_cgst})")
    r_out_excl_sgst = add("computed_data", "Σ", "SGST", formula=lambda c: f"=SUM({c}{r31a_sgst},{c}{r311i_sgst})")
    r_out_excl_cess = add("computed_data", "Σ", "Cess", formula=lambda c: f"=SUM({c}{r31a_cess},{c}{r31b_cess},{c}{r311i_cess})")
    ws.cell(r_out_excl_header, 2).comment = Comment(
        "RCM under 3.1(d) is excluded. Taxable Value includes 3.1.1(ii); tax heads include 3.1.1(i), as directed for this consolidated view.",
        "User",
    )

    r_out_incl_header = add("computed_header", "Σ", "Total Outward Supplies & Inward Supplies Liable to RCM")
    add("computed_data", "Σ", "Taxable Value", formula=lambda c: f"={c}{r_out_excl_tx}+{c}{r31d_txval}")
    add("computed_data", "Σ", "IGST", formula=lambda c: f"={c}{r_out_excl_igst}+{c}{r31d_igst}")
    add("computed_data", "Σ", "CGST", formula=lambda c: f"={c}{r_out_excl_cgst}+{c}{r31d_cgst}")
    add("computed_data", "Σ", "SGST", formula=lambda c: f"={c}{r_out_excl_sgst}+{c}{r31d_sgst}")
    add("computed_data", "Σ", "Cess", formula=lambda c: f"={c}{r_out_excl_cess}+{c}{r31d_cess}")
    ws.cell(r_out_incl_header, 2).comment = Comment(
        "This total adds 3.1(d) RCM to the preceding consolidated outward total. 3.1.1(i) remains included.",
        "User",
    )

    add("section", "3.2", "Inter-State Supplies, out of 3.1(a) and 3.1.1(i)")
    for desc, prefix in [
        ("Supplies to Unregistered Persons", "t32_unreg"),
        ("Supplies to Composition Taxable Persons", "t32_comp"),
        ("Supplies to UIN Holders", "t32_uin"),
    ]:
        add("subsection", "3.2", desc)
        add("data", "3.2", "Taxable Value", attr=f"{prefix}_txval")
        add("data", "3.2", "IGST", attr=f"{prefix}_igst")

    add("section", "4", "Eligible ITC")
    itc_rows: dict[str, list[int]] = {tax: [] for tax in ("igst", "cgst", "sgst", "cess")}
    for ref, desc, prefix, taxes in [
        ("4(A)(1)", "Import of Goods", "t4a1", ("IGST", "Cess")),
        ("4(A)(2)", "Import of Services", "t4a2", ("IGST", "Cess")),
        ("4(A)(3)", "Inward Supplies Liable to RCM", "t4a3", ("IGST", "CGST", "SGST", "Cess")),
        ("4(A)(4)", "Inward Supplies from ISD", "t4a4", ("IGST", "CGST", "SGST", "Cess")),
        ("4(A)(5)", "All Other ITC", "t4a5", ("IGST", "CGST", "SGST", "Cess")),
    ]:
        add("subsection", ref, desc)
        for tax in taxes:
            row = add("data", ref, tax, attr=f"{prefix}_{tax.lower()}")
            itc_rows[tax.lower()].append(row)
    all_itc_rows = [row for rows in itc_rows.values() for row in rows]
    r_itc_a = add("itc_total", "Σ", "Total Gross ITC Available [A]", formula=lambda c: f"=SUM({','.join(f'{c}{row}' for row in all_itc_rows)})")

    reversal_rows: dict[str, list[int]] = {tax: [] for tax in ("igst", "cgst", "sgst", "cess")}
    for ref, desc, prefix in [
        ("4(B)(1)", "As per Rules 38, 42 & 43 and Section 17(5) [Permanent Reversal]", "t4b1"),
        ("4(B)(2)", "Others [Temporary Reversal]", "t4b2"),
    ]:
        add("subsection", ref, desc)
        for tax in ("IGST", "CGST", "SGST", "Cess"):
            row = add("data", ref, tax, attr=f"{prefix}_{tax.lower()}")
            reversal_rows[tax.lower()].append(row)
    all_reversal_rows = [row for rows in reversal_rows.values() for row in rows]
    r_itc_b = add("itc_reversed_total", "Σ", "Total ITC Reversed [B]", formula=lambda c: f"=SUM({','.join(f'{c}{row}' for row in all_reversal_rows)})")
    add("subsection", "4(C)", "Net ITC Available [C] = [A] - [B]")
    for tax in ("IGST", "CGST", "SGST", "Cess"):
        a_rows = itc_rows[tax.lower()]
        b_rows = reversal_rows[tax.lower()]
        add(
            "computed_data",
            "4(C)",
            tax,
            formula=lambda c, a_rows=a_rows, b_rows=b_rows: f"=SUM({','.join(f'{c}{row}' for row in a_rows)})-SUM({','.join(f'{c}{row}' for row in b_rows)})",
        )
    add("itc_total", "Σ", "Net ITC Available", formula=lambda c: f"={c}{r_itc_a}-{c}{r_itc_b}")
    for ref, desc, prefix in [
        ("4(D)(1)", "ITC Reclaimed (Reversed under 4(B)(2) Earlier)", "t4d1"),
        ("4(D)(2)", "Ineligible ITC u/s 16(4) & PoS Restricted", "t4d2"),
    ]:
        add("subsection", ref, desc)
        for tax in ("IGST", "CGST", "SGST", "Cess"):
            add("data", ref, tax, attr=f"{prefix}_{tax.lower()}")

    add("section", "5", "Inward Supplies - Exempt, Nil-Rated and Non-GST")
    for first_line, second_line, attr in [
        ("Composition / Exempt / Nil-Rated", "- Outside State", "t5_exempt_inter"),
        ("Composition / Exempt / Nil-Rated", "- Inside State", "t5_exempt_intra"),
        ("Non-GST Supplies", "- Outside State", "t5_nongst_inter"),
        ("Non-GST Supplies", "- Inside State", "t5_nongst_intra"),
    ]:
        table5_row = add("data", "5", f"{first_line}\n{second_line}", attr=attr, height=30)
        _v02_set_table5_description(ws.cell(table5_row, 2), first_line, second_line)

    add("section", "5.1", "Interest and Late Fee for Previous Tax Period")
    add("subsection", "5.1", "System Computed Interest")
    for tax in ("IGST", "CGST", "SGST", "Cess"):
        add("data", "5.1", tax, empty=True)
    add("subsection", "5.1", "Interest Paid")
    for tax in ("IGST", "CGST", "SGST", "Cess"):
        add("data", "5.1", tax, attr=f"t51_intr_{tax.lower()}")
    add("subsection", "5.1", "Late Fee")
    add("data", "5.1", "Late Fee - CGST", attr="t51_ltfee_cgst")
    add("data", "5.1", "Late Fee - SGST", attr="t51_ltfee_sgst")

    add("section", "6.1", "Payment of Tax")
    add("subsection", "6.1(A)", "Tax Payable - Other than RCM")
    for tax in ("IGST", "CGST", "SGST", "Cess"):
        add("data", "6.1(A)", tax, attr=f"t61a_{tax.lower()}_payable")
    add("subsection", "6.1(A)", "Adjustment of Negative Liability of Previous Tax Period - Other than RCM")
    negative_rows = [
        add("data", "6.1(A)", tax, attr=f"t61a_{tax.lower()}_negliab")
        for tax in ("IGST", "CGST", "SGST", "Cess")
    ]
    add("itc_total", "Σ", "Total - Adjustment Other than RCM", formula=lambda c: f"=SUM({c}{negative_rows[0]}:{c}{negative_rows[-1]})")
    add("subsection", "6.1(A)", "Tax Paid - ITC utilisation")
    for label, attr in [
        ("IGST Liability - by IGST Credit", "t61a_igst_by_igst"),
        ("IGST Liability - by CGST Credit", "t61a_igst_by_cgst"),
        ("IGST Liability - by SGST Credit", "t61a_igst_by_sgst"),
        ("CGST Liability - by IGST Credit", "t61a_cgst_by_igst"),
        ("CGST Liability - by CGST Credit", "t61a_cgst_by_cgst"),
        ("SGST Liability - by IGST Credit", "t61a_sgst_by_igst"),
        ("SGST Liability - by SGST Credit", "t61a_sgst_by_sgst"),
        ("Cess Liability - by CESS Credit", "t61a_cess_by_cess"),
    ]:
        add("data", "6.1(A)", label, attr=attr)
    add("subsection", "6.1(A)", "Tax Paid in Cash")
    for tax in ("IGST", "CGST", "SGST", "Cess"):
        add("data", "6.1(A)", tax, attr=f"t61a_{tax.lower()}_cash")
    add("subsection", "6.1(A)", "Interest Paid in Cash")
    for tax in ("IGST", "CGST", "SGST", "Cess"):
        attr = f"t61a_{tax.lower()}_intr" if tax != "Cess" else None
        add("data", "6.1(A)", tax, attr=attr)
    add("subsection", "6.1(A)", "Late Fees Paid in Cash")
    for tax in ("IGST", "CGST", "SGST", "Cess"):
        attr = f"t61a_{tax.lower()}_ltfee" if tax in {"CGST", "SGST"} else None
        add("data", "6.1(A)", tax, attr=attr)
    add("subsection", "6.1(B)", "Adjustment of Negative Liability of Previous Tax Period - RCM")
    for tax in ("IGST", "CGST", "SGST", "Cess"):
        add("data", "6.1(B)", tax, attr=f"t61b_{tax.lower()}_negliab")
    add("subsection", "6.1(B)", "Tax Paid in Cash - RCM")
    for tax in ("IGST", "CGST", "SGST", "Cess"):
        add("data", "6.1(B)", tax, attr=f"t61b_{tax.lower()}_cash")

    wip_row = add("wip", "!", "Breakup of tax liability declared (for interest computation) - WIP")
    ws.row_dimensions[wip_row].hidden = True
    add("note", "", "* Exclude from own turnover if you are the ECO.")

    ws.freeze_panes = "C8"
    ws.sheet_view.zoomScale = 115
    ws.print_title_rows = "1:7"
    ws.print_area = f"A1:{get_column_letter(last_col)}{r - 1}"
    ws.page_setup.orientation = "landscape"
    ws.page_setup.fitToWidth = 1
    ws.page_setup.fitToHeight = 0
    ws.sheet_properties.pageSetUpPr.fitToPage = True
    ws.page_margins = PageMargins(left=0.25, right=0.25, top=0.57, bottom=0.45, header=0.3, footer=0.3)
    for row in range(1, r):
        ws.cell(row, 1).border = Border(
            left=_v02_side("medium", V02_TITLE_BG),
            right=ws.cell(row, 1).border.right,
            top=ws.cell(row, 1).border.top,
            bottom=ws.cell(row, 1).border.bottom,
        )
        ws.cell(row, last_col).border = Border(
            left=ws.cell(row, last_col).border.left,
            right=_v02_side("medium", V02_TITLE_BG),
            top=ws.cell(row, last_col).border.top,
            bottom=ws.cell(row, last_col).border.bottom,
        )


def _apply_summary_cf(ws, cols: list[dict[str, str]], late_fee_rows: list[int], cross_util_rows: list[int]) -> None:
    start_col = 3
    end_col = 2 + len(cols) - 1
    for row in late_fee_rows:
        rng = f"{get_column_letter(start_col)}{row}:{get_column_letter(end_col)}{row}"
        ws.conditional_formatting.add(rng, CellIsRule(operator="greaterThan", formula=["0"], fill=_fill(COL_CF_LATEFEE), font=_font(True, 9.5, "7F1D1D")))
    for row in cross_util_rows:
        rng = f"{get_column_letter(start_col)}{row}:{get_column_letter(end_col)}{row}"
        ws.conditional_formatting.add(rng, CellIsRule(operator="greaterThan", formula=["0"], fill=_fill(COL_CF_CROSSUTIL), font=_font(False, 9.5, "14532D")))


def _sysgen_values(data, attr: str, tax: str):
    cell = data.rows[attr.removeprefix("itc_")][TAX_HEADS.index(tax)]
    if cell.amount is not None:
        return float(cell.amount)
    return "" if cell.state is CellState.NOT_APPLICABLE else "Not validated (SysGen figure unavailable)"


def _build_validation(ws, cols: list[dict[str, str]], records: dict[str, GSTR3BRecord], sysgen: dict[str, object], gstin: str, trade_name: str, legal_name: str, metadata: dict[str, dict[str, str]], selected_periods: set[str]) -> None:
    _setup_sheet(ws, cols, "SysGen Validation - ITC", gstin, trade_name, legal_name, metadata, COL_HDR_SECONDARY)
    r = 7
    diff_rows: list[int] = []

    def period_values(tax: str, kind: str, sys_attr: str | None = None, filed_prefix: str | None = None):
        values: dict[str, object] = {}
        for col in cols:
            if col["kind"] != "period" or col["period"] not in selected_periods:
                continue
            period = col["period"]
            if kind == "sysgen":
                source = sysgen.get(period, "SysGen PDF missing")
                values[period] = source if isinstance(source, str) else _sysgen_values(source, sys_attr, tax) if sys_attr else ""
            else:
                rec = records.get(period)
                values[period] = getattr(rec, f"{filed_prefix}_{tax.lower()}", "") if rec and filed_prefix else ""
        return values

    def add_compare(ref: str, desc: str, taxes: tuple[str, ...], sys_attr: str | None, filed_prefix: str):
        nonlocal r
        _write_structure_row(ws, r, ROW_SUBSECTION_HEADER, ref, desc, "", cols); r += 1
        for tax in taxes:
            sys_row = r
            sys_values = period_values(tax, "sysgen", sys_attr, filed_prefix)
            sys_missing = {period for period, value in sys_values.items() if isinstance(value, str) and value}
            _write_structure_row(ws, r, ROW_DATA, ref, f"{desc} - {tax}", "SysGen", cols, sys_values, unavailable=sys_missing); r += 1
            filed_row = r
            filed_values = period_values(tax, "filed", sys_attr, filed_prefix)
            filed_missing = {period for period, value in filed_values.items() if not isinstance(value, (int, float))}
            _write_structure_row(ws, r, ROW_DATA, ref, f"{desc} - {tax}", "Filed 3B", cols, filed_values, unavailable=filed_missing); r += 1
            values = {
                col["period"]: f"={get_column_letter(idx)}{filed_row}-{get_column_letter(idx)}{sys_row}"
                for idx, col in _value_cells(r, cols)
                if col["kind"] == "period"
                and isinstance(sys_values.get(col["period"]), (int, float))
                and isinstance(filed_values.get(col["period"]), (int, float))
            }
            diff_missing = sys_missing | {period for period in filed_missing if isinstance(sys_values.get(period), (int, float))}
            _write_structure_row(ws, r, ROW_TOTAL, ref, f"{desc} - {tax}", "Difference", cols, values, unavailable=diff_missing)
            diff_rows.append(r)
            r += 1

    for ref, desc, taxes, sys_attr, prefix in [
        ("4(A)(1)", "Import of Goods", ("IGST", "Cess"), "itc_4a1", "t4a1"),
        ("4(A)(2)", "Import of Services", ("IGST", "Cess"), None, "t4a2"),
        ("4(A)(3)", "Inward RCM", ("IGST", "CGST", "SGST", "Cess"), "itc_4a3_d", "t4a3"),
        ("4(A)(4)", "ISD", ("IGST", "CGST", "SGST", "Cess"), "itc_4a4_d", "t4a4"),
        ("4(A)(5)", "All Other ITC", ("IGST", "CGST", "SGST", "Cess"), "itc_4a5_d", "t4a5"),
        ("4(B)(1)", "Reversal Rules 38/42/43", ("IGST", "CGST", "SGST", "Cess"), None, "t4b1"),
        ("4(B)(2)", "Others", ("IGST", "CGST", "SGST", "Cess"), None, "t4b2"),
        ("4(C)", "Net ITC", ("IGST", "CGST", "SGST", "Cess"), None, "t4c"),
    ]:
        add_compare(ref, desc, taxes, sys_attr, prefix)

    for row in diff_rows:
        rng = f"C{row}:{get_column_letter(2 + len(cols) - 1)}{row}"
        ws.conditional_formatting.add(rng, CellIsRule(operator="notEqual", formula=["0"], fill=_fill(COL_CF_DIFF), font=_font(True, 9.5, COL_TOTAL_TEXT)))
        ws.conditional_formatting.add(rng, CellIsRule(operator="equal", formula=["0"], fill=_fill(COL_ROW_WHITE), font=_font(False, 9.5, "94A3B8")))
    _finish_sheet(ws, r - 1, len(cols) + 2)


def _finish_sheet(ws, max_row: int, max_col: int) -> None:
    ws.print_area = f"A1:{get_column_letter(max_col)}{max_row}"
    medium = _side("medium", COL_HDR_PRIMARY)
    for col in range(1, max_col + 1):
        ws.cell(6, col).border = Border(bottom=_side("medium", COL_TOTAL_BORDER), left=_side("thin", COL_GRID), right=_side("thin", COL_GRID), top=_side("thin", COL_GRID))
    for row in range(1, max_row + 1):
        ws.cell(row, 1).border = Border(left=medium, top=ws.cell(row, 1).border.top, right=ws.cell(row, 1).border.right, bottom=ws.cell(row, 1).border.bottom)
        ws.cell(row, max_col).border = Border(right=medium, top=ws.cell(row, max_col).border.top, left=ws.cell(row, max_col).border.left, bottom=ws.cell(row, max_col).border.bottom)


def _load_json_file(path: Path) -> dict:
    from Application.processing.source_files.read_files import load_source_json
    return load_source_json(path)


def _save_validated_workbook(workbook: Workbook, output_path: Path, *, expect_sysgen_validation: bool = True, **export_context) -> None:
    """Save atomically after a compact structural/formula validation pass."""
    output_path = Path(output_path)
    temp_path = output_path.with_name(f".{output_path.stem}.{uuid4().hex}.tmp.xlsx")
    try:
        if "GSTR 3B Conso" in workbook.sheetnames:
            _v02_autofit_columns(workbook["GSTR 3B Conso"])
        save_export(workbook, temp_path, 'conso', **export_context)
        check = load_workbook(temp_path, data_only=False, read_only=False)
        try:
            expected_sheets = ["GSTR 3B Conso", "SysGen Validation"] if expect_sysgen_validation else ["GSTR 3B Conso"]
            if check.sheetnames != expected_sheets:
                raise ValueError("GSTR 3B workbook sheet structure is invalid.")
            summary = check["GSTR 3B Conso"]
            if summary.freeze_panes != "C8":
                raise ValueError("GSTR 3B Conso freeze pane is invalid.")
            if any(not summary.row_dimensions[row].hidden for row in range(2, 7)):
                raise ValueError("GSTR 3B Conso identity rows must be hidden.")
            formulas = [
                cell.value
                for sheet in check.worksheets
                for row in sheet.iter_rows()
                for cell in row
                if isinstance(cell.value, str) and cell.value.startswith("=")
            ]
            if not formulas:
                raise ValueError("GSTR 3B workbook contains no calculation formulas.")
            error_tokens = ("#REF!", "#DIV/0!", "#VALUE!", "#NAME?", "#N/A")
            if any(token in formula for formula in formulas for token in error_tokens):
                raise ValueError("GSTR 3B workbook contains an invalid formula reference.")
            wip_rows = [
                cell.row
                for cell in summary["B"]
                if isinstance(cell.value, str) and cell.value.startswith("Breakup of tax liability")
            ]
            if len(wip_rows) != 1 or not summary.row_dimensions[wip_rows[0]].hidden:
                raise ValueError("GSTR 3B Conso WIP row must remain hidden.")
            negative_rows = [
                cell.row
                for cell in summary["B"]
                if cell.value == "Adjustment of Negative Liability of Previous Tax Period - Other than RCM"
            ]
            if len(negative_rows) != 1 or summary.row_dimensions[negative_rows[0]].hidden:
                raise ValueError("GSTR 3B negative-liability section must remain visible.")
        finally:
            check.close()
        temp_path.replace(output_path)
    except Exception:
        temp_path.unlink(missing_ok=True)
        raise


@raw_file_run
def export_gstr3b_pdf_first_conso(
    base_dir: Path,
    gstin_folder: str,
    periods: list[str],
    progress_callback: Optional[Callable[[str], None]] = None,
    *,
    db_path: Optional[Path] = None,
    source: str = "auto",
    return_source: bool = False,
    include_sysgen_validation: bool = True,
    failed_periods: Optional[list[str]] = None,
) -> Union[Optional[Path], tuple[Optional[Path], str]]:
    def report(msg: str) -> None:
        if "filed PDF parse error" in msg:
            logger.warning(msg)
        else:
            logger.info(msg)
        if progress_callback:
            progress_callback(msg)

    source = "filesystem"  # Retained aliases never enable database payloads.
    sorted_periods = sorted(periods, key=_period_sort_key)
    if not sorted_periods:
        return (None, "none") if return_source else None
    gstin = extract_gstin_from_folder(gstin_folder)
    pdfs = find_pdf_files(base_dir, gstin_folder, sorted_periods, "GSTR3B", filed_only=True)
    json_files = find_json_files(base_dir, gstin_folder, sorted_periods, "GSTR3B") if source != "db" else {}
    payloads = {}

    records: dict[str, GSTR3BRecord] = {}
    metadata: dict[str, dict[str, str]] = {}
    trade_name = ""
    legal_name = ""
    source_parts: list[str] = []
    for period in sorted_periods:
        loaded = False
        parse_errors: list[Exception] = []
        if period in pdfs:
            try:
                parsed: FiledGSTR3BPDF = parse_filed_gstr3b_pdf(pdfs[period])
                records[period] = _validate_record(parsed.record, gstin, period)
                trade_name = trade_name or parsed.trade_name
                legal_name = legal_name or parsed.legal_name
                metadata[period] = {"arn": parsed.arn, "arn_date": parsed.arn_date}
                source_parts.append("pdf")
                report(f"3B Conso: {period} | filed PDF")
                loaded = True
            except Exception as exc:
                report(f"3B Conso: {period} | filed PDF parse error; trying JSON fallback: {exc}")
                parse_errors.append(exc)
        if not loaded and period in payloads:
            try:
                record = parse_gstr3b_json(json.loads(payloads[period].payload_text or "{}"))
                records[period] = _validate_record(record, gstin, period)
                metadata[period] = {"arn": "", "arn_date": ""}
                source_parts.append("json")
                report(f"3B Conso: {period} | JSON fallback from DB")
                loaded = True
            except Exception as exc:
                report(f"3B Conso: {period} | DB JSON parse error; trying filesystem fallback: {exc}")
                parse_errors.append(exc)
        if not loaded and period in json_files:
            try:
                record = parse_gstr3b_json(_load_json_file(json_files[period]))
                records[period] = _validate_record(record, gstin, period)
                metadata[period] = {"arn": "", "arn_date": ""}
                source_parts.append("json")
                report(f"3B Conso: {period} | JSON fallback from filesystem")
                loaded = True
            except Exception as exc:
                report(f"3B Conso: {period} | filesystem JSON parse error: {exc}")
                parse_errors.append(exc)
        if not loaded:
            if parse_errors and failed_periods is not None:
                failed_periods.append(period)
            records.pop(period, None)
            metadata.pop(period, None)
            report(f"3B Conso: {period} | missing or unusable")
            if parse_errors:
                logger.opt(exception=parse_errors[-1]).error(f"GSTR3B sources failed for {period}")

    if not records:
        return (None, "missing") if return_source else None

    sysgen = {}
    if include_sysgen_validation:
        from Application.processing.conso.sysgen_preflight import preflight_sysgen
        for period, record in preflight_sysgen(base_dir, gstin_folder, _all_fy_periods(sorted_periods), report).items():
            reason = "SysGen identity mismatch" if record.preparation_status == "identity_mismatch" else "SysGen preparation required"
            sysgen[period] = record.sysgen if record.sysgen is not None else f"Not validated ({reason})"

    out_dir = consos_dir(base_dir, gstin_folder)
    out_dir.mkdir(parents=True, exist_ok=True)
    fy_tag = _filename_fy_tag(sorted_periods)
    out_path = _next_export_path(out_dir, "GSTR3B", fy_tag, datetime.now().strftime("%d%m%Y"))
    summary_cols = _summary_columns(sorted_periods, records)
    validation_cols = _columns(sorted_periods)
    wb = Workbook()
    wb.calculation.calcMode = "auto"
    wb.calculation.fullCalcOnLoad = True
    wb.calculation.forceFullCalc = True
    ws = wb.active
    ws.title = "GSTR 3B Conso"
    _build_summary(ws, summary_cols, records, gstin, trade_name, legal_name, metadata)
    if include_sysgen_validation:
        ws2 = wb.create_sheet("SysGen Validation")
        _build_validation(ws2, validation_cols, records, sysgen, gstin, trade_name, legal_name, metadata, set(sorted_periods))
    _save_validated_workbook(wb, out_path, expect_sysgen_validation=include_sysgen_validation, names=(company_name(trade_name, legal_name),), periods=sorted_periods, folder=gstin_folder, base_dir=base_dir)
    source_kinds = set(source_parts)
    source_desc = "Mixed PDF/JSON" if source_kinds == {"pdf", "json"} else ("PDF-first" if "pdf" in source_kinds else "JSON fallback")
    report(f"3B Conso: Saved {out_path.name} | Source: {source_desc}")
    return (out_path, source_desc) if return_source else out_path
