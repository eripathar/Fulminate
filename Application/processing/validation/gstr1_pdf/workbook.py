from __future__ import annotations
from Application.excel_metadata import save_export

from collections import OrderedDict, defaultdict
from pathlib import Path
from typing import Iterable, List, Sequence

from openpyxl import load_workbook
from openpyxl.formatting.rule import FormulaRule
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter

from Application.business_rules.period_rules import format_period_segments
from Application.processing.exporters.returns.gstr1_conso_rows import AMENDMENT_SHEET, HSN_SHEET, display_period
from Application.processing.exporters.returns.gstr1_hsn_comparison import (
    ALLOCATION_CONFLICT, HSN_COMPARISON_SHEET, RATE_CONFLICT,
)
from Application.processing.exporters.returns.gstr1_hsn_validation import RATE_TOLERANCE


DETAIL_COLUMNS = ["month", "table", "particulars"]
METRICS = ["count", "taxable", "igst", "cgst", "sgst", "cess"]
VALIDATION_COLUMNS = (
    DETAIL_COLUMNS
    + [f"pdf_{metric}" for metric in METRICS]
    + [f"zip_{metric}" for metric in METRICS]
    + [f"diff_{metric}" for metric in METRICS]
    + ["status", "remarks"]
)

_GROUPS = [
    ("Details", 3, "285875"),
    ("Filed GSTR-1 PDF", 6, "2E678A"),
    ("Portal ZIP", 6, "28706F"),
    ("Difference", 6, "52677D"),
    ("Result", 2, "235B48"),
]
_SUBHEADERS = [
    "Month", "Table", "Particulars",
    "Count", "Taxable", "IGST", "CGST", "SGST", "Cess",
    "Count", "Taxable", "IGST", "CGST", "SGST", "Cess",
    "Count", "Taxable", "IGST", "CGST", "SGST", "Cess",
    "Status", "Remarks",
]
_THIN_BORDER = Border(
    left=Side(style="thin", color="D7E0E7"),
    right=Side(style="thin", color="D7E0E7"),
    top=Side(style="thin", color="D7E0E7"),
    bottom=Side(style="thin", color="D7E0E7"),
)
_STATUS_FILLS = {
    "match": PatternFill("solid", fgColor="E2F0D9"),
    "mismatch": PatternFill("solid", fgColor="FFC7CE"),
    "error": PatternFill("solid", fgColor="FCE4D6"),
    "review needed": PatternFill("solid", fgColor="FFF2CC"),
}


def _unique(values: Iterable[str]) -> List[str]:
    return list(OrderedDict.fromkeys(value for value in values if value))


def _metadata_values(row: dict) -> tuple[str, str]:
    remarks = str(row.get("remarks", ""))
    pdf_value = ""
    zip_value = ""
    for part in remarks.split("|"):
        key, separator, value = part.strip().partition("=")
        if not separator:
            continue
        if key.strip().upper() == "PDF":
            pdf_value = value.strip()
        elif key.strip().upper() == "ZIP":
            zip_value = value.strip()
    return pdf_value, zip_value


def _format_period_values(values: Sequence[str]) -> str:
    compact = [value for value in values if len(value) == 6 and value.isdigit()]
    if len(compact) == len(values) and compact:
        return format_period_segments(compact)
    return ", ".join(values)


def _metadata_summary(rows: Sequence[dict], particulars: str) -> tuple[str, str, str, str]:
    matching = [row for row in rows if str(row.get("particulars", "")) == particulars]
    if not matching:
        return "", "", "Not checked", "Metadata unavailable on one or both sources"
    pairs = [(_metadata_values(row), row) for row in matching]
    pdf_values = _unique(pair[0][0] for pair in pairs)
    zip_values = _unique(pair[0][1] for pair in pairs)
    is_period = particulars == "Metadata Period"
    formatter = _format_period_values if is_period else lambda values: ", ".join(values)
    status = "Mismatch" if any(str(row.get("status", "")).lower() == "mismatch" for _, row in pairs) else "Match"
    mismatch_details = []
    for (pdf_value, zip_value), row in pairs:
        if str(row.get("status", "")).lower() == "mismatch":
            mismatch_details.append(f"{row.get('month', '')}: PDF={pdf_value}, ZIP={zip_value}")
    return formatter(pdf_values), formatter(zip_values), status, "; ".join(mismatch_details)


