"""Parser for filed GSTR-3B PDFs.

The parser reads the filed return PDF tables and maps them into the same
GSTR3BRecord dataclass used by the JSON parser/exporter.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
import io
from Application.processing.source_files.read_files import read_source_bytes
from pathlib import Path
from typing import Optional

from Application.processing.parsers.gstr3bjson_full import GSTR3BRecord
from Application.processing.parsers.pdf_watermark import get_clean_pdf_snapshot


_MONTHS = {
    "january": "01", "february": "02", "march": "03", "april": "04",
    "may": "05", "june": "06", "july": "07", "august": "08",
    "september": "09", "october": "10", "november": "11", "december": "12",
}
_MONTH_LABELS = {
    "01": "Jan", "02": "Feb", "03": "Mar", "04": "Apr",
    "05": "May", "06": "Jun", "07": "Jul", "08": "Aug",
    "09": "Sep", "10": "Oct", "11": "Nov", "12": "Dec",
}
_MONEY_RE = re.compile(r"-?\d+(?:,\d{3})*(?:\.\d+)?")
_FY_RE = re.compile(r"\d{4}\s*-\s*\d{2}")
_GSTIN_RE = re.compile(r"\d{2}[A-Z]{5}\d{4}[A-Z][A-Z0-9]Z[A-Z0-9]")


@dataclass(frozen=True)
class FiledGSTR3BPDF:
    record: GSTR3BRecord
    legal_name: str = ""
    trade_name: str = ""
    arn: str = ""
    arn_date: str = ""
    source_pdf: Path | None = None
    clean_pdf: Path | None = None
    all_other_itc: tuple[float, ...] | None = None


def _norm(value: object) -> str:
    return re.sub(r"\s+", " ", str(value or "").replace("\n", " ")).strip().lower()


def _money(value: object) -> float:
    text = str(value or "").replace(",", "")
    if not text.strip() or text.strip() == "-":
        return 0.0
    matches = _MONEY_RE.findall(text)
    if not matches:
        return 0.0
    try:
        return float(matches[-1])
    except ValueError:
        return 0.0


def _row(tables: list[list[list[object]]], needle: str) -> Optional[list[object]]:
    lowered = needle.lower()
    for table in tables:
        for row in table:
            if row and lowered in _norm(row[0]):
                return row
    return None


def _set4(rec: GSTR3BRecord, prefix: str, row: Optional[list[object]]) -> None:
    if not row:
        return
    vals = [_money(v) for v in (row + [None] * 5)[1:5]]
    for head, value in zip(("igst", "cgst", "sgst", "cess"), vals):
        setattr(rec, f"{prefix}_{head}", value)


def _verified_itc_amounts(row: Optional[list[object]]) -> tuple[float, ...] | None:
    if not row or len(row) < 5:
        return None
    from .numeric import verified_amount

    amounts = tuple(amount for value in row[1:5] if (amount := verified_amount(value)) is not None)
    return amounts if len(amounts) == 4 else None


def _period_code(month_name: str, fy_label: str) -> str:
    mm = _MONTHS.get(month_name.strip().lower(), "")
    if not mm:
        return ""
    match = re.search(r"(\d{4})\s*-\s*(\d{2})", fy_label or "")
    if not match:
        return ""
    year = match.group(1) if int(mm) >= 4 else f"20{match.group(2)}"
    return f"{mm}{year}"


def _header_metadata(tables: list[list[list[object]]]) -> tuple[str, str, str, str, str, str, str]:
    """Extract only valid GSTR-3B header values, not similarly named table columns."""
    year = period_name = gstin = legal_name = trade_name = arn = arn_date = ""
    for table in tables:
        for values in table:
            if len(values) < 2:
                continue
            key = _norm(values[0])
            value = str(values[1] or "").strip()
            if key == "year" and not year and _FY_RE.fullmatch(value):
                year = value
            elif key == "period" and not period_name and value.lower() in _MONTHS:
                period_name = value
            elif key == "gstin of the supplier" and not gstin and _GSTIN_RE.fullmatch(value.upper()):
                gstin = value.upper()
            elif "legal name" in key:
                legal_name = value
            elif "trade name" in key:
                trade_name = value
            elif key == "2(c). arn":
                arn = value
            elif key == "2(d). date of arn":
                arn_date = value
    return year, period_name, gstin, legal_name, trade_name, arn, arn_date


def _tables_from_pdf(pdf_path: Path) -> list[list[list[object]]]:
    try:
        import pdfplumber  # type: ignore
    except ImportError as exc:
        raise RuntimeError("pdfplumber is required for GSTR3B PDF parsing") from exc

    tables: list[list[list[object]]] = []
    with pdfplumber.open(io.BytesIO(read_source_bytes(pdf_path))) as pdf:
        for page in pdf.pages:
            tables.extend(page.extract_tables() or [])
    return tables


def parse_filed_gstr3b_pdf(pdf_path: Path) -> FiledGSTR3BPDF:
    source_pdf = Path(pdf_path)
    clean_pdf, cleaned_bytes = get_clean_pdf_snapshot(source_pdf)
    from Application.processing.source_files.read_files import source_bytes
    with source_bytes(clean_pdf, cleaned_bytes):
        tables = _tables_from_pdf(clean_pdf)

    year, period_name, gstin, legal_name, trade_name, arn, arn_date = _header_metadata(tables)
    period = _period_code(period_name, year)
    if not gstin or not period:
        raise ValueError("Filed GSTR-3B PDF header is missing a valid GSTIN or return period")
    label = f"{_MONTH_LABELS[period[:2]]}-{period[2:]}"
    rec = GSTR3BRecord(period_code=period, period_label=label, gstin=gstin, filing_status="FILED")

    for needle, prefix in [
        ("outward taxable supplies (other than zero", "t31a"),
        ("outward taxable supplies (zero rated)", "t31b"),
        ("other outward supplies", "t31c"),
        ("inward supplies (liable to reverse charge)", "t31d"),
        ("non-gst outward", "t31e"),
    ]:
        values = _row(tables, needle)
        if not values:
            continue
        nums = [_money(v) for v in (values + [None] * 6)[1:6]]
        if prefix == "t31a":
            rec.t31a_txval, rec.t31a_igst, rec.t31a_cgst, rec.t31a_sgst, rec.t31a_cess = nums
        elif prefix == "t31b":
            rec.t31b_txval, rec.t31b_igst, _, _, rec.t31b_cess = nums
        elif prefix == "t31c":
            rec.t31c_txval = nums[0]
        elif prefix == "t31d":
            rec.t31d_txval, rec.t31d_igst, rec.t31d_cgst, rec.t31d_sgst, rec.t31d_cess = nums
        elif prefix == "t31e":
            rec.t31e_txval = nums[0]

    eco = _row(tables, "taxable supplies on which electronic commerce operator pays")
    if eco:
        rec.t311i_txval, rec.t311i_igst, rec.t311i_cgst, rec.t311i_sgst, rec.t311i_cess = [
            _money(v) for v in (eco + [None] * 6)[1:6]
        ]
    eco_reg = _row(tables, "taxable supplies made by registered person through electronic commerce")
    if eco_reg:
        rec.t311ii_txval = _money((eco_reg + [None])[1])

    for needle, tx_attr, igst_attr in [
        ("unregistered persons", "t32_unreg_txval", "t32_unreg_igst"),
        ("composition taxable", "t32_comp_txval", "t32_comp_igst"),
        ("uin holders", "t32_uin_txval", "t32_uin_igst"),
    ]:
        values = _row(tables, needle)
        if values:
            setattr(rec, tx_attr, _money((values + [None] * 3)[1]))
            setattr(rec, igst_attr, _money((values + [None] * 3)[2]))

    for needle, prefix in [
        ("import of goods", "t4a1"),
        ("import of services", "t4a2"),
        ("inward supplies liable to reverse charge (other than 1 & 2 above)", "t4a3"),
        ("inward supplies from isd", "t4a4"),
        ("as per rules 38,42", "t4b1"),
        ("(2) others", "t4b2"),
        ("net itc available", "t4c"),
        ("itc reclaimed", "t4d1"),
        ("ineligible itc under section 16(4)", "t4d2"),
    ]:
        _set4(rec, prefix, _row(tables, needle))
    all_other_itc = _row(tables, "all other itc")
    _set4(rec, "t4a5", all_other_itc)
    for head in ("igst", "cgst", "sgst", "cess"):
        setattr(rec, f"t4a_tot_{head}", sum(getattr(rec, f"t4a{i}_{head}") for i in range(1, 6)))
        setattr(rec, f"t4b_tot_{head}", getattr(rec, f"t4b1_{head}") + getattr(rec, f"t4b2_{head}"))

    inward = _row(tables, "from a supplier under composition scheme")
    if inward:
        rec.t5_exempt_inter = _money((inward + [None] * 3)[1])
        rec.t5_exempt_intra = _money((inward + [None] * 3)[2])
    nongst = _row(tables, "non gst supply")
    if nongst:
        rec.t5_nongst_inter = _money((nongst + [None] * 3)[1])
        rec.t5_nongst_intra = _money((nongst + [None] * 3)[2])
    intr = _row(tables, "interest paid")
    if intr:
        rec.t51_intr_igst, rec.t51_intr_cgst, rec.t51_intr_sgst, rec.t51_intr_cess = [
            _money(v) for v in (intr + [None] * 5)[1:5]
        ]
    late = _row(tables, "late fee")
    if late:
        rec.t51_ltfee_cgst = _money((late + [None] * 5)[2])
        rec.t51_ltfee_sgst = _money((late + [None] * 5)[3])

    _parse_payment_table(rec, tables)
    return FiledGSTR3BPDF(rec, legal_name, trade_name, arn, arn_date, source_pdf, clean_pdf,
                         _verified_itc_amounts(all_other_itc))


def _parse_payment_table(rec: GSTR3BRecord, tables: list[list[list[object]]]) -> None:
    for table in tables:
        if not table or len(table[0]) < 9 or "tax paid through itc" not in _norm(table[0]):
            continue
        section = "a"
        for values in table:
            label = _norm(values[0])
            if "reverse charge and supplies" in label:
                section = "b"
                continue
            if label.startswith("(a)"):
                section = "a"
                continue
            tax = {
                "integrated tax": "igst",
                "central tax": "cgst",
                "state/ut tax": "sgst",
                "cess": "cess",
            }.get(label)
            if not tax:
                continue
            nums = [_money(v) for v in (values + [None] * 11)[1:11]]
            setattr(rec, f"t61{section}_{tax}_payable", nums[0])
            setattr(rec, f"t61{section}_{tax}_negliab", nums[1])
            if section == "a":
                setattr(rec, f"t61a_{tax}_by_igst", nums[3])
                if tax in {"igst", "cgst"}:
                    setattr(rec, f"t61a_{tax}_by_cgst", nums[4])
                if tax in {"igst", "sgst"}:
                    setattr(rec, f"t61a_{tax}_by_sgst", nums[5])
                if tax == "cess":
                    rec.t61a_cess_by_cess = nums[6]
            setattr(rec, f"t61{section}_{tax}_cash", nums[7])
            if tax != "cess":
                setattr(rec, f"t61{section}_{tax}_intr", nums[8])
            if section == "a" and tax in {"cgst", "sgst"}:
                setattr(rec, f"t61a_{tax}_ltfee", nums[9])
