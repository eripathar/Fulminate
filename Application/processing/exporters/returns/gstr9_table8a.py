"""Table 8A Conso in the GSTR-9 working paper, matched against the draft GSTR-9 PDF's Table 8A.

The step post-processes a generated (temporary) working paper: it adds the 8A Check, 8A Conso and
8A Amendments sheets, links Workings 8A to the consolidated totals and validates the saved result
before it replaces the input. One rule is used everywhere: a printed "-" in the PDF counts as nil and
a head matches when ROUND(calculated - PDF, 2) is zero.
"""
from __future__ import annotations

import os
import tempfile
from copy import copy
from dataclasses import dataclass
from datetime import datetime
from decimal import ROUND_HALF_UP, Decimal
from pathlib import Path

from openpyxl import load_workbook
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter

from Application.excel_metadata import save_export
from Application.processing.exporters.returns.gstr2b_amendments import add_amendments_sheet, project_amendments
# The 8A package must load before table8A_excel: that module and the package's service import each other.
from Application.processing.reco.annual_8a_2b.adapter import (
    ACTUAL_TAX_HEADS, AMENDMENT_FAMILIES, TAX_HEADS, UNVERIFIED_NOTE_SIGN, EightAParts,
)
from Application.processing.reco.annual_8a_2b.draft_8a import DraftTable8A, draft_source_note
from Application.processing.parsers.table8A_excel import (
    PORTAL_VALIDATION_ROWS,
    SHEET_NAME as CONSO_SHEET,
    append_8a_portal_validation,
    write_8a_conso,
)

FY = "2025-26"
CHECK_SHEET, AMENDMENTS_SHEET = "8A Check", "8A Amendments"
NINE = "GSTR 9"
_AMOUNT_FORMAT = "#,##0.00;[Red]-#,##0.00"
# GSTR 9 columns per head: system (PDF), workings, difference. 8A Check uses TAX_HEADS order in C:F.
_COLUMNS = {"CGST": ("D", "H", "L"), "SGST": ("E", "I", "M"), "IGST": ("F", "J", "N"), "Cess": ("G", "K", "O")}
_HEADER_LABELS = {"CGST": ("CGST",), "SGST": ("SGST", "SGST / UTGST"), "IGST": ("IGST",), "Cess": ("Cess",)}
_CHECK_COLUMN = {head: get_column_letter(3 + index) for index, head in enumerate(TAX_HEADS)}
_FIRST_ROW = 4  # check block: header, calculated, PDF, difference, result, source note, categories
_CALCULATED, _PDF, _DIFFERENCE, _RESULT, _NOTE = range(_FIRST_ROW + 1, _FIRST_ROW + 6)
_RCM_ROW = _FIRST_ROW + PORTAL_VALIDATION_ROWS
_PARTS_ROW = _FIRST_ROW + 17
_TEMPLATE = 1000  # sentinel template rows for the shared check writer's style hook
_CENT = Decimal("0.01")
SIGN_REVIEW_NOTE = "Review Actual ITC sign"


class Table8AWorkbookError(ValueError):
    """The working paper or the 8A step's result is not in the expected shape."""


class Table8AOverlapError(ValueError):
    """Selected parts repeat a workbook or a document."""


@dataclass(frozen=True)
class Table8AOutcome:
    parts: int
    status: str  # match | mismatch | provisional | pdf_incomplete | unavailable
    differences: dict[str, str]  # head -> calculated minus PDF, when compared
    draft_pdf_incomplete: bool = False

    def as_response(self) -> dict:
        response = {"parts": self.parts, "status": self.status, "match": self.status == "match",
                    "differences": self.differences}
        if self.status == "provisional" and self.draft_pdf_incomplete:
            response["draft_pdf_incomplete"] = True
        return response


def check_part_coherence(loaded: EightAParts) -> None:
    """Refuse identical workbooks and documents that appear in more than one part."""
    by_digest: dict[str, str] = {}
    for part in loaded.parts:
        if part.digest in by_digest:
            raise Table8AOverlapError(
                f"The selected Table 8A parts overlap: {by_digest[part.digest]} and {part.label} are the same workbook.")
        by_digest[part.digest] = part.label
    owners: dict[tuple, int] = {}
    for row in loaded.workbook.rows:
        key = (row.get("8A Source Sheet"), row.get("Supplier GSTIN"), str(row.get("Invoice number") or "").upper(),
               str(row.get("Invoice Date") or ""), str(row.get("Note Type") or "").upper())
        part = int(row.get("8A Source Part") or 1)
        first = owners.setdefault(key, part)
        if first != part:
            labels = [item.label for item in loaded.parts]
            raise Table8AOverlapError(
                f"The selected Table 8A parts overlap: document {key[2]} ({key[0]}) appears in "
                f"{labels[first - 1]} and {labels[part - 1]}.")


