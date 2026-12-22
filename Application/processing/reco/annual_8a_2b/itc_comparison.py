"""GSTR-9 Table 8A ITC versus GSTR-2B ITC on the portal's Table 8A filters.

Portal rules applied (Table 8A workbook "Notes" sheet):
- 2B documents dated within the financial year, from 2B periods April of the year to October of the next year.
- Only documents with ITC available; reverse-charge documents are outside Table 8A ITC.
- Imports of goods, including imports from SEZ, are outside Table 8A.
- Credit notes marked "ITC to be reduced = N" on the IMS dashboard reduce no ITC.

Every 2B row carries one Audit Note. Notes starting with ``Incl. in 8A`` are inside the filters, so the
Summary totals are plain SUMIFS on that column and the completion dialog applies the same rule in Python.
"""
from __future__ import annotations

from datetime import date
from typing import Iterable, Mapping

import pandas as pd
from openpyxl.utils import get_column_letter

from Application.processing.parsers.table8A_excel import style_8a_summary_rows

from .adapter import ACTUAL_TAX_HEADS, TAX_HEADS, _date, fy_periods_with_8a_window

INCLUDED = "Incl. in 8A"
IMPORTS = "Imports – Outside 8A"
INCLUDED_VERIFY_AMENDMENT = f"{INCLUDED} – Verify amendment"
PREV_FY = "Suggested 6A1"
PREV_FY_REVIEW = "Earlier invoice – review"
NEXT_FY = "Next FY"
BEYOND_WINDOW = "Beyond Oct 2B"
RCM = "RCM"
ITC_NOT_AVAILABLE = "ITC not available"
NEXT_FY_8C = "Next-FY 2B (Sugg. 8C)"
TWO_B_NOTES = (IMPORTS, PREV_FY, PREV_FY_REVIEW, NEXT_FY, BEYOND_WINDOW, RCM, ITC_NOT_AVAILABLE,
               INCLUDED_VERIFY_AMENDMENT, INCLUDED)
_INCLUDED_CRITERIA = f"{INCLUDED}*"
_APRIL_TO_OCTOBER_MONTHS = 7

ITC_COMPARISON_TITLE = "1. 8A vs 2B ITC (portal Table 8A filters)"
ITC_COMPARISON_ROWS = 7
STATUS_MATCH, STATUS_MISMATCH, STATUS_UNAVAILABLE = "MATCH", "MISMATCH", "8A ITC UNAVAILABLE"
_LABEL_8A = "8A ITC (portal, ITC Availability = Yes)"
_LABEL_2B = f"2B ITC (Audit Note = {INCLUDED})"
_LABEL_IMS = "IMS: ITC reduction not required (credit notes)"
_LABEL_2B_IMS = "2B ITC after IMS"


def _flag(value: object) -> str:
    return "" if value is None or (isinstance(value, float) and pd.isna(value)) else str(value).strip().upper()


def _amount(value: object) -> float:
    number = pd.to_numeric(value, errors="coerce")
    return 0.0 if pd.isna(number) else float(number)


def two_b_audit_note(row: Mapping, fy: str) -> str:
    """Classify one 2B document for the Table 8A comparison and Suggested 6A1 review."""
    source = _flag(row.get("source")) or _flag(row.get("type"))
    if source in {"IMPG", "IMPGSEZ"}:
        return IMPORTS
    start_year = int(fy[:4])
    document = _date(row.get("Invoice Date"))
    period = _flag(row.get("Period")).zfill(6)
    rcm = _flag(row.get("RCM"))
    itc = _flag(row.get("ITC Available"))
    if document and document < date(start_year, 4, 1):
        if rcm == "Y":
            return RCM
        if itc == "N":
            return ITC_NOT_AVAILABLE
        if (rcm == "N" and itc == "Y" and document >= date(start_year - 1, 4, 1)
                and period in fy_periods_with_8a_window(fy)[:_APRIL_TO_OCTOBER_MONTHS]):
            return PREV_FY
        return PREV_FY_REVIEW
    if document and document > date(start_year + 1, 3, 31):
        return NEXT_FY
    if period not in set(fy_periods_with_8a_window(fy)):
        return BEYOND_WINDOW
    if rcm == "Y":
        return RCM
    if itc == "N":
        return ITC_NOT_AVAILABLE
    if row.get("Amendment_Type") == "original_unavailable":
        return INCLUDED_VERIFY_AMENDMENT
    return INCLUDED


