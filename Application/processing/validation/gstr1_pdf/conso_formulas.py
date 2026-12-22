"""Conso-backed values and Excel formulas for GSTR-1 validation workbooks."""

from __future__ import annotations
from Application.excel_metadata import save_export

from decimal import Decimal, ROUND_HALF_UP
from pathlib import Path
from typing import Iterable, Mapping

from openpyxl import load_workbook
from openpyxl.utils import get_column_letter
from Application.processing.exporters.returns.gstr1_conso_rows import AMENDMENT_SHEET, display_period


_METRICS = ("taxable", "igst", "cgst", "sgst", "cess")
TABLE_10 = ("10", "B2CSA Net Differential")
REVIEW_NEEDED = "Review needed"

_MAIN_SHEET = "GSTR1_Conso"
_HSN_SHEET = "HSN"
_MAIN_HEADERS = {
    "taxable": "Taxable Value", "igst": "IGST", "cgst": "CGST",
    "sgst": "SGST", "cess": "Cess",
}
_HSN_HEADERS = {
    "taxable": "Taxable Value", "igst": "IGST", "cgst": "CGST",
    "sgst": "SGST", "cess": "Cess",
}
_MAIN_RULES = {
    ("4A", "B2B Regular"): (("Section", "B2B"), ("Reverse Charge", "<>Y")),
    ("4B", "B2B Reverse Charge"): (("Section", "B2B"), ("Reverse Charge", "Y")),
    ("5", "B2CL"): (("Section", "B2CL"),),
    ("6A", "Exports Total"): (("Section", "EXP"),),
    ("6A", "EXPWP"): (("Section", "EXP"), ("Export Type", "WPAY")),
    ("6A", "EXPWOP"): (("Section", "EXP"), ("Export Type", "WOPAY")),
    ("7", "B2CS"): (("Section", "B2CS"),),
    ("9B", "CDNR Total"): (("Section", "CDNR"),),
    ("9B", "CDNUR Total"): (("Section", "CDNUR"),),
    ("9C", "CDNRA Total"): (("Section", "CDNRA"),),
    ("9D", "CDNURA Total"): (("Section", "CDNURA"),),
    ("11A", "AT Total"): (("Section", "AT"),),
    ("11B", "ATADJ Total"): (("Section", "ATADJ"),),
    ("11A Amendment", "ATA Total"): (("Section", "ATA"),),
    ("11B Amendment", "ATADJA Total"): (("Section", "ATADJA"),),
}
_TABLE_8_TAXABLE_COLUMNS = {
    "Nil/Exempt/Non-GST Total": "Taxable Value",
    "Nil": "Nil Rated",
    "Exempted": "Exempted",
    "Non-GST": "Non-GST",
}
_HSN_RULES = {
    ("12", "HSN Total"): (),
    ("12", "HSN B2B Total"): (("HSN Type", "B2B"),),
    ("12", "HSN B2C Total"): (("HSN Type", "B2C"),),
}


def apply_static_conso_values(workbook_path: Path, rows: list[dict], *, tolerance: float = 1.0) -> None:
    """Replace applicable ZIP amounts with values projected into the conso sheets."""
    workbook = load_workbook(workbook_path, data_only=False)
    amendment_records = _sheet_records(workbook[AMENDMENT_SHEET]) if AMENDMENT_SHEET in workbook else []
    for row in rows:
        if (row.get("table"), row.get("particulars")) == TABLE_10:
            _apply_table_10(row, amendment_records, tolerance=tolerance)
            continue
        rule = _rule_for(row)
        if rule is None:
            continue
        sheet, headers, criteria = rule
        records = _sheet_records(workbook[sheet])
        for metric in _METRICS:
            zip_key = f"zip_{metric}"
            if row.get(zip_key, "") in (None, ""):
                continue
            row[zip_key] = _sum_records(records, headers[metric], row.get("month", ""), criteria)
        _refresh_row_result(row, tolerance=tolerance)


