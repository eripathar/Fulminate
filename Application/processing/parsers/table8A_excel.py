"""Consolidate the statement rows from the GST portal Table 8A workbook."""

from __future__ import annotations

import argparse
import sys
from copy import copy
from datetime import date
from pathlib import Path
from typing import Iterable

from openpyxl import Workbook
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.formatting.rule import CellIsRule
from openpyxl.utils import get_column_letter
from openpyxl.worksheet.table import Table, TableStyleInfo

if __package__ in {None, ""}:
    PROJECT_ROOT = Path(__file__).resolve().parents[3]
    if str(PROJECT_ROOT) not in sys.path:
        sys.path.insert(0, str(PROJECT_ROOT))

from Application.excel_metadata import save_export
from Application.processing.exporters.returns.conso_first_row_summary import add_sum_and_subtotal
from Application.processing.exporters.returns.gstr2b_amendments import add_amendments_sheet, project_amendments
from Application.processing.reco.annual_8a_2b.adapter import (
    ACTUAL_TAX_HEADS,
    AMENDMENT_FAMILIES,
    TAX_HEADS,
    _note_kind,
    load_8a_workbook,
)

SHEET_NAME = "8A Conso"
SOURCE_COLUMNS = {
    "Supplier GSTIN": "Supplier GSTIN",
    "Supplier name": "Trade/Legal Name",
    "Invoice number": "Document Number",
    "Note Type": "Note Type",
    "Supply Type": "Supply Type",
    "Invoice Date": "Document Date",
    "Invoice Value": "Full Document Value",
    "Place of Supply": "Place of Supply",
    "8A RCM": "RCM",
    "Rate": "Rate",
    "Taxable value": "Full Taxable Value",
    **{head: f"Full {head}" for head in TAX_HEADS},
    "8A Filing Period": "Supplier Filing Period",
    "8A Filing Date": "Supplier Filing Date",
    "8A 2B Period": "2B Period",
    "8A ITC Availability": "ITC Availability",
    **{head: head for head in ACTUAL_TAX_HEADS},
    "8A Reason": "Portal Reason",
    "Original document number": "Original Document Number",
    "Original document date": "Original Document Date",
    "Original Note Type": "Original Note Type",
    "Whether ITC to be reduced (IMS)": "Whether ITC to be reduced (IMS)",
    **{f"IMS {head}": f"IMS {head}" for head in TAX_HEADS},
    "8A Source Part": "Source Part",
    "8A Source Sheet": "Source Sheet",
    "8A Source Row": "Source Row",
}
AMOUNT_HEADERS = ("Full Document Value", "Full Taxable Value", *(f"Full {head}" for head in TAX_HEADS), *ACTUAL_TAX_HEADS)
_MATCH_HEADERS = ("Match Status", "Matched To", "Audit Note")
_DEFAULT_AMOUNT_FORMAT = "#,##0.00;[Red]-#,##0.00"


class Table8AParseError(ValueError):
    """The selected file could not be read as Table 8A."""


def parse_table8a_excel(input_path: str | Path) -> list[dict[str, object]]:
    """Read the portal rows using the same parser as annual reconciliation."""
    source = Path(input_path).expanduser().resolve(strict=True)
    try:
        return load_8a_workbook(source, require_metadata=False).rows
    except ValueError as error:
        raise Table8AParseError(str(error)) from error


