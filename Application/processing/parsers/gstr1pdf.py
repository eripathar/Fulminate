from __future__ import annotations

import re
from dataclasses import dataclass, field
import io
from Application.processing.source_files.read_files import read_source_bytes
from pathlib import Path
from typing import Dict, List, Optional, Tuple

try:
    from .exceptions import InvalidPDFError
except ImportError:
    class InvalidPDFError(Exception):  # type: ignore[no-redef]
        def __init__(self, message: str, path: str = ""):
            super().__init__(message)
            self.path = path


_WATERMARK_SIZE_THRESHOLD = 50.0
_TABLE_MODE_MIN_ROWS = 1
_DASH_CHARS = "-\u2013\u2014"
_TABLE_SETTINGS: Dict = {
    "vertical_strategy": "lines",
    "horizontal_strategy": "lines",
    "snap_tolerance": 3,
    "join_tolerance": 3,
    "edge_min_length": 10,
    "min_words_vertical": 1,
    "min_words_horizontal": 1,
}
_COL_DESCRIPTION = 0
_COL_RECORDS = 1
_COL_DOC_TYPE = 2
_COL_VALUE = 3
_COL_IGST = 4
_COL_CGST = 5
_COL_SGST = 6
_COL_CESS = 7
_ALL_SECTIONS = [
    "4A", "4B", "5", "6A", "6B", "6C", "7", "8", "9A", "9B", "9C",
    "10", "11", "12", "13", "14", "15", "total_liability",
]
_SECTION_PREFIX_MAP = {
    "4A": "4A", "4B": "4B", "5": "5", "6A": "6A", "6B": "6B", "6C": "6C",
    "7": "7", "8": "8", "9A": "9A", "9B": "9B", "9C": "9C", "10": "10",
    "11": "11", "12": "12", "13": "13", "14": "14", "15": "15",
}
_WM_PREFIX = re.compile(r"^[LANIF]\n")
_WM_SUFFIX = re.compile(r"\n[LANIF]$")
_MONTHS = {
    "January", "February", "March", "April", "May", "June",
    "July", "August", "September", "October", "November", "December",
}
_GSTIN_RE = re.compile(r"^\d{2}[A-Z]{5}\d{4}[A-Z]\d[Z][A-Z0-9]$")
_ARN_RE = re.compile(r"^AA\d{13}$")
_DATE_RE = re.compile(r"^\d{2}/\d{2}/\d{4}$")
_FY_RE = re.compile(r"^\d{4}-\d{2}$")


@dataclass
class _TaxRow:
    description: str
    records: Optional[int]
    doc_type: Optional[str]
    value: Optional[float]
    igst: Optional[float]
    cgst: Optional[float]
    sgst: Optional[float]
    cess: Optional[float]


@dataclass
class _ParseContext:
    current_section: Optional[str] = None
    parse_mode: str = "table"
    warnings: List[str] = field(default_factory=list)
    rows_extracted: int = 0
    section_rows: Dict[str, List[_TaxRow]] = field(default_factory=dict)

    def warn(self, msg: str) -> None:
        self.warnings.append(msg)

    def add_row(self, section: str, row: _TaxRow) -> None:
        self.section_rows.setdefault(section, []).append(row)
        self.rows_extracted += 1


@dataclass
class _GSTRMeta:
    gstin: Optional[str] = None
    legal_name: Optional[str] = None
    trade_name: Optional[str] = None
    arn: Optional[str] = None
    arn_date: Optional[str] = None
    financial_year: Optional[str] = None
    tax_period: Optional[str] = None

    def to_dict(self) -> Dict:
        return {
            "gstin": self.gstin,
            "legal_name": self.legal_name,
            "trade_name": self.trade_name,
            "arn": self.arn,
            "arn_date": self.arn_date,
            "financial_year": self.financial_year,
            "tax_period": self.tax_period,
        }


def _clean_cell(raw) -> str:
    if raw is None:
        return ""
    val = str(raw).strip()
    val = _WM_PREFIX.sub("", val)
    val = _WM_SUFFIX.sub("", val)
    return val.replace("\n", " ").strip()


def _to_float(val: str) -> Optional[float]:
    v = val.strip().replace(",", "")
    if not v:
        return None
    try:
        return float(v)
    except ValueError:
        return None