def apply_live_conso_formulas(workbook_path: Path, *, tolerance: float = 1.0) -> None:
    """Write live ZIP amount, difference, and status formulas to GSTR1_Validation."""
    workbook = load_workbook(workbook_path)
    if "GSTR1_Validation" not in workbook.sheetnames:
        raise ValueError("GSTR1 validation sheet is missing.")
    validation = workbook["GSTR1_Validation"]
    for row_number in range(8, validation.max_row + 1):
        if validation.cell(row_number, 22).value == REVIEW_NEEDED:
            continue
        rule = _rule_for({"table": validation.cell(row_number, 2).value, "particulars": validation.cell(row_number, 3).value})
        if rule is None:
            continue
        sheet_name, headers, criteria = rule
        source = workbook[sheet_name]
        period_header = "Month" if sheet_name == _HSN_SHEET else "Period"
        _validate_headers(source, (period_header, *headers.values(), *(name for name, _ in criteria)))
        has_formula = False
        for offset, metric in enumerate(_METRICS, start=11):
            zip_cell = validation.cell(row_number, offset)
            if zip_cell.value in (None, ""):
                continue
            if sheet_name == AMENDMENT_SHEET and validation.cell(row_number, offset - 6).value in (None, ""):
                continue
            zip_cell.value = _sum_formula(
                source,
                headers[metric],
                f"$A{row_number}",
                criteria,
                special_nil=_is_nil_rule(rule) and headers[metric] == "Taxable Value",
            )
            diff_cell = validation.cell(row_number, offset + 6)
            pdf_ref = validation.cell(row_number, offset - 6).coordinate
            diff_cell.value = f"=ROUND({pdf_ref},2)-ROUND({zip_cell.coordinate},2)"
            has_formula = True
        if has_formula:
            diff_refs = ",".join(
                f'ABS({validation.cell(row_number, column).coordinate})>{_decimal_text(tolerance)}'
                for column in range(16, 22)
                if validation.cell(row_number, column).value not in (None, "")
            )
            validation.cell(row_number, 22).value = f'=IF(OR({diff_refs}),"Mismatch","Match")'
    workbook.calculation.calcMode = "auto"
    workbook.calculation.fullCalcOnLoad = True
    workbook.calculation.forceFullCalc = True
    save_export(workbook, workbook_path, 'conso', previous=workbook_path)


def _rule_for(row: Mapping[str, object]):
    key = (str(row.get("table") or ""), str(row.get("particulars") or ""))
    if key == TABLE_10:
        return AMENDMENT_SHEET, _MAIN_HEADERS, (("Section", "B2CSA"), ("Values", "Difference"), ("Status", "Matched"))
    if key in _MAIN_RULES:
        return _MAIN_SHEET, _MAIN_HEADERS, _MAIN_RULES[key]
    if key in _HSN_RULES:
        return _HSN_SHEET, _HSN_HEADERS, _HSN_RULES[key]
    if key[0] == "8" and key[1] in _TABLE_8_TAXABLE_COLUMNS:
        headers = {**_MAIN_HEADERS, "taxable": _TABLE_8_TAXABLE_COLUMNS[key[1]]}
        return _MAIN_SHEET, headers, (("Section", "NIL"),)
    return None


def _apply_table_10(row: dict, records: list[dict], *, tolerance: float) -> None:
    _, headers, criteria = _rule_for(row)
    period_records = [record for record in records if _matches(record, row["month"], (("Section", "B2CSA"),))]
    if not any(record["Values"] == "Difference" for record in period_records) or any(
        record["Status"] != "Matched" for record in period_records
    ):
        row["remarks"] = "Original B2C Small amounts could not be verified from the available returns."
    elif row.get("pdf_taxable") in (None, ""):
        row["remarks"] = "The filed PDF Table 10 net amount could not be read."
    else:
        row["zip_count"] = row["diff_count"] = ""
        for metric in _METRICS:
            row[f"zip_{metric}"] = _sum_records(period_records, headers[metric], row["month"], criteria)
        _refresh_row_result(row, tolerance=tolerance)
        return
    row["status"] = REVIEW_NEEDED
    for metric in (*_METRICS, "count"):
        row[f"zip_{metric}"] = row[f"diff_{metric}"] = ""