def locate_8a_row(ws) -> tuple[int, int]:
    """Row of 8A and of 8D in the generated GSTR 9 sheet; fail closed when the layout differs."""
    table = next((row for row in range(1, ws.max_row + 1)
                  if str(ws.cell(row, 2).value).strip() == "8"
                  and str(ws.cell(row, 3).value or "").startswith("Other ITC-related information")), None)
    if table is None:
        raise Table8AWorkbookError("The working paper has no Table 8 section.")
    header, row = table + 1, table + 2
    if ws.cell(row, 2).value != "A" or not str(ws.cell(row, 3).value or "").startswith("ITC as per GSTR-2B"):
        raise Table8AWorkbookError("The working paper's Table 8A row was not found.")
    for head, columns in _COLUMNS.items():
        if any(ws[f"{column}{header}"].value not in _HEADER_LABELS[head] for column in columns):
            raise Table8AWorkbookError("The working paper's Table 8 columns are not in the expected order.")
        system, working, difference = columns
        if ws[f"{difference}{row}"].value != (
                f'=IF(AND(ISNUMBER({system}{row}),ISNUMBER({working}{row})),{working}{row}-{system}{row},"")'):
            raise Table8AWorkbookError("The working paper's Table 8A difference formula is not as expected.")
    eight_d = next((r for r in range(row + 1, row + 6) if ws.cell(r, 2).value == "D"), None)
    if eight_d is None or ws[f"H{eight_d}"].value != _eight_d_formula("H", row, eight_d):
        raise Table8AWorkbookError("The working paper's Table 8D row is not as expected.")
    return row, eight_d


def add_table8a(path: Path, loaded: EightAParts, *, draft_label: str, draft_created: datetime | None,
                annotations: dict[int, dict] | None = None) -> Table8AOutcome:
    """Add the 8A sheets to the working paper at ``path``; replace it only after validation passes.

    ``annotations`` (Match Status, Matched To, Audit Note by 8A row) come from the annual 8A vs 2B reco, so
    8A Conso is the same sheet that reco writes and 8A Check is built on it."""
    path = Path(path)
    book = load_workbook(path, rich_text=True)
    try:
        nine = book[NINE]
        row, eight_d = locate_8a_row(nine)
        base_sheets = list(book.sheetnames)
        position = book.sheetnames.index("GSTR 9C") + 1
        sign_rows = [index for index, record in enumerate(loaded.workbook.rows) if record.get(UNVERIFIED_NOTE_SIGN)]
        if sign_rows:
            annotations = dict(annotations or {})
            for index in sign_rows:
                annotations[index] = {**annotations.get(index, {}), "Audit Note": SIGN_REVIEW_NOTE}
        conso = write_8a_conso(book, loaded.workbook.rows, annotations=annotations, position=position, amount_format=_AMOUNT_FORMAT)
        projection = project_amendments(loaded.workbook.rows, amendment_mode="final",
                                        original_types=AMENDMENT_FAMILIES, consolidate_items=False)
        amendments = _add_amendments(book, projection.amendment_rows)
        check = book.create_sheet(CHECK_SHEET, index=position)
        totals = _total_formulas(conso)
        _write_check(check, conso, loaded, totals, row, draft_label, draft_created)
        if sign_rows:
            _write_sign_review(check, conso, totals, first_row=_PARTS_ROW + len(loaded.parts) + 2)
            note = nine[f"P{row}"]
            note.value = "Provisional 8A and 8D workings. See 8A Check."
            note._style = copy(nine[f"P{eight_d}"]._style)
            book.active = check
        _write_rcm(check, loaded.workbook.rows, projection.superseded_by)
        if totals:
            _link_workings(nine, row, eight_d)
        outcome = _outcome(nine, row, loaded, available=bool(totals), sign_review=bool(sign_rows))
        expected = [*base_sheets[:position], CHECK_SHEET, CONSO_SHEET, *([AMENDMENTS_SHEET] if amendments else []),
                    *base_sheets[position:]]
        with tempfile.NamedTemporaryFile(dir=path.parent, suffix=".xlsx", delete=False) as stream:
            staged = Path(stream.name)
        try:
            save_export(book, staged, "annual", previous=path)
            validate_table8a_result(staged, row, eight_d, loaded, expected, linked=bool(totals))
            os.replace(staged, path)
        finally:
            staged.unlink(missing_ok=True)
        return outcome
    finally:
        book.close()