def _to_int(val: str) -> Optional[int]:
    n = _to_float(val)
    return int(n) if n is not None else None


def _cell_float(raw) -> Optional[float]:
    return _to_float(_clean_cell(raw))


def _cell_int(raw) -> Optional[int]:
    return _to_int(_clean_cell(raw))


def _is_watermark_char(char: Dict) -> bool:
    return float(char.get("size", 0)) >= _WATERMARK_SIZE_THRESHOLD


def _clean_page(page):  # type: ignore[no-untyped-def]
    return page.filter(
        lambda obj: not (
            obj.get("object_type") == "char" and _is_watermark_char(obj)
        )
    )


def _assert_valid_pdf(pdf_path: Path) -> None:
    try:
        header = read_source_bytes(pdf_path)[:16]
    except Exception as exc:
        raise InvalidPDFError(f"Cannot read file: {exc}", path=str(pdf_path)) from exc
    if not header.startswith(b"%PDF"):
        raise InvalidPDFError("File is not a valid PDF", path=str(pdf_path))


def _extract_full_text(pdf_path: Path) -> str:
    try:
        import pdfplumber  # type: ignore
    except ImportError as exc:
        raise ImportError(
            "pdfplumber is required. Install with: pip install pdfplumber"
        ) from exc

    chunks: List[str] = []
    try:
        with pdfplumber.open(io.BytesIO(read_source_bytes(pdf_path))) as pdf:
            for page in pdf.pages:
                try:
                    txt = page.extract_text() or ""
                except Exception:
                    txt = ""
                if txt:
                    chunks.append(txt)
    except Exception as exc:
        raise InvalidPDFError(f"Error parsing PDF: {exc}", path=str(pdf_path)) from exc
    return "\n".join(chunks)


def _classify_section(description: str) -> Optional[str]:
    d = description.strip()
    if re.match(r"Total Liability", d, re.IGNORECASE):
        return "total_liability"
    for prefix in sorted(_SECTION_PREFIX_MAP, key=len, reverse=True):
        if re.match(rf"{re.escape(prefix)}[\s{re.escape(_DASH_CHARS)}]", d) or d.startswith(prefix + " "):
            return _SECTION_PREFIX_MAP[prefix]
    return None


def _parse_table_row(row: List) -> Tuple[Optional[str], Optional[_TaxRow]]:
    if not row or all(c is None or _clean_cell(c) == "" for c in row):
        return None, None
    cleaned = [_clean_cell(c) for c in row]
    if cleaned[_COL_DESCRIPTION] in ("Description", "description"):
        return None, None
    if all(v == "" for v in cleaned[1:]):
        return _classify_section(cleaned[_COL_DESCRIPTION]), None
    return None, _TaxRow(
        description=cleaned[_COL_DESCRIPTION],
        records=_cell_int(cleaned[_COL_RECORDS]) if _COL_RECORDS < len(cleaned) else None,
        doc_type=_clean_cell(cleaned[_COL_DOC_TYPE]) if _COL_DOC_TYPE < len(cleaned) else None,
        value=_cell_float(cleaned[_COL_VALUE]) if _COL_VALUE < len(cleaned) else None,
        igst=_cell_float(cleaned[_COL_IGST]) if _COL_IGST < len(cleaned) else None,
        cgst=_cell_float(cleaned[_COL_CGST]) if _COL_CGST < len(cleaned) else None,
        sgst=_cell_float(cleaned[_COL_SGST]) if _COL_SGST < len(cleaned) else None,
        cess=_cell_float(cleaned[_COL_CESS]) if _COL_CESS < len(cleaned) else None,
    )


def _run_table_extraction(pdf_path: Path) -> _ParseContext:
    try:
        import pdfplumber  # type: ignore
    except ImportError as exc:
        raise ImportError(
            "pdfplumber is required. Install with: pip install pdfplumber"
        ) from exc

    ctx = _ParseContext(parse_mode="table")
    try:
        with pdfplumber.open(io.BytesIO(read_source_bytes(pdf_path))) as pdf:
            for page in pdf.pages:
                clean = _clean_page(page)
                try:
                    tables = clean.extract_tables(_TABLE_SETTINGS) or []
                except Exception as e:
                    ctx.warn(f"Table extraction failed on page: {e}")
                    tables = []
                for table in tables:
                    for row in table:
                        sec_key, row_obj = _parse_table_row(row)
                        if sec_key is not None:
                            ctx.current_section = sec_key
                            continue
                        if row_obj is None:
                            continue
                        if "Total Liability" in row_obj.description:
                            ctx.add_row("total_liability", row_obj)
                            continue
                        if ctx.current_section is not None:
                            ctx.add_row(ctx.current_section, row_obj)
    except Exception as exc:
        raise InvalidPDFError(f"Error parsing PDF: {exc}", path=str(pdf_path)) from exc
    return ctx


