"""Formula-driven comparison workbook for GSTR-2B validation details."""

from __future__ import annotations
from Application.excel_metadata import save_export

from pathlib import Path
from shutil import copy2
from typing import Dict, Iterable, List

from openpyxl import load_workbook
from openpyxl.utils import get_column_letter

from .gstr2b_rows import _apply_amendment_logic_to_rows


_AMENDMENT_COLUMNS = (
    "Amendment_Flag",
    "Amendment_Type",
    "Amendment_Ref_Period",
    "Amendment_Diff_Taxable",
    "Amendment_Diff_IGST",
    "Amendment_Diff_CGST",
    "Amendment_Diff_SGST",
    "Amendment_Diff_Cess",
)
_HELPER_COLUMNS = (
    "Validation Taxable",
    "Validation IGST",
    "Validation CGST",
    "Validation SGST",
    "Validation Cess",
)
_TAX_FIELD_TO_HELPER = {
    "Taxable value": "Validation Taxable",
    "IGST": "Validation IGST",
    "CGST": "Validation CGST",
    "SGST": "Validation SGST",
    "Cess": "Validation Cess",
}
_TAX_FIELD_TO_AMENDMENT_DIFF = {
    "Taxable value": "Amendment_Diff_Taxable",
    "IGST": "Amendment_Diff_IGST",
    "CGST": "Amendment_Diff_CGST",
    "SGST": "Amendment_Diff_SGST",
    "Cess": "Amendment_Diff_Cess",
}
_VALIDATION_SUBHEADER_TO_FIELD = {
    "IGST": "IGST",
    "CGST": "CGST",
    "SGST": "SGST",
    "CESS": "Cess",
}


def create_gstr2b_validation_formula_comparison(
    source_path: Path,
    output_path: Path,
) -> Path:
    """Create a standalone workbook comparing helper and direct Detail formulas.

    The source workbook is never modified.  The helper sheet uses the canonical
    amendment differential prepared on ``2B_Conso``; the direct sheet is an
    intentionally raw ``SUMIFS`` comparison that exposes amendment differences.
    """
    source_path = Path(source_path)
    output_path = Path(output_path)
    output_path.parent.mkdir(parents=True, exist_ok=True)
    copy2(source_path, output_path)

    workbook = load_workbook(output_path)
    if "2B_Conso" not in workbook.sheetnames or "2B_Validation" not in workbook.sheetnames:
        raise ValueError("The workbook must contain 2B_Conso and 2B_Validation sheets.")

    conso = workbook["2B_Conso"]
    _add_amendment_trace_columns(conso)
    _add_validation_helper_columns(conso)

    helper_sheet = workbook.copy_worksheet(workbook["2B_Validation"])
    helper_sheet.title = "2B_Validation_Helper"
    direct_sheet = workbook.copy_worksheet(workbook["2B_Validation"])
    direct_sheet.title = "2B_Validation_Direct"

    _write_detailed_formulas(helper_sheet, conso, helper=True)
    _write_detailed_formulas(direct_sheet, conso, helper=False)

    workbook.calculation.calcMode = "auto"
    workbook.calculation.fullCalcOnLoad = True
    workbook.calculation.forceFullCalc = True
    save_export(workbook, output_path, 'conso', previous=output_path)
    return output_path


def _headers(sheet) -> Dict[str, int]:
    return {
        str(sheet.cell(row=1, column=column).value or "").strip(): column
        for column in range(1, sheet.max_column + 1)
    }


def _append_columns(sheet, names: Iterable[str]) -> Dict[str, int]:
    headers = _headers(sheet)
    for name in names:
        if name not in headers:
            column = sheet.max_column + 1
            sheet.cell(row=1, column=column, value=name)
            sheet.column_dimensions[get_column_letter(column)].width = 19.0
            headers[name] = column
    return headers


def _header_column(headers: Dict[str, int], *names: str) -> int:
    for name in names:
        column = headers.get(name)
        if column:
            return column
    raise ValueError(f"2B_Conso is missing required column: {names[0]}")


def _add_amendment_trace_columns(sheet) -> None:
    headers = _append_columns(sheet, _AMENDMENT_COLUMNS)
    existing_headers = [
        str(sheet.cell(row=1, column=column).value or "").strip()
        for column in range(1, sheet.max_column + 1)
    ]
    rows: List[dict] = []
    for row_number in range(2, sheet.max_row + 1):
        rows.append({
            name: sheet.cell(row=row_number, column=column).value
            for column, name in enumerate(existing_headers, start=1)
            if name
        })

    enriched_rows = _apply_amendment_logic_to_rows(rows)
    for row_number, enriched in enumerate(enriched_rows, start=2):
        for name in _AMENDMENT_COLUMNS:
            sheet.cell(row=row_number, column=headers[name], value=enriched.get(name, ""))