def validate_table8a_result(path: Path, row: int, eight_d: int, loaded: EightAParts, sheets: list[str], *, linked: bool) -> None:
    """Re-read the saved workbook and confirm the final layout and every 8A link."""
    book = load_workbook(path)
    try:
        def require(condition: bool, what: str) -> None:
            if not condition:
                raise Table8AWorkbookError(f"The Table 8A step produced an unexpected workbook: {what}.")
        require(book.sheetnames == sheets, "sheet order")
        nine, check, conso = book[NINE], book[CHECK_SHEET], book[CONSO_SHEET]
        require(nine.cell(row, 2).value == "A", "Table 8A row moved")
        for head, (system, working, difference) in _COLUMNS.items():
            require(nine[f"{working}{eight_d}"].value == _eight_d_formula(working, row, eight_d), "Table 8D formula")
            if linked:
                require(nine[f"{working}{row}"].value == f"='{CHECK_SHEET}'!{_CHECK_COLUMN[head]}{_CALCULATED}", "Workings 8A link")
                require(nine[f"{difference}{row}"].value == _difference_formula(system, working, row), "8A difference formula")
                require(check[f"{_CHECK_COLUMN[head]}{_PDF}"].value == _pdf_formula(system, row), "8A Check PDF link")
        require(conso.max_row - 3 == len(loaded.workbook.rows), "8A Conso row count")
        data_sheets = [conso] + ([book[AMENDMENTS_SHEET]] if AMENDMENTS_SHEET in book.sheetnames else [])
        for sheet, first in zip(data_sheets, (4, 2)):
            require(all(cell.data_type != "f" for line in sheet.iter_rows(min_row=first) for cell in line),
                    f"formula text in {sheet.title}")
    finally:
        book.close()


def _eight_d_formula(column: str, row: int, eight_d: int) -> str:
    return f'=IF(COUNT({column}{row}:{column}{eight_d - 1})=0,"",{column}{row}-SUM({column}{row + 1}:{column}{eight_d - 1}))'


def _pdf_formula(system: str, row: int) -> str:
    cell = f"'{NINE}'!{system}{row}"
    return f'=IF({cell}="-",0,IF(ISNUMBER({cell}),{cell},""))'


def _difference_formula(system: str, working: str, row: int) -> str:
    pdf = f"{system}{row}"
    return (f'=IF(AND(ISNUMBER({working}{row}),OR(ISNUMBER({pdf}),{pdf}="-")),'
            f'ROUND({working}{row}-IF({pdf}="-",0,{pdf}),2),"")')


def _add_amendments(book, amendment_rows: list[dict]) -> bool:
    add_amendments_sheet(book, amendment_rows, as_table=False, amount_format=_AMOUNT_FORMAT)
    if "Amendments" not in book.sheetnames:
        return False
    sheet = book["Amendments"]
    sheet.title = AMENDMENTS_SHEET
    book.move_sheet(sheet, book.sheetnames.index(CONSO_SHEET) + 1 - book.sheetnames.index(AMENDMENTS_SHEET))
    return True


def _total_formulas(conso) -> list[str]:
    """Full (unfiltered) SUM cells of the Actual 8A columns, in TAX_HEADS order; empty for legacy files."""
    columns = {cell.value: cell.column for cell in conso[3]}
    if any(head not in columns or conso.cell(1, columns[head]).data_type != "f" for head in ACTUAL_TAX_HEADS):
        return []
    return [f"'{CONSO_SHEET}'!${get_column_letter(columns[head])}$1" for head in ACTUAL_TAX_HEADS]