def _extract_meta_from_page1(pdf_path: Path) -> _GSTRMeta:
    try:
        import pdfplumber  # type: ignore
    except ImportError as exc:
        raise ImportError(
            "pdfplumber is required. Install with: pip install pdfplumber"
        ) from exc

    meta = _GSTRMeta()
    try:
        with pdfplumber.open(io.BytesIO(read_source_bytes(pdf_path))) as pdf:
            clean = _clean_page(pdf.pages[0])
            tables = clean.extract_tables(_TABLE_SETTINGS) or []
            for table in tables:
                for row in table:
                    if not row:
                        continue
                    cells = [_clean_cell(c) for c in row]
                    flat = " ".join(cells)
                    if meta.financial_year is None:
                        fy = next((c for c in cells if _FY_RE.match(c)), None)
                        if fy:
                            meta.financial_year = fy
                    if meta.tax_period is None:
                        month = next((c for c in cells if c in _MONTHS), None)
                        if month:
                            meta.tax_period = month
                    if meta.gstin is None:
                        gstin = next((c for c in cells if _GSTIN_RE.match(c)), None)
                        if gstin:
                            meta.gstin = gstin
                    if meta.legal_name is None and "legal name" in flat.lower():
                        idx = next((i for i, c in enumerate(cells) if "legal name" in c.lower()), None)
                        if idx is not None and idx + 1 < len(cells) and cells[idx + 1]:
                            meta.legal_name = cells[idx + 1]
                    if meta.trade_name is None and "trade name" in flat.lower():
                        idx = next((i for i, c in enumerate(cells) if "trade name" in c.lower()), None)
                        if idx is not None and idx + 1 < len(cells) and cells[idx + 1]:
                            meta.trade_name = cells[idx + 1]
                    if meta.arn is None:
                        arn = next((c for c in cells if _ARN_RE.match(c)), None)
                        if arn:
                            meta.arn = arn
                    if meta.arn_date is None and "arn date" in flat.lower():
                        date = next((c for c in cells if _DATE_RE.match(c)), None)
                        if date:
                            meta.arn_date = date
    except Exception:
        pass
    return meta


def _to_float_str(value: str) -> float:
    cleaned = value.replace(",", "").replace(" ", "").strip()
    try:
        return float(cleaned) if cleaned else 0.0
    except ValueError:
        return 0.0


def _re_amount_after_keyword(line: str, keyword: str) -> Optional[float]:
    norm = re.sub(r"(?<=\d)\s+(?=[\d,])", "", line)
    # Some callers pass escaped punctuation tokens like `charge\)`.
    literal_keyword = re.sub(r"\\(?=\W)", "", keyword)
    pat = re.compile(
        rf"(?<!\w){re.escape(literal_keyword)}(?!\w)\s*([+-]?(?:\d[\d,]*)(?:\.\d+)?)",
        re.IGNORECASE,
    )
    m = pat.search(norm)
    return _to_float_str(m.group(1)) if m else None


def _re_invoice_taxable(line: str) -> Optional[float]:
    m = re.search(r"TOTAL\s+\d+\s+INVOICE\s+([\d,]+(?:\.\d+)?)", line, re.IGNORECASE)
    return _to_float_str(m.group(1)) if m else None


def _re_find_section_value(
    lines: List[str],
    start_pat: str,
    parser,
    target_pats: Optional[List[str]] = None,
    scan_limit: int = 30,
) -> Optional[float]:
    start = next((i for i, ln in enumerate(lines) if re.search(start_pat, ln, re.IGNORECASE)), -1)
    if start < 0:
        return None
    window = lines[start : start + scan_limit]
    for i, line in enumerate(window):
        upper = line.upper()
        if "IP ADDRESS" in upper or upper.strip() in ("FINAL", ""):
            continue
        if target_pats and not any(re.search(p, line, re.IGNORECASE) for p in target_pats):
            continue
        val = parser(line)
        if val is not None:
            return val
        if i + 1 < len(window):
            val = parser(f"{line} {window[i + 1]}")
            if val is not None:
                return val
    return None