def _style_metadata_block(worksheet, rows: Sequence[dict]) -> None:
    worksheet.append(["Field", "PDF Value", "ZIP Value", "Result", "Remarks"])
    for cell in worksheet[2]:
        cell.font = Font(bold=True, color="FFFFFF")
        cell.fill = PatternFill("solid", fgColor="52677D")
        cell.alignment = Alignment(horizontal="center", vertical="center")
        cell.border = _THIN_BORDER

    for label, particulars in (("GSTIN", "Metadata GSTIN"), ("Period", "Metadata Period")):
        pdf_value, zip_value, status, remarks = _metadata_summary(rows, particulars)
        worksheet.append([label, pdf_value or "—", zip_value or "—", status, remarks])
        fill = _STATUS_FILLS.get(status.lower(), _STATUS_FILLS["error"])
        for cell in worksheet[worksheet.max_row][:5]:
            cell.fill = fill
            cell.border = _THIN_BORDER
        status_color = "176338" if status == "Match" else "9C0006" if status == "Mismatch" else "9C5700"
        worksheet.cell(worksheet.max_row, 4).font = Font(bold=True, color=status_color)


def _write_group_headers(worksheet) -> None:
    row_number = 6
    start_column = 1
    for label, width, color in _GROUPS:
        end_column = start_column + width - 1
        worksheet.merge_cells(
            start_row=row_number,
            start_column=start_column,
            end_row=row_number,
            end_column=end_column,
        )
        cell = worksheet.cell(row_number, start_column, label)
        cell.font = Font(bold=True, color="FFFFFF")
        cell.fill = PatternFill("solid", fgColor=color)
        cell.alignment = Alignment(horizontal="center", vertical="center")
        for column in range(start_column, end_column + 1):
            worksheet.cell(row_number, column).fill = PatternFill("solid", fgColor=color)
            worksheet.cell(row_number, column).border = _THIN_BORDER
        start_column = end_column + 1

    worksheet.append(_SUBHEADERS)
    for cell in worksheet[7]:
        cell.font = Font(bold=True, color="253748")
        cell.fill = PatternFill("solid", fgColor="E7EEF4")
        cell.alignment = Alignment(horizontal="center", vertical="center")
        cell.border = _THIN_BORDER


_AMENDMENT_TABLES = {
    "B2BA": "Table 9A", "B2CLA": "Table 9A", "EXPA": "Table 9A",
    "CDNRA": "Table 9C", "CDNURA": "Table 9D", "B2CSA": "Table 10",
    "ATA": "Table 11A", "ATADJA": "Table 11B",
}


def _excel_text(value: str) -> str:
    return '"' + value.replace('"', '""') + '"'