def _style(sheet, first: int, last: int, *, template: int, amount_format: str, amount_columns=range(3, 8)) -> None:
    """Style hook for the shared check writer: 0 header, 1 result, 2 body, 3 PDF row."""
    kind = template - _TEMPLATE
    for line in sheet.iter_rows(min_row=first, max_row=last, min_col=1, max_col=7):
        for cell in line:
            if kind == 0:
                cell.font = Font(bold=True, color="FFFFFF")
                cell.fill = PatternFill("solid", fgColor="1F4E78")
                cell.alignment = Alignment(horizontal="center" if cell.column > 1 else "left", vertical="center", wrap_text=True)
            else:
                cell.font = Font(bold=kind == 1)
                if kind == 3:
                    cell.fill = PatternFill("solid", fgColor="EDF4FF")
            if cell.column in amount_columns:
                cell.number_format = amount_format
                cell.alignment = Alignment(horizontal="right", vertical="center")


def _write_check(check, conso, loaded: EightAParts, totals: list[str], row: int, draft_label: str, draft_created) -> None:
    check["A1"] = "Table 8A: consolidated portal Excel vs draft GSTR-9 PDF"
    check["A1"].font = Font(bold=True, size=12)
    # check["A2"] = ("A '-' printed in the PDF counts as nil. Missing parts cannot be detected from the files; "
    #                "a MATCH with the draft PDF is the completeness check.")
    # check["A2"].alignment = Alignment(wrap_text=True, vertical="top")
    # check.merge_cells("A2:G2")
    # check.row_dimensions[2].height = 30
    check.sheet_view.showGridLines = False
    append_8a_portal_validation(check, conso, loaded.workbook.rows, totals, _AMOUNT_FORMAT, comparison_row=_TEMPLATE,
                                first_row=_FIRST_ROW, title="Table 8A check", style_rows=_style)
    if totals:
        check.cell(_PDF, 1, "Draft GSTR-9 PDF Table 8A")
        check.cell(_DIFFERENCE, 1, "Difference (calculated minus PDF)")
        check.cell(_RESULT, 1, "Match with draft PDF")
        for head in TAX_HEADS:
            cell = check[f"{_CHECK_COLUMN[head]}{_PDF}"]
            cell.value = _pdf_formula(_COLUMNS[head][0], row)
            cell.font = Font()
        check.cell(_RESULT, 2, f'=IF(COUNT(C{_PDF}:F{_PDF})<>4,"PDF TABLE 8A INCOMPLETE",'
                                f'IF(COUNTIF(C{_DIFFERENCE}:F{_DIFFERENCE},0)=4,"MATCH","MISMATCH"))')
        check.cell(_NOTE, 1, draft_source_note(DraftTable8A(draft_label, (), draft_created), loaded.workbook.generated))
        check.merge_cells(start_row=_NOTE, start_column=1, end_row=_NOTE, end_column=7)
    for column, label in enumerate(("Table 8A parts", "Generated", "Records"), 1):
        check.cell(_PARTS_ROW, column, label)
    _style(check, _PARTS_ROW, _PARTS_ROW, template=_TEMPLATE, amount_format=_AMOUNT_FORMAT, amount_columns=())
    for index, part in enumerate(loaded.parts, _PARTS_ROW + 1):
        check.cell(index, 1, part.label).data_type = "s"
        check.cell(index, 2, f"{part.generated:%d-%m-%Y %H:%M}" if part.generated else "Not stated")
        check.cell(index, 3, part.rows)
    for column, width in zip("ABCDEFG", (44, 14, 16, 16, 16, 16, 16)):
        check.column_dimensions[column].width = width


def _write_rcm(check, rows: list[dict], superseded_by: dict[int, int]) -> None:
    rcm_rows = [
        row for index, row in enumerate(rows)
        if index not in superseded_by and str(row.get("8A RCM", "")).strip().upper() in {"Y", "YES"}
    ]
    amounts = [
        sum((Decimal(str(row.get(head) or 0)) for row in rcm_rows), Decimal(0)).quantize(_CENT, ROUND_HALF_UP)
        for head in TAX_HEADS
    ]
    values = ("RCM as per 8A (full tax)", len(rcm_rows), *amounts, sum(amounts))
    for column, value in enumerate(values, 1):
        check.cell(_RCM_ROW, column, value)
    _style(check, _RCM_ROW, _RCM_ROW, template=_TEMPLATE + 1, amount_format=_AMOUNT_FORMAT)