def _extract_text_lines(pdf_path: Path) -> List[str]:
    return [ln.strip() for ln in _extract_full_text(pdf_path).splitlines() if ln.strip()]


def _run_regex_fallback(pdf_path: Path, ctx: _ParseContext) -> None:
    ctx.parse_mode = "regex_fallback"
    ctx.warn(
        "Table extraction yielded no data rows - falling back to regex mode. "
        "Results have lower confidence."
    )
    try:
        lines = _extract_text_lines(pdf_path)
    except Exception as e:
        ctx.warn(f"Regex fallback text extraction failed: {e}")
        return

    def _add(section: str, value: Optional[float], label: str) -> None:
        if value is None:
            ctx.warn(f"Regex fallback: could not extract {label}")
            return
        ctx.add_row(section, _TaxRow(label, None, None, value, None, None, None, None))

    dash_re = re.escape(_DASH_CHARS)
    _add("4A", _re_find_section_value(lines, r"\b4A\b.*\bB2B\b.*\bREGULAR\b", _re_invoice_taxable, [r"TOTAL\s+\d+\s+INVOICE"]), "B2B Total")
    _add("5", _re_find_section_value(lines, rf"\b5\s*[{dash_re}].*\bB2CL\b", _re_invoice_taxable, [r"TOTAL\s+\d+\s+INVOICE"]), "B2CL Total")
    _add("6A", _re_find_section_value(lines, r"\b6A\b.*\bEXPORT\b", _re_invoice_taxable, [r"TOTAL\s+\d+\s+INVOICE"]), "Exports Total")
    _add("7", _re_find_section_value(lines, rf"\b7\s*[{dash_re}].*\bB2CS\b", lambda ln: _re_amount_after_keyword(ln, "Net Value"), [r"TOTAL\s+\d+\s+NET\s+VALUE"]), "B2CS Total")
    _add("8", _re_find_section_value(lines, rf"\b8\s*[{dash_re}].*\bNIL\b", lambda ln: _re_amount_after_keyword(ln, "Total")), "Nil Exempt Total")
    cdnr = _re_find_section_value(
        lines,
        rf"9B\s*[{dash_re}].*\bCDNR\b",
        lambda ln: _re_amount_after_keyword(ln, "Note"),
        [r"TOTAL\s*-\s*NET\s+OFF\s+DEBIT/CREDIT", r"NET\s+TOTAL\s*\(DEBIT\s+NOTES"],
        40,
    )
    _add("9B", abs(cdnr) if cdnr is not None else None, "CDNR Net Total")
    cdnur = _re_find_section_value(lines, rf"9B\s*[{dash_re}].*\bCDNUR\b", lambda ln: _re_amount_after_keyword(ln, "Note"), [r"NET\s+TOTAL"], 40)
    _add("9B", abs(cdnur) if cdnur is not None else None, "CDNUR Net Total")
    _add("12", _re_find_section_value(lines, rf"\b12\s*[{dash_re}].*\bHSN\b", lambda ln: _re_amount_after_keyword(ln, "Total")), "HSN Total")
    _add("total_liability", _re_find_section_value(lines, r"Total\s+Liability", lambda ln: _re_amount_after_keyword(ln, r"charge\)")), "Total Liability")


def _first_row_matching(rows: List[_TaxRow], keyword: str) -> Optional[_TaxRow]:
    return next((r for r in rows if keyword.lower() in r.description.lower()), None)


def _tax_dict(row: Optional[_TaxRow], confidence: str) -> Dict:
    if row is None:
        return {"value": None, "igst": None, "cgst": None, "sgst": None, "cess": None, "confidence": confidence}
    return {
        "value": row.value,
        "igst": row.igst,
        "cgst": row.cgst,
        "sgst": row.sgst,
        "cess": row.cess,
        "confidence": confidence,
    }


