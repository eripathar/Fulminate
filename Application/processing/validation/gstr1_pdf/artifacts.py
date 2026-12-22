from __future__ import annotations

import re
from decimal import Decimal, ROUND_HALF_UP
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from Application.processing.parsers.gstr1_hsn import hsn_entries, hsn_structure_warning

from .models import GSTR1ValidationArtifacts

GSTR1_VALIDATION_SHEET_COLUMNS = [
    "month",
    "table",
    "particulars",
    "pdf_count",
    "pdf_taxable",
    "pdf_igst",
    "pdf_cgst",
    "pdf_sgst",
    "pdf_cess",
    "zip_count",
    "zip_taxable",
    "zip_igst",
    "zip_cgst",
    "zip_sgst",
    "zip_cess",
    "diff_count",
    "diff_taxable",
    "diff_igst",
    "diff_cgst",
    "diff_sgst",
    "diff_cess",
    "status",
    "remarks",
]

_VALIDATION_METRICS = ("count", "taxable", "igst", "cgst", "sgst", "cess")
_SUMMARY_RE = re.compile(r"-?\d[\d,]*(?:\.\d+)?")
_MONTH_TO_NUM = {
    "january": "01",
    "february": "02",
    "march": "03",
    "april": "04",
    "may": "05",
    "june": "06",
    "july": "07",
    "august": "08",
    "september": "09",
    "october": "10",
    "november": "11",
    "december": "12",
}


def _to_float(value) -> float:
    if value is None:
        return 0.0
    if isinstance(value, (int, float)):
        return float(value)
    if isinstance(value, str):
        cleaned = value.replace(",", "").replace(" ", "").strip()
        if not cleaned:
            return 0.0
        try:
            return float(cleaned)
        except ValueError:
            return 0.0
    return 0.0

def _round_metric(value: Optional[float]) -> Optional[float]:

    if value is None:

        return None

    return float(Decimal(str(value)).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP))





def _zero_metrics() -> Dict[str, Optional[float]]:

    return {name: 0.0 for name in _VALIDATION_METRICS}





def _error_row(period: str, particulars: str, remarks: str) -> dict:

    row = {col: "" for col in GSTR1_VALIDATION_SHEET_COLUMNS}

    row["month"] = str(period)

    row["table"] = ""

    row["particulars"] = particulars

    row["status"] = "Error"

    row["remarks"] = remarks

    return row





def _metadata_row(period: str, particulars: str, pdf_value: str, zip_value: str) -> dict:

    row = {col: "" for col in GSTR1_VALIDATION_SHEET_COLUMNS}

    row["month"] = str(period)

    row["table"] = "META"

    row["particulars"] = particulars

    row["status"] = "Match" if str(pdf_value).strip() == str(zip_value).strip() else "Mismatch"

    row["remarks"] = f"PDF={pdf_value} | ZIP={zip_value}"

    return row





def _clean_meta_text(value: Any) -> Optional[str]:

    if value is None:

        return None

    text = str(value).strip()

    return text or None





def _extract_period_from_fp_value(fp: Any) -> Optional[str]:

    text = _clean_meta_text(fp)

    if not text:

        return None

    if re.match(r"^(0[1-9]|1[0-2])(20\d{2})$", text):

        return text

    match = re.match(r"^(20\d{2})-(0[1-9]|1[0-2])$", text)

    if match:

        year, month = match.groups()

        return f"{month}{year}"

    return None





def _period_from_pdf_metadata(meta: Dict[str, Optional[str]]) -> Optional[str]:

    month_name = _clean_meta_text(meta.get("tax_period"))

    fy = _clean_meta_text(meta.get("financial_year"))

    if not month_name or not fy:

        return None

    month_num = _MONTH_TO_NUM.get(month_name.lower())

    if not month_num:

        return None

    fy_match = re.match(r"^(\d{4})-(\d{2})$", fy)

    if not fy_match:

        return None

    start_year = int(fy_match.group(1))

    end_year = int(f"{str(start_year)[:2]}{fy_match.group(2)}")

    year = end_year if int(month_num) <= 3 else start_year

    return f"{month_num}{year}"