def _write_sign_review(check, conso, totals: list[str], *, first_row: int) -> None:
    check.merge_cells("A2:G2")
    check["A2"] = ("Provisional. The workings use the exported signs. "
                   "The reversal flips every tax head on every flagged row. See Audit Note in 8A Conso.")
    check["A2"].alignment = Alignment(wrap_text=True, vertical="center")
    check.row_dimensions[2].height = 28
    reversed_difference = first_row + 4
    exported_ties = f"COUNTIF(C{_DIFFERENCE}:F{_DIFFERENCE},0)=4"
    reversed_ties = f"COUNTIF(C{reversed_difference}:F{reversed_difference},0)=4"
    check.cell(_RESULT, 2, '="PROVISIONAL - "&'
               f'IF(COUNT(C{_PDF}:F{_PDF})<>4,"PDF TABLE 8A INCOMPLETE",'
               f'IF({exported_ties},IF({reversed_ties},"BOTH SCENARIOS TIE","EXPORTED SIGNS TIE"),'
               f'IF({reversed_ties},"ALL REVERSED SIGNS TIE","NEITHER SCENARIO TIES")))')
    for column, label in enumerate(("Actual ITC sign comparison", "", *TAX_HEADS), 1):
        check.cell(first_row, column, label)
    for offset, label in enumerate(("8A with signs as exported", "As exported less draft PDF",
                                    "8A with all flagged signs reversed", "Reversed signs less draft PDF"), 1):
        check.cell(first_row + offset, 1, label)
    headers = {cell.value: cell.column_letter for cell in conso[3]}
    audit_column = headers["Audit Note"]
    sheet_ref = f"'{CONSO_SHEET}'!"
    audit_range = f"{sheet_ref}${audit_column}$4:${audit_column}${conso.max_row}"
    for column, (head, total) in enumerate(zip(ACTUAL_TAX_HEADS, totals), 3):
        letter = get_column_letter(column)
        amount_column = headers[head]
        amount_range = f"{sheet_ref}${amount_column}$4:${amount_column}${conso.max_row}"
        check.cell(first_row + 1, column, f"={letter}{_CALCULATED}")
        check.cell(first_row + 2, column, f'=IF(COUNT({letter}{_DIFFERENCE}),{letter}{_DIFFERENCE},"")')
        check.cell(first_row + 3, column, f'=ROUND({total}-2*SUMIF({audit_range},"{SIGN_REVIEW_NOTE}",{amount_range}),2)')
        reversed_total = f"{letter}{first_row + 3}"
        check.cell(first_row + 4, column, f'=IF(COUNT({letter}{_PDF}),ROUND({reversed_total}-{letter}{_PDF},2),"")')
    _style(check, first_row, first_row, template=_TEMPLATE, amount_format=_AMOUNT_FORMAT, amount_columns=())
    _style(check, first_row + 1, first_row + 4, template=_TEMPLATE + 2, amount_format=_AMOUNT_FORMAT)


def _link_workings(nine, row: int, eight_d: int) -> None:
    style = copy(nine[f"H{eight_d}"]._style)
    for head, (system, working, difference) in _COLUMNS.items():
        cell = nine[f"{working}{row}"]
        cell.value = f"='{CHECK_SHEET}'!{_CHECK_COLUMN[head]}{_CALCULATED}"
        cell._style = copy(style)
        nine[f"{difference}{row}"].value = _difference_formula(system, working, row)


def _outcome(nine, row: int, loaded: EightAParts, *, available: bool, sign_review: bool) -> Table8AOutcome:
    """Python result under the same rule as the formulas, from the same PDF cells and rows."""
    if not available:
        return Table8AOutcome(len(loaded.parts), "unavailable", {})
    differences = {}
    for head, actual in zip(TAX_HEADS, ACTUAL_TAX_HEADS):
        printed = nine[f"{_COLUMNS[head][0]}{row}"].value
        if printed == "-":
            pdf = Decimal(0)
        elif isinstance(printed, (int, float)):
            pdf = Decimal(str(printed))
        else:
            return Table8AOutcome(len(loaded.parts), "provisional" if sign_review else "pdf_incomplete", {},
                                  draft_pdf_incomplete=True)
        calculated = sum((Decimal(str(item.get(actual) or 0)) for item in loaded.workbook.rows), Decimal(0))
        difference = (calculated.quantize(_CENT, ROUND_HALF_UP) - pdf).quantize(_CENT, ROUND_HALF_UP)
        differences[head] = str(difference)
    status = "provisional" if sign_review else ("match" if all(Decimal(value) == 0 for value in differences.values()) else "mismatch")
    return Table8AOutcome(len(loaded.parts), status, differences)