def _serialise_standard_section(rows: Optional[List[_TaxRow]], confidence: str) -> Dict:
    if not rows:
        return _tax_dict(None, confidence)
    total_row = _first_row_matching(rows, "Total") or rows[0]
    return _tax_dict(total_row, confidence)


def _serialise_section_with_records(rows: Optional[List[_TaxRow]], confidence: str) -> Dict:
    d = _serialise_standard_section(rows, confidence)
    if rows:
        total_row = _first_row_matching(rows, "Total") or rows[0]
        d["records"] = total_row.records
    return d


def _serialise_section8(rows: Optional[List[_TaxRow]], confidence: str) -> Dict:
    nil_val = None
    exempted_val = None
    non_gst_val = None
    total_val = None
    if rows:
        for r in rows:
            d = r.description.lower()
            if "nil" in d and "total" not in d:
                nil_val = r.value
            elif "exempt" in d:
                exempted_val = r.value
            elif "non-gst" in d or "non gst" in d:
                non_gst_val = r.value
            elif "total" in d:
                total_val = r.value
        if total_val is None:
            parts = [v for v in (nil_val, exempted_val, non_gst_val) if v is not None]
            total_val = sum(parts) if parts else None
    return {
        "nil": nil_val,
        "exempted": exempted_val,
        "non_gst": non_gst_val,
        "total": total_val,
        "confidence": confidence,
    }


def _serialise_section9b(rows: Optional[List[_TaxRow]], confidence: str) -> Dict:
    cdnr_row = _first_row_matching(rows or [], "CDNR Total") or (_first_row_matching(rows or [], "CDNR") if rows else None)
    cdnur_row = _first_row_matching(rows or [], "CDNUR") if rows else None
    return {"cdnr": _tax_dict(cdnr_row, confidence), "cdnur": _tax_dict(cdnur_row, confidence)}


def _serialise_section9a(rows: Optional[List[_TaxRow]], confidence: str) -> Dict:
    amended_row = _first_row_matching(rows or [], "Amended amount")
    differential_row = _first_row_matching(rows or [], "Net differential")
    return {
        "amended": _tax_dict(amended_row, confidence),
        "net_differential": _tax_dict(differential_row, confidence),
    }


def _serialise_section9c(rows: Optional[List[_TaxRow]], confidence: str) -> Dict:
    return {
        "cdnra": _tax_dict(_first_row_matching(rows or [], "CDNRA"), confidence),
        "cdnura": _tax_dict(_first_row_matching(rows or [], "CDNURA"), confidence),
    }


def _serialise_section12(rows: Optional[List[_TaxRow]], confidence: str) -> Dict:
    return {
        "total": _tax_dict(_first_row_matching(rows or [], "Total"), confidence),
        "b2b": _tax_dict(_first_row_matching(rows or [], "B2B"), confidence),
        "b2c": _tax_dict(_first_row_matching(rows or [], "B2C"), confidence),
    }


def _serialise_section13(rows: Optional[List[_TaxRow]], confidence: str) -> Dict:
    row = _first_row_matching(rows or [], "Net issued") if rows else None
    return {"net_issued_documents": row.records if row else None, "confidence": confidence}


def _serialise_total_liability(rows: Optional[List[_TaxRow]], confidence: str) -> Dict:
    row = _first_row_matching(rows or [], "Total Liability") if rows else (rows[0] if rows else None)
    return _tax_dict(row, confidence)


def _build_structured(ctx: _ParseContext, meta: _GSTRMeta) -> Dict:
    confidence = "high" if ctx.parse_mode == "table" else "low"
    rows = ctx.section_rows

    def _sec(key: str) -> Optional[List[_TaxRow]]:
        return rows.get(key)

    return {
        "meta": meta.to_dict(),
        "parse_mode": ctx.parse_mode,
        "warnings": ctx.warnings,
        "missing_sections": [s for s in _ALL_SECTIONS if s not in rows and s not in ("total_liability",)],
        "sections": {
            "4A": _serialise_section_with_records(_sec("4A"), confidence),
            "4B": _serialise_section_with_records(_sec("4B"), confidence),
            "5": _serialise_section_with_records(_sec("5"), confidence),
            "6A": _serialise_section_with_records(_sec("6A"), confidence),
            "6B": _serialise_section_with_records(_sec("6B"), confidence),
            "6C": _serialise_section_with_records(_sec("6C"), confidence),
            "7": _serialise_section_with_records(_sec("7"), confidence),
            "8": _serialise_section8(_sec("8"), confidence),
            "9A": _serialise_section9a(_sec("9A"), confidence),
            "9B": _serialise_section9b(_sec("9B"), confidence),
            "9C": _serialise_section9c(_sec("9C"), confidence),
            "10": _serialise_standard_section(_sec("10"), confidence),
            "11": _serialise_standard_section(_sec("11"), confidence),
            "12": _serialise_section12(_sec("12"), confidence),
            "13": _serialise_section13(_sec("13"), confidence),
            "14": _serialise_standard_section(_sec("14"), confidence),
            "15": _serialise_standard_section(_sec("15"), confidence),
            "total_liability": _serialise_total_liability(_sec("total_liability"), confidence),
        },
    }