def _metric_from_pdf_row(row: Any) -> Dict[str, Optional[float]]:

    return {

        "count": _round_metric(getattr(row, "records", None)),

        "taxable": _round_metric(getattr(row, "value", None)),

        "igst": _round_metric(getattr(row, "igst", None)),

        "cgst": _round_metric(getattr(row, "cgst", None)),

        "sgst": _round_metric(getattr(row, "sgst", None)),

        "cess": _round_metric(getattr(row, "cess", None)),

    }





def _pdf_row_matches(row: Any, *keywords: str) -> bool:

    description = str(getattr(row, "description", "") or "").lower()

    return all(keyword.lower() in description for keyword in keywords)





def _first_pdf_row(rows: List[Any], *keywords: str) -> Optional[Any]:

    return next((row for row in rows if _pdf_row_matches(row, *keywords)), None)





def _extract_pdf_metrics_from_section_rows(section_rows: Dict[str, List[Any]]) -> Dict[Tuple[str, str], Dict[str, Optional[float]]]:

    out: Dict[Tuple[str, str], Dict[str, Optional[float]]] = {}



    def add(key: Tuple[str, str], row: Optional[Any]) -> None:

        if row is None:

            return

        out[key] = _metric_from_pdf_row(row)



    section_4a = section_rows.get("4A", [])

    section_4b = section_rows.get("4B", [])

    section_5 = section_rows.get("5", [])

    section_6a = section_rows.get("6A", [])

    section_7 = section_rows.get("7", [])

    section_8 = section_rows.get("8", [])

    section_9b = section_rows.get("9B", [])

    section_9c = section_rows.get("9C", [])

    section_10 = section_rows.get("10", [])

    section_11 = section_rows.get("11", [])

    section_12 = section_rows.get("12", [])

    section_13 = section_rows.get("13", [])



    add(("4A", "B2B Regular"), _first_pdf_row(section_4a, "total") or (section_4a[0] if section_4a else None))

    add(("4B", "B2B Reverse Charge"), _first_pdf_row(section_4b, "total") or (section_4b[0] if section_4b else None))

    add(("5", "B2CL"), _first_pdf_row(section_5, "total") or (section_5[0] if section_5 else None))

    add(("6A", "Exports Total"), _first_pdf_row(section_6a, "total") or (section_6a[0] if section_6a else None))

    add(("6A", "EXPWP"), _first_pdf_row(section_6a, "expwp"))

    add(("6A", "EXPWOP"), _first_pdf_row(section_6a, "expwop"))

    add(("7", "B2CS"), _first_pdf_row(section_7, "total") or (section_7[0] if section_7 else None))

    add(("8", "Nil/Exempt/Non-GST Total"), _first_pdf_row(section_8, "total"))

    add(("8", "Nil"), _first_pdf_row(section_8, "nil"))

    add(("8", "Exempted"), _first_pdf_row(section_8, "exempt"))

    add(("8", "Non-GST"), _first_pdf_row(section_8, "non-gst") or _first_pdf_row(section_8, "non gst"))

    add(("9B", "CDNR Total"), _first_pdf_row(section_9b, "cdnr"))

    add(("9B", "CDNUR Total"), _first_pdf_row(section_9b, "cdnur"))

    add(("9C", "CDNRA Total"), _first_pdf_row(section_9c, "cdnra"))

    add(("9D", "CDNURA Total"), _first_pdf_row(section_9c, "cdnura"))

    add(("10", "B2CSA Net Differential"), _first_pdf_row(section_10, "net differential"))

    add(("11A", "AT Total"), _first_pdf_row(section_11, "advances received"))

    add(("11B", "ATADJ Total"), _first_pdf_row(section_11, "adjusted"))

    add(("11A Amendment", "ATA Total"), _first_pdf_row(section_11, "amendment", "advances"))

    add(("11B Amendment", "ATADJA Total"), _first_pdf_row(section_11, "amendment", "adjusted"))

    add(("12", "HSN Total"), _first_pdf_row(section_12, "total") or (section_12[0] if section_12 else None))

    add(("12", "HSN B2B Total"), _first_pdf_row(section_12, "b2b"))

    add(("12", "HSN B2C Total"), _first_pdf_row(section_12, "b2c"))

    add(("13", "Documents Issued Net Issued"), _first_pdf_row(section_13, "net issued"))



    return out