def write_8a_conso(book, rows, *, annotations=None, position=None, amount_format=_DEFAULT_AMOUNT_FORMAT):
    sheet = book.create_sheet(SHEET_NAME, index=position)
    audit_headers = _MATCH_HEADERS if annotations is not None else ()
    headers = (*audit_headers, "Document Category", *SOURCE_COLUMNS.values())
    sheet.append(headers)
    annotations_by_row = annotations or {}
    money_fields = {*AMOUNT_HEADERS, "Rate", *(f"IMS {head}" for head in TAX_HEADS)}
    for index, row in enumerate(rows):
        detail = annotations_by_row.get(index, {})
        values = [
            *(detail.get(name) for name in audit_headers),
            row.get("source"),
            *(row.get(key, 1 if key == "8A Source Part" else None) for key in SOURCE_COLUMNS),
        ]
        sheet.append([None if isinstance(value, str) and not value.strip() else value for value in values])
        # By row number: sheet[sheet.max_row] rescans every cell for each row (quadratic on large 8A files).
        for cell in (sheet.cell(index + 2, column) for column in range(1, len(headers) + 1)):
            if cell.data_type == "f":
                cell.data_type = "s"
            elif isinstance(cell.value, date):
                cell.number_format = "DD-MM-YYYY"
            elif headers[cell.column - 1] in money_fields:
                cell.number_format = amount_format

    has_actual_itc = not rows or any(any(row.get(head) is not None for head in ACTUAL_TAX_HEADS) for row in rows)
    amount_headers = AMOUNT_HEADERS if has_actual_itc else AMOUNT_HEADERS[:-len(ACTUAL_TAX_HEADS)]
    add_sum_and_subtotal(sheet, amount_headers=amount_headers, amount_format=amount_format)
    for cell in sheet[3]:
        cell.font = Font(color="FFFFFF", bold=True)
        cell.fill = PatternFill("solid", fgColor="1F4E78")
        cell.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
        width = 35 if cell.value in {"Trade/Legal Name", "Portal Reason", "Audit Note", "Matched To"} else 20
        sheet.column_dimensions[cell.column_letter].width = width
    sheet.row_dimensions[3].height = 34
    sheet.freeze_panes = "D4"
    sheet.sheet_view.showGridLines = False
    if rows:
        table = Table(displayName="Table8AConsolidated", ref=f"A3:{get_column_letter(sheet.max_column)}{sheet.max_row}")
        table.tableStyleInfo = TableStyleInfo(name="TableStyleMedium2", showRowStripes=True)
        sheet.add_table(table)
    return sheet


_CATEGORY_LINES = 8  # B2B, B2BA, CDNR debit/credit, CDNRA debit/credit, ECO, ECOA
PORTAL_VALIDATION_ROWS = 5 + 1 + 1 + _CATEGORY_LINES  # check rows, blank row, category header, categories


def append_8a_portal_validation(summary, conso, rows, actual_totals: list[str], amount_format: str, *, comparison_row: int,
                                first_row: int = 3, input_template: int | None = None,
                                title: str = "Table 8A portal check", style_rows=None) -> None:
    """Place the portal check at ``first_row`` with its category detail directly below it.

    ``style_rows`` replaces the copy-from-template styling for sheets that have no comparison
    template rows; it receives the same arguments as :func:`style_8a_summary_rows`.
    """
    style = style_rows or style_8a_summary_rows
    input_template = input_template or comparison_row + 3
    for column, label in enumerate((title, "Records", *TAX_HEADS, "Total"), 1):
        summary.cell(first_row, column, label)
    style(summary, first_row, first_row, template=comparison_row, amount_format=amount_format, amount_columns=())
    summary.column_dimensions["A"].width = 44
    summary.column_dimensions["G"].width = 16
    if not actual_totals:
        summary.cell(first_row + 1, 1, "Actual Table 8A unavailable in source")
        style(summary, first_row + 1, first_row + 1, template=comparison_row + 2, amount_format=amount_format)
        return

    headers = {cell.value: cell.column_letter for cell in conso[3]}
    source = {name: f"'{SHEET_NAME}'!${col}$4:${col}${max(4, conso.max_row)}" for name, col in headers.items()}
    header_row = first_row + 6
    for column, label in enumerate(("Actual Table 8A by document category", "Records", *TAX_HEADS, "Total"), 1):
        summary.cell(header_row, column, label)
    first = index = header_row + 1
    for category in ("B2B", "B2BA", "CDNR", "CDNRA", "ECO", "ECOA"):
        kinds = ("debit", "credit") if category in {"CDNR", "CDNRA"} else ("",)
        for kind in kinds:
            base = f'{source["Document Category"]},"{category}"'
            if kind:
                codes = sorted({
                    str(row["Note Type"]).upper() for row in rows
                    if row.get("source") == category and _note_kind(row.get("Note Type")) == kind
                }) or ["DN" if kind == "debit" else "CN"]
                criteria = [f'{base},{source["Note Type"]},"{code}"' for code in codes]
            else:
                criteria = [base]
            label = f"{category} – {kind.title()} note" if kind else category
            count = "=" + "+".join(f"COUNTIFS({terms})" for terms in criteria)
            tax = [
                "=" + "+".join(f"SUMIFS({source[head]},{terms})" for terms in criteria)
                for head in ACTUAL_TAX_HEADS
            ]
            for column, value in enumerate((label, count, *tax, f"=SUM(C{index}:F{index})"), 1):
                summary.cell(index, column, value)
            index += 1

    last = index - 1
    style(summary, header_row, header_row, template=comparison_row, amount_format=amount_format, amount_columns=())
    style(summary, first, last, template=comparison_row + 2, amount_format=amount_format)

    total_row, entered_row, difference_row, validation_row = range(first_row + 1, first_row + 5)
    for row_index, label in enumerate(("Calculated Table 8A", "Portal Table 8A (enter totals)",
                                       "Difference (calculated minus portal)", "Portal validation"), total_row):
        summary.cell(row_index, 1, label)
    summary.cell(total_row, 2, f"=SUM(B{first}:B{last})")
    summary.cell(total_row, 7, f"=SUM(C{total_row}:F{total_row})")
    for column, formula in enumerate(actual_totals, 3):
        summary.cell(total_row, column, f"=ROUND({formula},2)")
        letter = get_column_letter(column)
        summary.cell(difference_row, column,
                     f'=IF(ISNUMBER({letter}{entered_row}),ROUND({letter}{total_row}-{letter}{entered_row},2),"")')
    summary.cell(entered_row, 7, f'=IF(COUNT(C{entered_row}:F{entered_row})=4,SUM(C{entered_row}:F{entered_row}),"")')
    summary.cell(difference_row, 7, f'=IF(COUNT(C{difference_row}:F{difference_row})=4,SUM(C{difference_row}:F{difference_row}),"")')
    summary.cell(validation_row, 2,
                 f'=IF(COUNT(C{entered_row}:F{entered_row})<>4,"ENTER ALL PORTAL TOTALS",'
                 f'IF(COUNTIF(C{difference_row}:F{difference_row},0)=4,"MATCH","MISMATCH"))')
    for row_index, template in (
        (total_row, comparison_row + 2), (entered_row, input_template),
        (difference_row, comparison_row + 2), (validation_row, comparison_row + 1),
    ):
        style(summary, row_index, row_index, template=template, amount_format=amount_format)
    for cell in summary[entered_row][2:6]:
        cell.font = Font(bold=True, color="0000FF", size=10)
    summary.merge_cells(start_row=validation_row, start_column=2, end_row=validation_row, end_column=7)
    summary.cell(validation_row, 2).font = copy(summary.cell(validation_row, 1).font)
    summary.conditional_formatting.add(f"C{difference_row}:F{difference_row}", CellIsRule(
        operator="notEqual", formula=["0"], fill=PatternFill("solid", fgColor="FFC7CE"),
    ))


