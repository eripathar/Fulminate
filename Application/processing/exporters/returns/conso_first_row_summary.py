"""First-row subtotal treatment shared by Conso data sheets."""

from __future__ import annotations

from collections.abc import Iterable

from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter


def add_first_row_subtotal(sheet, *, amount_headers: Iterable[str], label: str = "Subtotal") -> None:
    """Insert a fixed total row above a normal row-one header table."""
    headers = {str(cell.value or "").strip(): cell.column for cell in sheet[1]}
    amount_columns = [headers[name] for name in amount_headers if name in headers]
    document_count = max(0, sheet.max_row - 1)

    totals = {
        column: sum(_number(sheet.cell(row, column).value) for row in range(2, sheet.max_row + 1))
        for column in amount_columns
    }
    sheet.insert_rows(1)
    sheet.cell(1, 1, label)
    if sheet.max_column >= 2:
        sheet.cell(1, 2, f"No. of documents: {document_count}")
    for column, total in totals.items():
        cell = sheet.cell(1, column)
        cell.value = total
        cell.number_format = "#,##0.00"
    for cell in sheet[1]:
        cell.font = Font(bold=True, color="FFFFFF")
        cell.fill = PatternFill("solid", fgColor="385723")
        cell.alignment = Alignment(horizontal="center", vertical="center")


def _number(value: object) -> float:
    try:
        return float(value or 0)
    except (TypeError, ValueError):
        return 0.0


def add_sum_and_subtotal(
    sheet, *, amount_headers: Iterable[str], label_column: int = 1,
    labels: tuple[str, str] = ("SUM", "SUBTOTAL"), amount_format: str = "#,##0.00",
) -> None:
    """Insert a full sum and a filter-aware subtotal above the headers."""
    headers = {cell.value: cell.column for cell in sheet[1]}
    sheet.insert_rows(1, 2)
    sheet.cell(1, label_column, labels[0])
    sheet.cell(2, label_column, labels[1])
    for name in amount_headers:
        column = headers[name]
        letter = get_column_letter(column)
        source = f"{letter}4:{letter}{max(4, sheet.max_row)}"
        sheet.cell(1, column, f"=SUM({source})").number_format = amount_format
        sheet.cell(2, column, f"=SUBTOTAL(109,{source})").number_format = amount_format
    for row in (1, 2):
        for cell in sheet[row]:
            cell.font = Font(bold=True)
            cell.alignment = Alignment(horizontal="center", vertical="center")
    calculation = sheet.parent.calculation
    calculation.fullCalcOnLoad = True
    calculation.forceFullCalc = True
    calculation.calcMode = "auto"
