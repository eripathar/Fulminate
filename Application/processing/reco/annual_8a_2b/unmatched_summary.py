"""Summary section 4: why documents are unmatched, tied out to the matching totals in section 3."""
from __future__ import annotations

from openpyxl.styles import Alignment
from openpyxl.utils import get_column_letter

from Application.processing.parsers.table8A_excel import style_8a_summary_rows

from .adapter import TAX_HEADS
from .itc_comparison import (
    BEYOND_WINDOW, IMPORTS, INCLUDED, INCLUDED_VERIFY_AMENDMENT, ITC_NOT_AVAILABLE, NEXT_FY, NEXT_FY_8C,
    PREV_FY, PREV_FY_REVIEW, RCM, sheet_ranges,
)

UNMATCHED_TITLE = "4. Unmatched explained"
EIGHT_A_ONLY_NOTES = ("2B period missing", "Outside selected 2B periods", "Amendment – Untraced", "Not in 2B – Review")
_TWO_B_ONLY_NOTES = (PREV_FY, PREV_FY_REVIEW, IMPORTS, NEXT_FY, BEYOND_WINDOW, RCM, ITC_NOT_AVAILABLE,
                     INCLUDED_VERIFY_AMENDMENT, INCLUDED)
_NOTE_COLUMN = 8  # beside the Total column; the row's own columns hold formulas
_LINE_NOTES = {
    PREV_FY: ("Last year's invoices in this year's April–October GSTR-2B with RCM = N and ITC = Y. "
              "Confirm against filed GSTR-3B. Not included: invoices in last year's GSTR-2B that you claimed "
              "this year – add those from your records."),
    RCM: ("Last year's reverse charge paid this year: report the tax and the credit in this year's GSTR-9 "
          "(Tables 4G and 6C/6D), not in 6A1. Use 6A1 only when the tax was paid last year and the credit "
          "claimed this year. Reverse charge on unregistered purchases and imported services is not in GSTR-2B."),
}
# header, 8A group (label + notes + subtotal + check), 2B group (label + lines + subtotal + check), memo (label + 8C)
UNMATCHED_ROWS = 1 + (len(EIGHT_A_ONLY_NOTES) + 3) + (len(_TWO_B_ONLY_NOTES) + 3) + 2


def write_unmatched_explained(summary, full_reco, first_row: int, *, eight_a_only_row: int, two_b_only_row: int,
                              comparison_row: int, amount_format: str) -> None:
    """Explain the section 3 'in 8A, not in 2B' and 'in 2B, not in 8A' rows by Audit Note, with tie-out checks."""
    source = sheet_ranges(full_reco, 1)
    status, note = source["Match Status"], source["Audit Note"]
    row = first_row
    for column, label in enumerate((UNMATCHED_TITLE, "Count", *TAX_HEADS, "Total"), 1):
        summary.cell(row, column, label)
    style_8a_summary_rows(summary, row, row, template=comparison_row, amount_format=amount_format, amount_columns=())

    def line(label: str, side: str, criteria: str) -> None:
        nonlocal row
        row += 1
        summary.cell(row, 1, label)
        summary.cell(row, 2, f"=COUNTIFS({criteria})")
        for column, head in enumerate(TAX_HEADS, 3):
            summary.cell(row, column, f"=SUMIFS({source[f'{side} {head}']},{criteria})")
        summary.cell(row, 7, f"=SUM(C{row}:F{row})")
        style_8a_summary_rows(summary, row, row, template=comparison_row + 2, amount_format=amount_format)

    def group(label: str) -> int:
        nonlocal row
        row += 1
        summary.cell(row, 1, label)
        style_8a_summary_rows(summary, row, row, template=comparison_row + 1, amount_format=amount_format, amount_columns=())
        return row + 1

    def tie_out(first: int, section_row: int) -> None:
        nonlocal row
        last = row
        row += 1
        summary.cell(row, 1, "Subtotal")
        for column in range(2, 8):
            letter = get_column_letter(column)
            summary.cell(row, column, f"=SUM({letter}{first}:{letter}{last})")
        style_8a_summary_rows(summary, row, row, template=comparison_row + 2, amount_format=amount_format)
        row += 1
        summary.cell(row, 1, f"Check: agrees with section 3 row {section_row}")
        summary.cell(row, 2, f'=IF(AND(B{row - 1}=B{section_row},ROUND(G{row - 1}-F{section_row},2)=0),"OK","DIFF")')
        style_8a_summary_rows(summary, row, row, template=comparison_row + 1, amount_format=amount_format, amount_columns=())
        summary.merge_cells(start_row=row, start_column=2, end_row=row, end_column=7)

    eight_a_status = f"{status},$A${eight_a_only_row}"
    first = group(f"In 8A, not in 2B (section 3 row {eight_a_only_row})")
    for label in EIGHT_A_ONLY_NOTES:
        line(label, "8A", f'{eight_a_status},{note},"{label}"')
    tie_out(first, eight_a_only_row)

    two_b_status = f"{status},$A${two_b_only_row}"
    first = group(f"In 2B, not in 8A (section 3 row {two_b_only_row})")
    guide = summary.cell(row, 2, "Filter Audit Note in full_reco. Check Suggested 6A1 against filed GSTR-3B.")
    guide.alignment = Alignment(horizontal="left", vertical="center")
    summary.merge_cells(start_row=row, start_column=2, end_row=row, end_column=7)
    for audit_note in _TWO_B_ONLY_NOTES:
        label = f"{INCLUDED} – missing in 8A (Review)" if audit_note == INCLUDED else audit_note
        line(label, "2B", f'{two_b_status},{note},"{audit_note}"')
        if audit_note in _LINE_NOTES:
            summary.cell(row, _NOTE_COLUMN, _LINE_NOTES[audit_note]).alignment = Alignment(horizontal="left", vertical="center")
    tie_out(first, two_b_only_row)

    group("Memo: matched documents")
    line(f"{NEXT_FY_8C} – current FY ITC reported in next-FY 2B", "8A", f'{note},"{NEXT_FY_8C}"')