def style_8a_summary_rows(summary, first: int, last: int, *, template: int, amount_format: str, amount_columns=range(3, 8)) -> None:
    """Reuse the comparison's fills, borders and font for the annual controls."""
    for row in summary.iter_rows(min_row=first, max_row=last, min_col=1, max_col=7):
        for cell in row:
            cell._style = copy(summary.cell(template, cell.column)._style)
            if cell.column in amount_columns:
                cell.number_format = amount_format
                cell.alignment = Alignment(horizontal="right", vertical=cell.alignment.vertical,
                                           wrap_text=cell.alignment.wrap_text)
        summary.row_dimensions[row[0].row].height = summary.row_dimensions[template].height



def _next_output_path(input_path: Path) -> Path:
    candidate = input_path.with_name("Table8A_Conso.xlsx")
    index = 2
    while candidate.exists():
        candidate = input_path.with_name(f"Table8A_Conso_{index}.xlsx")
        index += 1
    return candidate


def create_table8a_conso(input_path: str | Path, output_path: str | Path | None = None) -> Path:
    """Write every original portal row and the existing amendment audit."""
    source = Path(input_path).expanduser().resolve()
    destination = Path(output_path).expanduser().resolve() if output_path else _next_output_path(source)
    if source == destination:
        raise ValueError("Output path must be different from the source workbook")
    rows = parse_table8a_excel(source)
    destination.parent.mkdir(parents=True, exist_ok=True)

    projection = project_amendments(rows, amendment_mode="final", original_types=AMENDMENT_FAMILIES, consolidate_items=False)
    book = Workbook()
    default_sheet = book.active
    write_8a_conso(book, rows)
    book.remove(default_sheet)
    add_amendments_sheet(book, projection.amendment_rows, as_table=False)
    save_export(book, destination, 'conso', periods=(row.get('Period') for row in rows))
    book.close()
    return destination


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Convert a GST portal Table 8A workbook into one Conso sheet")
    parser.add_argument("input", type=Path, help="Path to the source Table 8A .xlsx workbook")
    parser.add_argument("-o", "--output", type=Path, help="Optional output .xlsx path")
    return parser


def main(argv: Iterable[str] | None = None) -> int:
    args = _build_parser().parse_args(list(argv) if argv is not None else None)
    output = create_table8a_conso(args.input, args.output)
    print(output)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