def is_next_fy_8c(eight_a: Mapping, fy: str) -> bool:
    """A selected-FY 8A document first reported in April–October next-FY 2B, with ITC available and no RCM.

    An amended document counts from its original's 2B period, not the amendment's."""
    next_fy_periods = fy_periods_with_8a_window(fy)[12:]
    first_period = eight_a.get("8A Original 2B Period") or eight_a.get("8A 2B Period")
    return (_flag(first_period).zfill(6) in next_fy_periods
            and _flag(eight_a.get("8A RCM")) != "Y" and _flag(eight_a.get("8A ITC Availability")) not in {"N", "NO"})


def _line(label: str, count: int, heads: Iterable[float]) -> dict:
    values = [round(float(value), 2) + 0.0 for value in heads]  # plain floats for JSON; + 0.0 clears -0.0
    return {"label": label, "count": int(count), "heads": values, "total": round(sum(values), 2) + 0.0}


def _column(frame: pd.DataFrame, name: str) -> pd.Series:
    return frame[name] if name in frame else pd.Series(None, index=frame.index, dtype=object)


def compare_8a_2b_itc(eight_a_rows: Iterable[Mapping], two_b: pd.DataFrame) -> dict:
    """Python mirror of the Summary formulas, for the completion dialog. ``two_b`` must carry the Audit Note."""
    rows = list(eight_a_rows)
    has_actual = not rows or any(row.get(head) is not None for row in rows for head in ACTUAL_TAX_HEADS)
    available = [row for row in rows if _flag(row.get("8A ITC Availability")) == "YES"]
    eight_a_raw = [sum(_amount(row.get(head)) for row in available) for head in ACTUAL_TAX_HEADS]
    eight_a = _line(_LABEL_8A, len(available), eight_a_raw) if has_actual else None
    included = two_b[_column(two_b, "Audit Note").map(lambda note: str(note or "").startswith(INCLUDED))]
    no_reduction = included[_column(included, "nt.itcRedReq").map(_flag).eq("N")]
    before_raw = [_column(included, head).map(_amount).sum() for head in TAX_HEADS]
    ims_raw = [-_column(no_reduction, head).map(_amount).sum() for head in TAX_HEADS]
    after_raw = [a + b for a, b in zip(before_raw, ims_raw)]
    before = _line(_LABEL_2B, len(included), before_raw)
    ims = _line(_LABEL_IMS, len(no_reduction), ims_raw)
    after = _line(_LABEL_2B_IMS, len(included), after_raw)
    difference = None
    if eight_a:
        # Like the workbook: subtract unrounded sums, then ROUND each head and the total once.
        difference = _line("Difference (8A minus 2B)", 0, (a - b for a, b in zip(eight_a_raw, after_raw)))
        difference["total"] = round(float(sum(eight_a_raw) - sum(after_raw)), 2) + 0.0  # plain float for JSON
    status = (STATUS_UNAVAILABLE if difference is None
              else STATUS_MATCH if not any([*difference["heads"], difference["total"]]) else STATUS_MISMATCH)
    return {"eight_a": eight_a, "two_b": before, "ims": ims, "two_b_after_ims": after, "difference": difference, "status": status}


def itc_comparison_details(comparison: dict) -> dict:
    """Totals the completion dialog shows; the workbook carries the per-head detail."""
    total = lambda key: comparison[key]["total"] if comparison.get(key) else None
    return {
        "status": comparison["status"], "eight_a_itc": total("eight_a"),
        "two_b_itc": total("two_b_after_ims"), "difference": total("difference"),
    }


