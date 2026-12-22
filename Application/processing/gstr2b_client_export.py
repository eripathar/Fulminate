"""Client-facing GSTR-2B workbook variants."""

from __future__ import annotations
from Application.excel_metadata import save_export

from copy import copy
from pathlib import Path

from openpyxl import load_workbook
from openpyxl.utils import get_column_letter


HSN_HEADER = "HSN / SAC"
INVOICE_VALUE_HEADERS = {"invoice value", "invoice value(₹)", "invoice value (₹)"}


def create_gstr2b_hsn_copy(source_path: Path | str) -> Path:
    """Create a numbered workbook copy with an empty HSN column."""
    source = Path(source_path)
    if not source.is_file() or source.suffix.lower() != ".xlsx":
        raise ValueError("The GSTR 2B Conso workbook is not available.")

    workbook = load_workbook(source)
    worksheet = workbook.worksheets[0]
    invoice_column = _find_invoice_value_column(worksheet)
    target_column = invoice_column
    worksheet.insert_cols(target_column)

    source_style_column = target_column + 1
    _copy_column_style(worksheet, source_style_column, target_column)
    header = worksheet.cell(row=1, column=target_column, value=HSN_HEADER)
    header.alignment = copy(worksheet.cell(row=1, column=source_style_column).alignment)
    worksheet.column_dimensions[get_column_letter(target_column)].width = 14

    output_path = _next_copy_path(source)
    save_export(workbook, output_path, 'conso', previous=source_path)
    return output_path


def _find_invoice_value_column(worksheet) -> int:
    for column in range(1, worksheet.max_column + 1):
        value = str(worksheet.cell(row=1, column=column).value or "").strip().lower()
        if value in INVOICE_VALUE_HEADERS:
            return column
    raise ValueError("Invoice Value column was not found in the GSTR 2B Conso sheet.")


def _copy_column_style(worksheet, source_column: int, target_column: int) -> None:
    for row in range(1, worksheet.max_row + 1):
        source = worksheet.cell(row=row, column=source_column)
        target = worksheet.cell(row=row, column=target_column)
        if source.has_style:
            target._style = copy(source._style)
        target.number_format = copy(source.number_format)
        target.protection = copy(source.protection)


def _next_copy_path(source: Path) -> Path:
    base = source.with_name(f"{source.stem}_Refund_HSN{source.suffix}")
    if not base.exists():
        return base
    for sequence in range(1, 1000):
        candidate = source.with_name(f"{source.stem}_Refund_HSN_{sequence:03d}{source.suffix}")
        if not candidate.exists():
            return candidate
    raise RuntimeError("Could not allocate a numbered GSTR 2B HSN export filename.")
