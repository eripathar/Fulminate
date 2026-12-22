from __future__ import annotations

from collections.abc import Iterable, Mapping, Sequence
from typing import TYPE_CHECKING

import pandas as pd
from openpyxl.styles import Alignment, Font
from openpyxl.utils import get_column_letter

from Application.processing.exporters.common.features import apply_amount_number_format
from Application.processing.validation.two_b_vs_three_b import round2

from .gstr2b_amendments import apply_validation_formulas
from .gstr2b_validation_projection import UNVERIFIED_AMENDMENT_MOVEMENT, apply_validation_match_formatting

if TYPE_CHECKING:
    from Application.processing.conso.gstr3b_filed import FiledOtherITC


def _write_filed_columns(sheet, rows: Sequence[dict[str, object]], filed_by_period: Mapping[str, FiledOtherITC],
                         heads: list[str], amount_format: str | None) -> None:
    tax_count = len(heads)
    filed_start = sheet.max_column + 1
    difference_start = filed_start + tax_count
    status_column = difference_start + tax_count
    center = Alignment(horizontal="center", vertical="center")
    for start, heading in ((filed_start, "Filed GSTR-3B 4A(5)"), (difference_start, "2B Detailed − Filed 4A(5)")):
        sheet.merge_cells(start_row=1, start_column=start, end_row=1, end_column=start + tax_count - 1)
        sheet.cell(1, start, heading).font = Font(bold=True)
        sheet.cell(1, start).alignment = center
        for offset, head in enumerate(heads):
            column = start + offset
            sheet.cell(2, column, head).font = Font(bold=True)
            sheet.cell(2, column).alignment = center
            sheet.column_dimensions[get_column_letter(column)].width = 14
    sheet.merge_cells(start_row=1, start_column=status_column, end_row=2, end_column=status_column)
    sheet.cell(1, status_column, "Filed check").font = Font(bold=True)
    sheet.column_dimensions[get_column_letter(status_column)].width = 37

    period = ""
    for row_index, row in enumerate(rows, 3):
        period = str(row.get("month") or period)
        if not str(row.get("particulars", "")).startswith("Total"):
            continue
        filed = filed_by_period[period]
        for offset, amount in enumerate(filed.amounts[:tax_count]):
            sheet.cell(row_index, filed_start + offset, amount).number_format = "0.00"

        status = filed.detail
        if row.get("filed_two_b_ready") is False:
            for row_number in range(row_index - 4, row_index + 1):
                for column in range(3, 3 + 2 * tax_count):
                    sheet.cell(row_number, column).value = None
            status = f"2B unavailable / {status}"
        elif filed.amounts:
            checks = []
            for offset in range(tax_count):
                detail_cell = sheet.cell(row_index, 3 + tax_count + offset)
                filed_cell = sheet.cell(row_index, filed_start + offset)
                inputs = f"{detail_cell.coordinate},{filed_cell.coordinate}"
                delta = sheet.cell(row_index, difference_start + offset,
                                   f'=IF(COUNT({inputs})=2,ROUND({detail_cell.coordinate}-{filed_cell.coordinate},2),"")')
                delta.number_format = "0.00"
                checks.append(f"ABS({delta.coordinate})<=0.01")
            hidden_cess_differs = tax_count == 3 and abs(round2(float(row["det_cess"]) - filed.amounts[3])) > 0.01
            if row.get("filed_review"):
                status = f"Amendment review needed ({status})"
            elif hidden_cess_differs:
                status = f"Difference ({status})"
            else:
                deltas = f"{sheet.cell(row_index, difference_start).coordinate}:{sheet.cell(row_index, status_column - 1).coordinate}"
                status = (f'=IF(COUNT({deltas})<{tax_count},"Amounts unavailable",'
                          f'IF(AND({",".join(checks)}),"Match ({status})","Difference ({status})"))')
        sheet.cell(row_index, status_column, status).alignment = Alignment(wrap_text=True)
    if amount_format:
        apply_amount_number_format(sheet, range(filed_start, status_column), amount_format, start_row=3)


def summarize_validation_values(rows: Iterable[dict[str, object]]) -> dict[str, object]:
    period = ""
    matched, mismatches, unvalidated, review = [], [], [], []
    for row in rows:
        period = str(row.get("month") or period)
        label = str(row.get("particulars") or "")
        if period and label.startswith("B2BA") and UNVERIFIED_AMENDMENT_MOVEMENT in label:
            review.append(period)
        if not period or not label.startswith("Total"):
            continue
        values = [row.get(f"diff_{head}") for head in ("igst", "cgst", "sgst", "cess")]
        if label != "Total" or any(not isinstance(value, (int, float)) for value in values):
            unvalidated.append(period)
        elif any(abs(value) > 0.01 for value in values):
            mismatches.append(period)
        elif period not in review:
            matched.append(period)
    return {"matched_count": len(matched), "total_count": len(matched) + sum(period not in review for period in mismatches),
            "mismatch_periods": mismatches, "not_validated_periods": unvalidated, "review_periods": review}