def extract_gstr1_pdf_validation_artifacts(pdf_path: Path) -> GSTR1ValidationArtifacts:

    from Application.processing.parsers import gstr1pdf as parser



    pdf_path = Path(pdf_path)

    parser._assert_valid_pdf(pdf_path)

    meta = parser._extract_meta_from_page1(pdf_path).to_dict()

    ctx = parser._run_table_extraction(pdf_path)

    if ctx.rows_extracted < parser._TABLE_MODE_MIN_ROWS:

        parser._run_regex_fallback(pdf_path, ctx)

    metadata = {

        "gstin": _clean_meta_text(meta.get("gstin")),

        "period": _period_from_pdf_metadata(meta),

        "financial_year": _clean_meta_text(meta.get("financial_year")),

        "tax_period": _clean_meta_text(meta.get("tax_period")),

        "legal_name": _clean_meta_text(meta.get("legal_name")),

        "trade_name": _clean_meta_text(meta.get("trade_name")),

        "arn": _clean_meta_text(meta.get("arn")),

        "arn_date": _clean_meta_text(meta.get("arn_date")),

    }

    return GSTR1ValidationArtifacts(

        metrics=_extract_pdf_metrics_from_section_rows(ctx.section_rows),

        metadata=metadata,

    )





def extract_gstr1_zip_validation_artifacts(payload: dict) -> GSTR1ValidationArtifacts:

    metadata = {

        "gstin": _clean_meta_text(str(payload.get("gstin") or "").upper()),

        "period": _extract_period_from_fp_value(payload.get("fp")),

        "financial_year": _clean_meta_text(payload.get("fy")),

        "json_filename": None,

        "hsn_schema_warning": hsn_structure_warning(payload),

    }

    return GSTR1ValidationArtifacts(

        metrics=_extract_zip_metrics(payload),

        metadata=metadata,

    )





def _extract_count_before_marker(text: str) -> Optional[float]:

    tokens = re.findall(r"[A-Z]*\d+[A-Z\d]*", text.upper())

    for token in reversed(tokens):

        digits = re.sub(r"\D", "", token)

        if digits == "":

            continue

        return float(int(digits))

    return None





def _split_marker_line(line: str, marker: str) -> Tuple[str, str]:

    parts = re.split(marker, line, maxsplit=1, flags=re.IGNORECASE)

    if len(parts) != 2:

        raise ValueError(f"Marker '{marker}' not found")

    return parts[0], parts[1]





def _extract_line_values(

    line: str,

    *,

    marker: str,

    fields: Tuple[str, ...],

    count: bool = True,

) -> Dict[str, Optional[float]]:

    before, after = _split_marker_line(line, marker)

    values = _zero_metrics()

    values.update({name: None for name in _VALIDATION_METRICS})

    if count:

        values["count"] = _extract_count_before_marker(before)

    numbers = [_to_float(v) for v in _SUMMARY_RE.findall(after)]

    for idx, field in enumerate(fields):

        if idx < len(numbers):

            values[field] = _round_metric(numbers[idx])

    return values





def _find_line(lines: List[str], start_pattern: str, line_pattern: str, *, scan_limit: int = 25) -> Optional[str]:

    start_idx = -1

    for idx, line in enumerate(lines):

        if re.search(start_pattern, line, flags=re.IGNORECASE):

            start_idx = idx

            break

    if start_idx < 0:

        return None

    scan_lines = lines[start_idx:start_idx + scan_limit]

    for idx, line in enumerate(scan_lines):

        if re.search(line_pattern, line, flags=re.IGNORECASE):

            return line

        if idx + 1 < len(scan_lines):

            merged = f"{line} {scan_lines[idx + 1]}"

            if re.search(line_pattern, merged, flags=re.IGNORECASE):

                return merged

    return None





def _find_following_value(lines: List[str], start_pattern: str, line_pattern: str, *, scan_limit: int = 12) -> Optional[float]:

    line = _find_line(lines, start_pattern, line_pattern, scan_limit=scan_limit)

    if not line:

        return None

    matches = _SUMMARY_RE.findall(line)

    if not matches:

        return None

    return _round_metric(_to_float(matches[-1]))