def extract_text(pdf_path: Path) -> str:
    pdf_path = Path(pdf_path)
    _assert_valid_pdf(pdf_path)
    return _extract_full_text(pdf_path)


def extract_text_lines(pdf_path: Path) -> List[str]:
    pdf_path = Path(pdf_path)
    _assert_valid_pdf(pdf_path)
    return _extract_text_lines(pdf_path)


def extract_gstr1(pdf_path: Path) -> Dict:
    pdf_path = Path(pdf_path)
    _assert_valid_pdf(pdf_path)
    meta = _extract_meta_from_page1(pdf_path)
    ctx = _run_table_extraction(pdf_path)
    if ctx.rows_extracted < _TABLE_MODE_MIN_ROWS:
        _run_regex_fallback(pdf_path, ctx)
    return _build_structured(ctx, meta)


def extract_meta(pdf_path: Path) -> Dict:
    pdf_path = Path(pdf_path)
    _assert_valid_pdf(pdf_path)
    return _extract_meta_from_page1(pdf_path).to_dict()


def extract_totals(pdf_path: Path) -> Dict[str, float]:
    structured = extract_gstr1(pdf_path)
    secs = structured.get("sections", {})

    def _v(key: str) -> float:
        sec = secs.get(key, {})
        if isinstance(sec, dict):
            if key == "9B":
                return float(sec.get("cdnr", {}).get("value") or 0.0)
            return float(sec.get("value") or 0.0)
        return 0.0

    return {
        "B2B": _v("4A"),
        "B2CS": _v("7"),
        "CDNR": abs(_v("9B")),
    }


def extract_totals_extended(pdf_path: Path) -> Dict[str, Optional[float]]:
    structured = extract_gstr1(pdf_path)
    secs = structured.get("sections", {})

    def _section_value(section_key: str) -> Optional[float]:
        section = secs.get(section_key, {})
        if not isinstance(section, dict):
            return None
        value = section.get("value")
        return float(value) if value is not None else None

    def _nested_value(section_key: str, child_key: str) -> Optional[float]:
        section = secs.get(section_key, {})
        if not isinstance(section, dict):
            return None
        child = section.get(child_key, {})
        if not isinstance(child, dict):
            return None
        value = child.get("value")
        return float(value) if value is not None else None

    def _nil_total() -> Optional[float]:
        section = secs.get("8", {})
        if not isinstance(section, dict):
            return None
        value = section.get("total")
        return float(value) if value is not None else None

    def _hsn_total() -> Optional[float]:
        section = secs.get("12", {})
        if not isinstance(section, dict):
            return None
        total = section.get("total", {})
        if not isinstance(total, dict):
            return None
        value = total.get("value")
        return float(value) if value is not None else None

    return {
        "B2B": _section_value("4A"),
        "B2CL": _section_value("5"),
        "B2CS": _section_value("7"),
        "CDNR": _nested_value("9B", "cdnr"),
        "CDNUR": _nested_value("9B", "cdnur"),
        "EXP": _section_value("6A"),
        "AT": _section_value("11"),
        "NIL_EXEMPT": _nil_total(),
        "HSN": _hsn_total(),
    }


def compute_net_total(totals: Dict[str, float]) -> Optional[float]:
    b2b = totals.get("B2B")
    b2cs = totals.get("B2CS")
    cdnr = totals.get("CDNR")
    if b2b is None or b2cs is None or cdnr is None:
        return None
    return b2b + b2cs - abs(cdnr)