def write_gstr2b_validation_sheet(
    writer: pd.ExcelWriter,
    validation_rows: Sequence[dict[str, object]],
    *,
    hide_cess_column: bool = False,
    has_amendments: bool = False,
    write_detail_formulas: bool = True,
    sheet_name: str = "2B_Validation",
    amount_format: str | None = None,
    filed_by_period: Mapping[str, FiledOtherITC] | None = None,
):
    tax_subs = ["igst", "cgst", "sgst"] if hide_cess_column else ["igst", "cgst", "sgst", "cess"]
    tax_prefixes = ["summ", "det", "3b", "diff"]
    columns = ["month", "particulars"] + [
        f"{prefix}_{tax}" for prefix in tax_prefixes for tax in tax_subs
    ]
    frame = pd.DataFrame(list(validation_rows)).drop(columns=["3b_source"], errors="ignore")
    frame = frame.reindex(columns=columns)
    if not frame.empty:
        frame["month"] = frame["month"].map(lambda value: "" if value is None else str(value))
    frame.to_excel(writer, sheet_name=sheet_name, index=False, startrow=2, header=False)
    worksheet = writer.book[sheet_name]

    tax_count = len(tax_subs)
    group_headers = [
        ("Period", 1, 1),
        (";)", 2, 2),
        ("GSTR 2B - Summary", 3, 3 + tax_count - 1),
        ("GSTR 2B - Detailed", 3 + tax_count, 3 + 2 * tax_count - 1),
        ("Sysgen GSTR 3B - 4A5", 3 + 2 * tax_count, 3 + 3 * tax_count - 1),
        ("Difference", 3 + 3 * tax_count, 3 + 4 * tax_count - 1),
    ]
    header_font = Font(bold=True)
    center = Alignment(horizontal="center", vertical="center")
    for label, start_column, end_column in group_headers:
        cell = worksheet.cell(row=1, column=start_column, value=label)
        cell.font = header_font
        cell.alignment = center
        if start_column != end_column:
            worksheet.merge_cells(
                start_row=1,
                start_column=start_column,
                end_row=1,
                end_column=end_column,
            )
    for group_index, _prefix in enumerate(tax_prefixes):
        for tax_index, tax in enumerate(tax_subs):
            cell = worksheet.cell(row=2, column=3 + group_index * tax_count + tax_index, value=tax)
            cell.font = header_font
            cell.alignment = center
    worksheet.merge_cells(start_row=1, start_column=1, end_row=2, end_column=1)
    worksheet.merge_cells(start_row=1, start_column=2, end_row=2, end_column=2)
    for row in range(3, worksheet.max_row + 1):
        worksheet.cell(row=row, column=1).number_format = "@"
    for column in range(1, worksheet.max_column + 1):
        worksheet.column_dimensions[get_column_letter(column)].width = 10.0 if column <= 2 else 12.0

    apply_validation_formulas(
        worksheet,
        has_amendments=has_amendments,
        hide_cess_column=hide_cess_column,
        write_detail_formulas=write_detail_formulas,
    )
    if amount_format:
        apply_amount_number_format(worksheet, range(3, len(columns) + 1), amount_format, start_row=3)
    apply_validation_match_formatting(worksheet, hide_cess_column=hide_cess_column)
    if any(UNVERIFIED_AMENDMENT_MOVEMENT in str(row.get("particulars")) for row in validation_rows):
        summary = summarize_validation_values(validation_rows)
        period = ""
        for row in range(3, worksheet.max_row + 1):
            period = str(worksheet.cell(row, 1).value or period)
            label = worksheet.cell(row, 2)
            if UNVERIFIED_AMENDMENT_MOVEMENT in str(label.value):
                status = "Mismatch + Review needed" if period in summary["mismatch_periods"] else "Review needed"
                label.value = f"{label.value}. {status}"
    if filed_by_period is not None:
        _write_filed_columns(worksheet, validation_rows, filed_by_period, tax_subs, amount_format)
    writer.book.calculation.calcMode = "auto"
    writer.book.calculation.fullCalcOnLoad = True
    writer.book.calculation.forceFullCalc = True
    return worksheet


__all__ = ["write_gstr2b_validation_sheet"]