def _metrics_from_pdf_lines(lines: List[str]) -> Dict[Tuple[str, str], Dict[str, Optional[float]]]:

    out: Dict[Tuple[str, str], Dict[str, Optional[float]]] = {}



    def add(key: Tuple[str, str], header: str, pattern: str, *, marker: str, fields: Tuple[str, ...], scan_limit: int = 25) -> None:

        line = _find_line(lines, header, pattern, scan_limit=scan_limit)

        if not line:

            return

        try:

            out[key] = _extract_line_values(line, marker=marker, fields=fields)

        except Exception:

            return



    add(("4A", "B2B Regular"), r"\b4A\b.*\bB2B\b.*\bREGULAR\b", r"TOTAL\s+[\w\d]+\s+INVOICE", marker=r"INVOICE", fields=("taxable", "igst", "cgst", "sgst", "cess"))

    add(("4B", "B2B Reverse Charge"), r"\b4B\b.*\bREVERSE\s+CHARGE\b", r"TOTAL\s+[\w\d]+\s+INVOICE", marker=r"INVOICE", fields=("taxable", "igst", "cgst", "sgst", "cess"))

    add(("5", "B2CL"), r"\b5(?:A)?\b.*\bB2CL\b", r"TOTAL\s+[\w\d]+\s+INVOICE", marker=r"INVOICE", fields=("taxable", "igst", "cess"))

    add(("6A", "Exports Total"), r"\b6A\b.*\bEXPORT", r"TOTAL\s+[\w\d]+\s+INVOICE", marker=r"INVOICE", fields=("taxable", "igst", "cess"))

    add(("6A", "EXPWP"), r"\b6A\b.*\bEXPORT", r"-\s*EXPWP\s+[\w\d]+\s+INVOICE", marker=r"INVOICE", fields=("taxable", "igst", "cess"))

    add(("6A", "EXPWOP"), r"\b6A\b.*\bEXPORT", r"-\s*EXPWOP\s+[\w\d]+\s+INVOICE", marker=r"INVOICE", fields=("taxable",))

    add(("7", "B2CS"), r"\b7\s*[-–].*\bB2CS\b", r"TOTAL\s+[\w\d]+\s+NET\s+VALUE", marker=r"NET\s+VALUE", fields=("taxable", "igst", "cgst", "sgst", "cess"))



    nil_total = _find_following_value(lines, r"\b8\b.*\bNIL\s+RATED\b", r"^Total\s+[\d,]+(?:\.\d+)?$", scan_limit=10)

    if nil_total is not None:

        out[("8", "Nil/Exempt/Non-GST Total")] = {

            "count": None,

            "taxable": nil_total,

            "igst": None,

            "cgst": None,

            "sgst": None,

            "cess": None,

        }

    for label in ("Nil", "Exempted", "Non-GST"):

        value = _find_following_value(lines, r"\b8\b.*\bNIL\s+RATED\b", rf"-\s*{re.escape(label)}\s+[\d,]+(?:\.\d+)?", scan_limit=10)

        if value is not None:

            out[("8", label)] = {

                "count": None,

                "taxable": value,

                "igst": None,

                "cgst": None,

                "sgst": None,

                "cess": None,

            }



    add(("9B", "CDNR Total"), r"\b9B\b.*\bCDNR\b", r"TOTAL\s*-\s*NET\s+OFF\s+DEBIT/CREDIT\s+NOTES.*NOTE", marker=r"NOTE", fields=("taxable", "igst", "cgst", "sgst", "cess"), scan_limit=50)

    add(("9B", "CDNUR Total"), r"\b9B\b.*\bCDNUR\b", r"TOTAL\s*-\s*NET\s+OFF\s+DEBIT/CREDIT\s+NOTES.*NOTE", marker=r"NOTE", fields=("taxable", "igst", "cess"), scan_limit=20)

    add(("9C", "CDNRA Total"), r"\b9C\b.*\bCDNRA\b", r"AMENDED\s+AMOUNT\s*-\s*TOTAL\s+[\w\d]+\s+NOTE", marker=r"NOTE", fields=("taxable", "igst", "cgst", "sgst", "cess"), scan_limit=20)

    add(("9D", "CDNURA Total"), r"\b9D\b.*\bCDNURA\b", r"AMENDED\s+AMOUNT\s*-\s*TOTAL\s+[\w\d]+\s+NOTE", marker=r"NOTE", fields=("taxable", "igst", "cess"), scan_limit=20)

    add(("10", "B2CSA Net Differential"), r"\b10\b.*\bB2C\b", r"NET\s+DIFFERENTIAL\s+AMOUNT.*(?:\d[\d,]*\.\d+)", marker=r"ORIGINAL\)", fields=("taxable", "igst", "cgst", "sgst", "cess"), count=False, scan_limit=20)

    add(("11A", "AT Total"), r"\b11A\(1\).*ADVANCES\s+RECEIVED", r"TOTAL\s+[\w\d]+\s+NET\s+VALUE", marker=r"NET\s+VALUE", fields=("taxable", "igst", "cgst", "sgst", "cess"), scan_limit=15)

    add(("11B", "ATADJ Total"), r"\b11B\(1\).*ADJUSTED", r"TOTAL\s+[\w\d]+\s+NET\s+VALUE", marker=r"NET\s+VALUE", fields=("taxable", "igst", "cgst", "sgst", "cess"), scan_limit=15)

    add(("11A Amendment", "ATA Total"), r"\b11A\b.*AMENDMENT\s+TO\s+ADVANCES", r"AMENDED\s+AMOUNT\s*-\s*TOTAL\s+[\w\d]+\s+NET\s+VALUE", marker=r"NET\s+VALUE", fields=("taxable", "igst", "cgst", "sgst", "cess"), scan_limit=15)

    add(("11B Amendment", "ATADJA Total"), r"\b11B\b.*AMENDMENT\s+TO\s+ADVANCES\s+ADJUSTED", r"AMENDED\s+AMOUNT\s*-\s*TOTAL\s+[\w\d]+\s+NET\s+VALUE", marker=r"NET\s+VALUE", fields=("taxable", "igst", "cgst", "sgst", "cess"), scan_limit=15)

    add(("12", "HSN Total"), r"\b12\b.*HSN", r"^Total\s+[\w\d]+\s+NA\s+\d", marker=r"NA", fields=("taxable", "igst", "cgst", "sgst", "cess"), scan_limit=20)

    add(("12", "HSN B2B Total"), r"\b12\b.*HSN", r"^B2B\s+Total\s+[\w\d]+\s+NA\s+\d", marker=r"NA", fields=("taxable", "igst", "cgst", "sgst", "cess"), scan_limit=20)

    add(("12", "HSN B2C Total"), r"\b12\b.*HSN", r"^B2C\s+Total\s+[\w\d]+\s+NA\s+\d", marker=r"NA", fields=("taxable", "igst", "cgst", "sgst", "cess"), scan_limit=20)



    docs_line = _find_line(lines, r"\b13\b.*DOCUMENTS\s+ISSUED", r"NET\s+ISSUED\s+DOCUMENTS\s+[\w\d]+\s+ALL\s+DOCUMENTS", scan_limit=6)

    if docs_line:

        count = _extract_count_before_marker(re.split(r"ALL\s+DOCUMENTS", docs_line, maxsplit=1, flags=re.IGNORECASE)[0])

        out[("13", "Documents Issued Net Issued")] = {

            "count": count,

            "taxable": None,

            "igst": None,

            "cgst": None,

            "sgst": None,

            "cess": None,

        }



    return out