def _add_validation_helper_columns(sheet) -> None:
    headers = _append_columns(sheet, _HELPER_COLUMNS)
    for required in ("source", *(_TAX_FIELD_TO_HELPER.keys()), *(_TAX_FIELD_TO_AMENDMENT_DIFF.values())):
        _header_column(headers, required)

    source_col = get_column_letter(_header_column(headers, "source"))
    itc_col = get_column_letter(_header_column(headers, "itcavl", "inv.itcavl"))
    rev_col = get_column_letter(_header_column(headers, "rev", "inv.rev"))
    for row_number in range(2, sheet.max_row + 1):
        for raw_name, helper_name in _TAX_FIELD_TO_HELPER.items():
            raw_col = get_column_letter(headers[raw_name])
            amendment_col = get_column_letter(headers[_TAX_FIELD_TO_AMENDMENT_DIFF[raw_name]])
            formula = (
                f'=IF(OR(UPPER(${source_col}{row_number})="IMPG",'
                f'UPPER(${source_col}{row_number})="IMPS",'
                f'UPPER(${source_col}{row_number})="ISD",'
                f'UPPER(${itc_col}{row_number})="N",'
                f'UPPER(${rev_col}{row_number})="Y"),0,'
                f'IF(OR(UPPER(${source_col}{row_number})="B2BA",'
                f'UPPER(${source_col}{row_number})="CDNRA"),'
                f'${amendment_col}{row_number},${raw_col}{row_number}))'
            )
            cell = sheet.cell(row=row_number, column=headers[helper_name], value=formula)
            cell.number_format = "0.00"


def _detailed_column_start(sheet) -> int:
    for column in range(1, sheet.max_column + 1):
        if sheet.cell(row=1, column=column).value == "GSTR 2B - Detailed":
            return column
    raise ValueError("2B_Validation is missing the GSTR 2B - Detailed header.")


def _write_detailed_formulas(validation_sheet, conso_sheet, *, helper: bool) -> None:
    conso_headers = _headers(conso_sheet)
    period_col = get_column_letter(_header_column(conso_headers, "Period"))
    source_col = get_column_letter(_header_column(conso_headers, "source"))
    itc_col = get_column_letter(_header_column(conso_headers, "itcavl", "inv.itcavl"))
    rev_col = get_column_letter(_header_column(conso_headers, "rev", "inv.rev"))
    source_last_row = conso_sheet.max_row
    detailed_start = _detailed_column_start(validation_sheet)
    detailed_end = next(
        column
        for column in range(detailed_start + 1, validation_sheet.max_column + 2)
        if column > validation_sheet.max_column
        or validation_sheet.cell(row=1, column=column).value == "Sysgen GSTR 3B - 4A5"
    )
    detailed_columns = range(detailed_start, detailed_end)

    for row_number in range(3, validation_sheet.max_row + 1):
        particulars = str(validation_sheet.cell(row=row_number, column=2).value or "")
        for column in detailed_columns:
            tax_head = str(validation_sheet.cell(row=2, column=column).value or "").upper()
            raw_field = _VALIDATION_SUBHEADER_TO_FIELD.get(tax_head)
            if raw_field is None:
                continue
            if particulars == "Total" or particulars.startswith("Total - Not validated"):
                validation_sheet.cell(
                    row=row_number,
                    column=column,
                    value=f"=SUM({get_column_letter(column)}{row_number - 4}:{get_column_letter(column)}{row_number - 1})",
                ).number_format = "0.00"
                continue

            source_field = f"Validation {raw_field}" if helper else raw_field
            amount_col = get_column_letter(conso_headers[source_field])
            period_formula = f'LOOKUP(2,1/($A$3:$A{row_number}<>""),$A$3:$A{row_number})'
            source_formula = f'LEFT($B{row_number},FIND(" ",$B{row_number}&" ")-1)'
            formula = (
                f"=SUMIFS('2B_Conso'!${amount_col}$2:${amount_col}${source_last_row},"
                f"'2B_Conso'!${period_col}$2:${period_col}${source_last_row},{period_formula},"
                f"'2B_Conso'!${source_col}$2:${source_col}${source_last_row},{source_formula}"
            )
            if not helper:
                formula += (
                    f",'2B_Conso'!${itc_col}$2:${itc_col}${source_last_row},\"<>N\""
                    f",'2B_Conso'!${rev_col}$2:${rev_col}${source_last_row},\"<>Y\""
                )
            formula += ")"
            validation_sheet.cell(row=row_number, column=column, value=formula).number_format = "0.00"