def _write_overall_heading(workbook, worksheet, rows: Sequence[dict], detail_rows: Sequence[dict]) -> None:
    issues = defaultdict(lambda: ([], []))
    for number, row in enumerate(detail_rows, start=8):
        period = display_period(row.get("month"))
        code = str(row.get("table") or "")
        table = "Table 12 (HSN)" if code == "12" else f"Table {code}" if code[:1].isdigit() else "Source files" if not code else row.get("particulars", code)
        mismatch, review = issues[period, table]
        status = f"$V${number}"
        mismatch.append(f'COUNTIF({status},"Mismatch")')
        review.append(f'IFERROR(IF(OR({status}="Review needed",{status}="Error"),1,0),1)')

    detail_periods = {row.get("month") for row in rows if row.get("status") == "Error"}
    for period in _unique(row.get("month", "") for row in rows):
        identity = [row for row in rows if row.get("month") == period and row.get("particulars") in {"Metadata GSTIN", "Metadata Period"}]
        label = (display_period(period), "Return identity")
        if any(str(row.get("status", "")).lower() == "mismatch" for row in identity):
            issues[label][0].append("1")
        if len(identity) < 2 and period not in detail_periods:
            issues[label][1].append("1")

    hsn_findings = {}
    if HSN_COMPARISON_SHEET in workbook:
        comparison = workbook[HSN_COMPARISON_SHEET]
        ranges = {
            col: f"'{HSN_COMPARISON_SHEET}'!${col}$2:${col}${comparison.max_row}"
            for col in ("A", "C", "D")
        }
        for month in _unique(cell.value for cell in comparison["A"][1:]):
            mismatch, review = issues[month, "Table 12 (HSN)"]
            month_ref = f'{ranges["A"]},{_excel_text(month)}'
            mismatch.append(f'COUNTIFS({month_ref},{ranges["C"]},"Mismatch")')
            review.append(f'COUNTIFS({month_ref},{ranges["C"]},"Review needed")')
            hsn_findings[month] = "".join(
                f'&IF(COUNTIFS({month_ref},{ranges["D"]},{_excel_text(reason)})>0,'
                f'{_excel_text(" (" + reason + ")")},"")'
                for reason in (RATE_CONFLICT, ALLOCATION_CONFLICT)
            )

    if HSN_SHEET in workbook:
        hsn = workbook[HSN_SHEET]
        header = next((r for r in range(1, 4) if hsn.cell(r, 1).value == "Month"), None)
        if header and hsn.max_row > header:
            month_range = f"'{HSN_SHEET}'!$A${header + 1}:$A${hsn.max_row}"
            rate_range = f"'{HSN_SHEET}'!$M${header + 1}:$M${hsn.max_row}"
            status_range = f"'{HSN_SHEET}'!$Y${header + 1}:$Y${hsn.max_row}"
            for month in _unique(str(hsn.cell(r, 1).value or "") for r in range(header + 1, hsn.max_row + 1)):
                mismatch, review = issues[month, "Table 12 (HSN)"]
                month_ref = f"{month_range},{_excel_text(month)}"
                if hsn.cell(header, 25).value != "Source Check" or hsn.cell(header, 13).value != "Rate check":
                    review.append("1")
                    continue
                if HSN_COMPARISON_SHEET not in workbook:
                    mismatch.append(f'COUNTIFS({month_ref},{status_range},"MISMATCH")')
                    review.extend(
                        f'COUNTIFS({month_ref},{status_range},{_excel_text(status)})'
                        for status in ("NOT MAPPED", "HSN ONLY", "REVIEW OTHER SECTIONS", "REVIEW NEEDED")
                    )
                mismatch.extend(f'COUNTIFS({month_ref},{rate_range},"{bound}{RATE_TOLERANCE}")' for bound in (">", "<-"))
                review.append(f'COUNTIFS({month_ref},{rate_range},"NO DATA")')

    if AMENDMENT_SHEET in workbook:
        audit = workbook[AMENDMENT_SHEET]
        header = next((r for r in (1, 2) if audit.cell(r, 1).value == "Values"), None)
        if header and audit.max_row > header:
            references = dict.fromkeys((audit.cell(r, 3).value, audit.cell(r, 4).value) for r in range(header + 1, audit.max_row + 1))
            status_range = f"'{AMENDMENT_SHEET}'!$B${header + 1}:$B${audit.max_row}"
            month_range = f"'{AMENDMENT_SHEET}'!$C${header + 1}:$C${audit.max_row}"
            section_range = f"'{AMENDMENT_SHEET}'!$D${header + 1}:$D${audit.max_row}"
            for month, section in references:
                if month and section:
                    table = _AMENDMENT_TABLES.get(section, "Amendment audit")
                    issues[str(month), table][1].append(
                        f'COUNTIFS({month_range},{_excel_text(str(month))},{section_range},{_excel_text(str(section))},{status_range},"Unresolved")'
                    )

    for number, ((month, table), (mismatch, review)) in enumerate(issues.items(), start=8):
        worksheet.cell(number, 24, "=" + ("+".join(mismatch) or "0"))
        worksheet.cell(number, 25, "=" + ("+".join(review) or "0"))
        label = _excel_text(f"{month} / {table}")
        findings = hsn_findings.get(month, "") if table == "Table 12 (HSN)" else ""
        cell_status = (f'IF(X{number}>0,"Mismatch","")&IF(AND(X{number}>0,Y{number}>0)," + ","")'
                       f'&IF(Y{number}>0,"Review needed","")')
        worksheet.cell(number, 26, f'=IF(OR(X{number}>0,Y{number}>0),{label}&" — "&{cell_status}{findings},"")')

    end = max(8, len(issues) + 7)
    for column in ("X", "Y", "Z"):
        worksheet.column_dimensions[column].hidden = True
    result = f'=IF(SUM(X8:X{end})>0,IF(SUM(Y8:Y{end})>0,"Mismatch + Review needed","Mismatch"),IF(SUM(Y8:Y{end})>0,"Review needed","Match"))'
    details = f'=_xlfn.TEXTJOIN("  |  ",TRUE,Z8:Z{end})'
    heading = (
        ("A5:C5", "Overall validation"),
        ("D5:F5", result if issues else "Review needed"),
        ("G5:W5", details if issues else "No validation checks were available."),
    )
    for cells, value in heading:
        worksheet.merge_cells(cells)
        cell = worksheet[cells.split(":")[0]]
        cell.value = value
        cell.font = Font(bold=True, color="253748")
        cell.fill = PatternFill("solid", fgColor="E7EEF4")
        cell.alignment = Alignment(vertical="center", wrap_text=True)
    worksheet.row_dimensions[5].height = 70
    statuses = (("Match", "match"), ("Mismatch*", "mismatch"), ("Review needed", "review needed"))
    for text, fill in statuses:
        worksheet.conditional_formatting.add("D5:F5", FormulaRule(formula=[f'COUNTIF($D$5,"{text}")>0'], fill=_STATUS_FILLS[fill]))