def sheet_ranges(sheet, header_row: int) -> dict[str, str]:
    """Absolute data ranges by header, for SUMIFS/COUNTIFS on another sheet."""
    last = max(header_row + 1, sheet.max_row)
    return {
        cell.value: f"'{sheet.title}'!${get_column_letter(cell.column)}${header_row + 1}:${get_column_letter(cell.column)}${last}"
        for cell in sheet[header_row] if cell.value
    }


def write_itc_comparison(summary, conso, two_b_sheet, first_row: int, *, available: bool, comparison_row: int,
                         amount_format: str) -> None:
    """Write section 1 as SUMIFS formulas over the 8A Conso and 2B sheets."""
    header = first_row
    eight_a_row, two_b_row, ims_row, after_row, difference_row, result_row = range(header + 1, header + ITC_COMPARISON_ROWS)
    for column, label in enumerate((ITC_COMPARISON_TITLE, "Count", *TAX_HEADS, "Total"), 1):
        summary.cell(header, column, label)
    for row, label in ((eight_a_row, _LABEL_8A), (two_b_row, _LABEL_2B), (ims_row, _LABEL_IMS), (after_row, _LABEL_2B_IMS),
                       (difference_row, "Difference (8A minus 2B after IMS)"), (result_row, "Result")):
        summary.cell(row, 1, label)

    eight_a = sheet_ranges(conso, 3) if conso is not None else {}
    if available and "ITC Availability" in eight_a:
        yes = f'{eight_a["ITC Availability"]},"Yes"'
        summary.cell(eight_a_row, 2, f"=COUNTIFS({yes})")
        for column, head in enumerate(ACTUAL_TAX_HEADS, 3):
            summary.cell(eight_a_row, column, f"=SUMIFS({eight_a[head]},{yes})")
    else:
        available = False
        summary.cell(eight_a_row, 2, "Actual Table 8A ITC unavailable in source")

    two_b = sheet_ranges(two_b_sheet, 1)
    included = f'{two_b["Audit Note"]},"{_INCLUDED_CRITERIA}"'
    no_reduction = f'{included},{two_b["nt.itcRedReq"]},"N"' if "nt.itcRedReq" in two_b else None
    summary.cell(two_b_row, 2, f"=COUNTIFS({included})")
    summary.cell(ims_row, 2, f"=COUNTIFS({no_reduction})" if no_reduction else 0)
    summary.cell(after_row, 2, f"=B{two_b_row}")
    for column, head in enumerate(TAX_HEADS, 3):
        letter = get_column_letter(column)
        summary.cell(two_b_row, column, f"=SUMIFS({two_b[head]},{included})")
        summary.cell(ims_row, column, f"=-SUMIFS({two_b[head]},{no_reduction})" if no_reduction else 0)
        summary.cell(after_row, column, f"={letter}{two_b_row}+{letter}{ims_row}")
    for row in (eight_a_row, two_b_row, ims_row, after_row):
        if available or row != eight_a_row:
            summary.cell(row, 7, f"=SUM(C{row}:F{row})")

    if available:
        for column in range(3, 8):
            letter = get_column_letter(column)
            summary.cell(difference_row, column, f"=ROUND({letter}{eight_a_row}-{letter}{after_row},2)")
        summary.cell(result_row, 2, f'=IF(COUNTIF(C{difference_row}:G{difference_row},0)=5,"{STATUS_MATCH}","{STATUS_MISMATCH}")')
    else:
        summary.cell(result_row, 2, STATUS_UNAVAILABLE)
    style_8a_summary_rows(summary, header, header, template=comparison_row, amount_format=amount_format, amount_columns=())
    style_8a_summary_rows(summary, eight_a_row, difference_row, template=comparison_row + 2, amount_format=amount_format)
    style_8a_summary_rows(summary, result_row, result_row, template=comparison_row + 1, amount_format=amount_format, amount_columns=())
    summary.merge_cells(start_row=result_row, start_column=2, end_row=result_row, end_column=7)