def _sum_tax_fields_from_items(items: Any) -> Dict[str, float]:

    totals = {"taxable": 0.0, "igst": 0.0, "cgst": 0.0, "sgst": 0.0, "cess": 0.0}

    if not isinstance(items, list):

        return totals

    for item in items:

        if not isinstance(item, dict):

            continue

        det = item.get("itm_det", {}) if isinstance(item.get("itm_det"), dict) else {}

        totals["taxable"] += _to_float(det.get("txval", 0))

        totals["igst"] += _to_float(det.get("iamt", 0))

        totals["cgst"] += _to_float(det.get("camt", 0))

        totals["sgst"] += _to_float(det.get("samt", 0))

        totals["cess"] += _to_float(det.get("csamt", 0))

    return totals





def _combine_metrics(*metrics_list: Dict[str, Optional[float]]) -> Dict[str, Optional[float]]:

    out = {name: None for name in _VALIDATION_METRICS}

    for name in _VALIDATION_METRICS:

        numeric_values: List[float] = []

        for metrics in metrics_list:

            value = metrics.get(name)

            if value is not None:

                numeric_values.append(float(value))

        if numeric_values:

            out[name] = _round_metric(sum(numeric_values))

    return out





def _round_metrics(metrics: Dict[str, Optional[float]]) -> Dict[str, Optional[float]]:

    return {name: _round_metric(metrics.get(name)) for name in _VALIDATION_METRICS}