def write_gstr1_validation_sheet(workbook_path: Path, rows: List[dict]) -> None:
    workbook = load_workbook(workbook_path)
    if "GSTR1_Validation" in workbook.sheetnames:
        del workbook["GSTR1_Validation"]
    worksheet = workbook.create_sheet("GSTR1_Validation")
    workbook.active = worksheet
    worksheet.sheet_view.showGridLines = False

    worksheet.merge_cells(start_row=1, start_column=1, end_row=1, end_column=len(VALIDATION_COLUMNS))
    title = worksheet.cell(1, 1, "GSTR-1 Validation — Filed PDF vs Portal ZIP")
    title.font = Font(bold=True, size=14, color="FFFFFF")
    title.fill = PatternFill("solid", fgColor="1F4E78")
    title.alignment = Alignment(horizontal="left", vertical="center")
    for column in range(1, len(VALIDATION_COLUMNS) + 1):
        worksheet.cell(1, column).fill = PatternFill("solid", fgColor="1F4E78")

    _style_metadata_block(worksheet, rows)
    _write_group_headers(worksheet)

    detail_rows = [
        row for row in rows
        if str(row.get("particulars", "")) not in {"Metadata GSTIN", "Metadata Period"}
    ]
    for row in detail_rows:
        worksheet.append([row.get(column, "") for column in VALIDATION_COLUMNS])
        worksheet.cell(worksheet.max_row, 1).value = display_period(row.get("month", ""))
        fill = _STATUS_FILLS.get(str(row.get("status", "")).strip().lower())
        for cell in worksheet[worksheet.max_row]:
            cell.border = _THIN_BORDER
            if fill:
                cell.fill = fill
        worksheet.cell(worksheet.max_row, 22).font = Font(bold=True)

    detail_end = worksheet.max_row
    _write_overall_heading(workbook, worksheet, rows, detail_rows)
    worksheet.freeze_panes = "D8"
    if detail_rows:
        worksheet.auto_filter.ref = f"A7:W{detail_end}"
    worksheet.row_dimensions[1].height = 24
    worksheet.row_dimensions[6].height = 22
    worksheet.row_dimensions[7].height = 30

    widths = [12, 10, 29] + [13] * 18 + [12, 48]
    for column, width in enumerate(widths, start=1):
        worksheet.column_dimensions[get_column_letter(column)].width = width
    for column in (1, 2, 3, 23):
        for row_number in range(8, detail_end + 1):
            worksheet.cell(row_number, column).alignment = Alignment(horizontal="left", vertical="center")
    for column in range(4, 22):
        for row_number in range(8, detail_end + 1):
            worksheet.cell(row_number, column).number_format = "#,##0" if column in (4, 10, 16) else "#,##0.00"

    save_export(workbook, workbook_path, 'conso', previous=workbook_path)