def _is_nil_rule(rule) -> bool:
    return rule[0] == _MAIN_SHEET and rule[2] == (("Section", "NIL"),)


def _sheet_records(sheet) -> list[dict[str, object]]:
    header_row = next((row for row in range(1, 4) if sheet.cell(row, 1).value in {"Period", "Month", "Values"}), 1)
    headers = {str(sheet.cell(header_row, col).value): col for col in range(1, sheet.max_column + 1)}
    return [
        {name: sheet.cell(row, col).value for name, col in headers.items()}
        for row in range(header_row + 1, sheet.max_row + 1)
    ]


def _sum_records(records: Iterable[Mapping[str, object]], header: str, period: object, criteria) -> float:
    if header == "Taxable Value" and criteria == (("Section", "NIL"),):
        return _round(sum(_number(record.get(name)) for record in records if _matches(record, period, criteria) for name in ("Nil Rated", "Exempted", "Non-GST")))
    return _round(sum(_number(record.get(header)) for record in records if _matches(record, period, criteria)))


def _matches(record: Mapping[str, object], period: object, criteria) -> bool:
    if display_period(record.get("Period") or record.get("Month")) != display_period(period):
        return False
    for header, expected in criteria:
        actual = str(record.get(header) or "").strip().upper()
        expected = expected.upper()
        if expected == "<>Y":
            if actual == "Y":
                return False
        elif actual != expected:
            return False
    return True


def _sum_formula(sheet, header: str, period_ref: str, criteria, *, special_nil: bool) -> str:
    if special_nil:
        return "=" + "+".join(_sum_formula(sheet, name, period_ref, criteria, special_nil=False)[1:] for name in ("Nil Rated", "Exempted", "Non-GST"))
    table = next(iter(sheet.tables.values()), None)
    if table:
        ranges = lambda name: f"{table.displayName}[{name}]"
    else:
        header_row = next((row for row in range(1, 4) if sheet.cell(row, 1).value in {"Period", "Month", "Values"}), 1)
        columns = {str(sheet.cell(header_row, col).value): get_column_letter(col) for col in range(1, sheet.max_column + 1)}
        ranges = lambda name: f"'{sheet.title}'!${columns[name]}:${columns[name]}"
    pairs = [ranges("Month" if sheet.title == _HSN_SHEET else "Period"), period_ref]
    for name, expected in criteria:
        pairs.extend((ranges(name), f'"{expected}"'))
    return f"=SUMIFS({ranges(header)},{','.join(pairs)})"


def _validate_headers(sheet, required: Iterable[str]) -> None:
    header_row = next((row for row in range(1, 4) if sheet.cell(row, 1).value in {"Period", "Month", "Values"}), 1)
    available = {str(sheet.cell(header_row, col).value) for col in range(1, sheet.max_column + 1)}
    missing = [name for name in required if name not in available]
    if missing:
        raise ValueError(f"{sheet.title} is missing required validation column: {missing[0]}")


def _number(value: object) -> Decimal:
    try:
        return Decimal(str(value or 0))
    except Exception:
        return Decimal("0")


def _round(value: Decimal) -> float:
    return float(value.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP))


def _decimal_text(value: float) -> str:
    return format(Decimal(str(value)).quantize(Decimal("0.00")), "f")


def _refresh_row_result(row: dict, *, tolerance: float) -> None:
    mismatch = False
    comparable = 0
    for metric in _METRICS:
        pdf_key, zip_key, diff_key = f"pdf_{metric}", f"zip_{metric}", f"diff_{metric}"
        if row.get(pdf_key, "") in (None, "") or row.get(zip_key, "") in (None, ""):
            row[diff_key] = ""
            continue
        diff = _round(_number(row[pdf_key]) - _number(row[zip_key]))
        row[diff_key] = diff
        comparable += 1
        mismatch = mismatch or abs(diff) > tolerance
    if comparable:
        row["status"] = "Mismatch" if mismatch else "Match"