def _extract_zip_metrics(payload: dict) -> Dict[Tuple[str, str], Dict[str, Optional[float]]]:

    out: Dict[Tuple[str, str], Dict[str, Optional[float]]] = {}



    reg = {"count": 0.0, "taxable": 0.0, "igst": 0.0, "cgst": 0.0, "sgst": 0.0, "cess": 0.0}

    rev = {"count": 0.0, "taxable": 0.0, "igst": 0.0, "cgst": 0.0, "sgst": 0.0, "cess": 0.0}

    for recipient in payload.get("b2b", []):

        if not isinstance(recipient, dict):

            continue

        for inv in recipient.get("inv", []):

            if not isinstance(inv, dict):

                continue

            target = rev if str(inv.get("rchrg", "")).strip().upper() == "Y" else reg

            target["count"] += 1.0

            totals = _sum_tax_fields_from_items(inv.get("itms", []))

            if totals["taxable"] == 0.0 and not inv.get("itms"):

                totals = {

                    "taxable": _to_float(inv.get("txval", 0)),

                    "igst": _to_float(inv.get("iamt", 0)),

                    "cgst": _to_float(inv.get("camt", 0)),

                    "sgst": _to_float(inv.get("samt", 0)),

                    "cess": _to_float(inv.get("csamt", 0)),

                }

            for key in ("taxable", "igst", "cgst", "sgst", "cess"):

                target[key] += totals[key]

    out[("4A", "B2B Regular")] = _round_metrics(reg)

    out[("4B", "B2B Reverse Charge")] = _round_metrics(rev)



    b2cl = {"count": 0.0, "taxable": 0.0, "igst": 0.0, "cgst": 0.0, "sgst": 0.0, "cess": 0.0}

    for group in payload.get("b2cl", []):

        if not isinstance(group, dict):

            continue

        for inv in group.get("inv", []):

            if not isinstance(inv, dict):

                continue

            b2cl["count"] += 1.0

            totals = _sum_tax_fields_from_items(inv.get("itms", []))

            for key in ("taxable", "igst", "cgst", "sgst", "cess"):

                b2cl[key] += totals[key]

    out[("5", "B2CL")] = _round_metrics(b2cl)



    exp_total = _zero_metrics()

    exp_total["count"] = 0.0

    expwp = _zero_metrics()

    expwp["count"] = 0.0

    expwop = _zero_metrics()

    expwop["count"] = 0.0

    for group in payload.get("exp", []):

        if not isinstance(group, dict):

            continue

        exp_typ = str(group.get("exp_typ", "")).strip().upper()

        target = expwp if exp_typ == "WPAY" else expwop if exp_typ == "WOPAY" else None

        for inv in group.get("inv", []):

            if not isinstance(inv, dict):

                continue

            exp_total["count"] = _to_float(exp_total.get("count")) + 1.0

            totals = _sum_tax_fields_from_items(inv.get("itms", []))

            if totals["taxable"] == 0.0 and not inv.get("itms"):

                totals = {

                    "taxable": _to_float(inv.get("txval", 0)),

                    "igst": _to_float(inv.get("iamt", 0)),

                    "cgst": 0.0,

                    "sgst": 0.0,

                    "cess": _to_float(inv.get("csamt", 0)),

                }

            for key in ("taxable", "igst", "cgst", "sgst", "cess"):

                exp_total[key] = _to_float(exp_total.get(key)) + totals[key]

                if target is not None:

                    target[key] = _to_float(target.get(key)) + totals[key]

            if target is not None:

                target["count"] = _to_float(target.get("count")) + 1.0

    out[("6A", "Exports Total")] = _round_metrics(exp_total)

    out[("6A", "EXPWP")] = _round_metrics(expwp)

    out[("6A", "EXPWOP")] = _round_metrics(expwop)



    b2cs = {"count": 0.0, "taxable": 0.0, "igst": 0.0, "cgst": 0.0, "sgst": 0.0, "cess": 0.0}

    for entry in payload.get("b2cs", []):

        if not isinstance(entry, dict):

            continue

        b2cs["count"] += 1.0

        b2cs["taxable"] += _to_float(entry.get("txval", 0))

        b2cs["igst"] += _to_float(entry.get("iamt", 0))

        b2cs["cgst"] += _to_float(entry.get("camt", 0))

        b2cs["sgst"] += _to_float(entry.get("samt", 0))

        b2cs["cess"] += _to_float(entry.get("csamt", 0))

    out[("7", "B2CS")] = _round_metrics(b2cs)



    nil_total = {"count": None, "taxable": 0.0, "igst": None, "cgst": None, "sgst": None, "cess": None}

    nil_nil = {"count": None, "taxable": 0.0, "igst": None, "cgst": None, "sgst": None, "cess": None}

    nil_ex = {"count": None, "taxable": 0.0, "igst": None, "cgst": None, "sgst": None, "cess": None}

    nil_ng = {"count": None, "taxable": 0.0, "igst": None, "cgst": None, "sgst": None, "cess": None}

    nil_obj = payload.get("nil", {})

    if isinstance(nil_obj, dict):

        for inv in nil_obj.get("inv", []):

            if not isinstance(inv, dict):

                continue

            nil_amt = _to_float(inv.get("nil_amt", 0))

            expt_amt = _to_float(inv.get("expt_amt", 0))

            ngsup_amt = _to_float(inv.get("ngsup_amt", 0))

            nil_nil["taxable"] = _to_float(nil_nil["taxable"]) + nil_amt

            nil_ex["taxable"] = _to_float(nil_ex["taxable"]) + expt_amt

            nil_ng["taxable"] = _to_float(nil_ng["taxable"]) + ngsup_amt

            nil_total["taxable"] = _to_float(nil_total["taxable"]) + nil_amt + expt_amt + ngsup_amt

    out[("8", "Nil/Exempt/Non-GST Total")] = _round_metrics(nil_total)

    out[("8", "Nil")] = _round_metrics(nil_nil)

    out[("8", "Exempted")] = _round_metrics(nil_ex)

    out[("8", "Non-GST")] = _round_metrics(nil_ng)



    def note_metrics(section_data: Any) -> Dict[str, Optional[float]]:

        metrics = {"count": 0.0, "taxable": 0.0, "igst": 0.0, "cgst": 0.0, "sgst": 0.0, "cess": 0.0}

        if not isinstance(section_data, list):

            return metrics

        for outer in section_data:

            if not isinstance(outer, dict):

                continue

            notes = outer.get("nt") if isinstance(outer.get("nt"), list) else [outer]

            for note in notes:

                if not isinstance(note, dict):

                    continue

                metrics["count"] += 1.0

                totals = _sum_tax_fields_from_items(note.get("itms", []))

                if totals["taxable"] == 0.0 and not note.get("itms"):

                    totals = {

                        "taxable": abs(_to_float(note.get("txval", 0))),

                        "igst": abs(_to_float(note.get("iamt", 0))),

                        "cgst": abs(_to_float(note.get("camt", 0))),

                        "sgst": abs(_to_float(note.get("samt", 0))),

                        "cess": abs(_to_float(note.get("csamt", 0))),

                    }

                for key in ("taxable", "igst", "cgst", "sgst", "cess"):

                    metrics[key] += abs(totals[key])

        return metrics



    out[("9B", "CDNR Total")] = _round_metrics(note_metrics(payload.get("cdnr", [])))

    out[("9B", "CDNUR Total")] = _round_metrics(note_metrics(payload.get("cdnur", [])))

    out[("9C", "CDNRA Total")] = _round_metrics(note_metrics(payload.get("cdnra", [])))

    out[("9D", "CDNURA Total")] = _round_metrics(note_metrics(payload.get("cdnura", [])))



    def simple_entry_metrics(section_data: Any, taxable_field: str = "txval") -> Dict[str, Optional[float]]:

        metrics = {"count": 0.0, "taxable": 0.0, "igst": 0.0, "cgst": 0.0, "sgst": 0.0, "cess": 0.0}

        if not isinstance(section_data, list):

            return metrics

        for entry in section_data:

            if not isinstance(entry, dict):

                continue

            metrics["count"] += 1.0

            metrics["taxable"] += _to_float(entry.get(taxable_field, 0))

            metrics["igst"] += _to_float(entry.get("iamt", 0))

            metrics["cgst"] += _to_float(entry.get("camt", 0))

            metrics["sgst"] += _to_float(entry.get("samt", 0))

            metrics["cess"] += _to_float(entry.get("csamt", 0))

        return metrics



    out[("10", "B2CSA Net Differential")] = _round_metrics(simple_entry_metrics(payload.get("b2csa", [])))

    out[("11A", "AT Total")] = _round_metrics(simple_entry_metrics(payload.get("at", []), taxable_field="ad_amt"))

    out[("11B", "ATADJ Total")] = _round_metrics(simple_entry_metrics(payload.get("atadj", []), taxable_field="ad_amt"))

    out[("11A Amendment", "ATA Total")] = _round_metrics(simple_entry_metrics(payload.get("ata", []), taxable_field="ad_amt"))

    out[("11B Amendment", "ATADJA Total")] = _round_metrics(simple_entry_metrics(payload.get("atadja", []), taxable_field="ad_amt"))



    def hsn_metrics(entries: Any) -> Dict[str, Optional[float]]:

        metrics = {"count": 0.0, "taxable": 0.0, "igst": 0.0, "cgst": 0.0, "sgst": 0.0, "cess": 0.0}

        if not isinstance(entries, list):

            return metrics

        for entry in entries:

            if not isinstance(entry, dict):

                continue

            metrics["count"] += 1.0

            metrics["taxable"] += _to_float(entry.get("txval", 0))

            metrics["igst"] += _to_float(entry.get("iamt", 0))

            metrics["cgst"] += _to_float(entry.get("camt", 0))

            metrics["sgst"] += _to_float(entry.get("samt", 0))

            metrics["cess"] += _to_float(entry.get("csamt", 0))

        return metrics



    tagged_hsn = hsn_entries(payload)
    if tagged_hsn and tagged_hsn[0][0] == "Combined":

        out[("12", "HSN Total")] = _round_metrics(hsn_metrics([entry for _, entry in tagged_hsn]))

    else:

        hsn_b2b = [entry for hsn_type, entry in tagged_hsn if hsn_type == "B2B"]

        hsn_b2c = [entry for hsn_type, entry in tagged_hsn if hsn_type == "B2C"]

        out[("12", "HSN B2B Total")] = _round_metrics(hsn_metrics(hsn_b2b))

        out[("12", "HSN B2C Total")] = _round_metrics(hsn_metrics(hsn_b2c))

        out[("12", "HSN Total")] = _combine_metrics(out[("12", "HSN B2B Total")], out[("12", "HSN B2C Total")])



    docs_total = {"count": 0.0, "taxable": None, "igst": None, "cgst": None, "sgst": None, "cess": None}

    docs_obj = payload.get("doc_issue", {})

    if isinstance(docs_obj, dict):

        for doc in docs_obj.get("doc_det", []):

            if not isinstance(doc, dict):

                continue

            for entry in doc.get("docs", []):

                if not isinstance(entry, dict):

                    continue

                docs_total["count"] = _to_float(docs_total["count"]) + _to_float(entry.get("net_issue", 0))

    out[("13", "Documents Issued Net Issued")] = _round_metrics(docs_total)



    return out





def extract_gstr1_pdf_validation_metadata(pdf_path: Path) -> Dict[str, Optional[str]]:

    return extract_gstr1_pdf_validation_artifacts(pdf_path).metadata





def extract_gstr1_zip_validation_metadata(payload: dict) -> Dict[str, Optional[str]]:

    return extract_gstr1_zip_validation_artifacts(payload).metadata





def extract_gstr1_pdf_validation_metrics(pdf_path: Path) -> Dict[Tuple[str, str], Dict[str, Optional[float]]]:

    return extract_gstr1_pdf_validation_artifacts(pdf_path).metrics





def extract_gstr1_zip_validation_metrics(payload: dict) -> Dict[Tuple[str, str], Dict[str, Optional[float]]]:

    return extract_gstr1_zip_validation_artifacts(payload).metrics

