"""Intentionally monolithic standalone parser for GST portal GSTR-9 PDFs.

Dependency: pdfplumber (pip install pdfplumber)

Public API:
    parse_gstr9_pdf(path, *, strict=True) -> dict
    parse_gstr9_pdfs(paths, *, strict=True) -> list[dict]

This is a data extractor, NOT a GSTR-9 calculator or validator of tax compliance. BewARre!!!
All monetary values are exact decimal strings without digit-grouping commas. A
printed dash remains '-', a blank remains None, and 0.00 remains '0.00'.
Rows retain printed values even when a PDF's totals contradict component values.
"""
from __future__ import annotations

import re
from pathlib import Path
from typing import Any, Iterable

import pdfplumber


class GSTR9ParseError(ValueError):
    """The document cannot be parsed unambiguously."""


MONEY_RE = re.compile(r"^-?(?:\d{1,3}(?:,\d{2,3})*|\d+)(?:\.\d+)?$")
ROW_RE = re.compile(r"^[A-Z](?:\d+)?$")
GSTIN_RE = re.compile(r"^\d{2}[A-Z]{5}\d{4}[A-Z][A-Z0-9]Z[A-Z0-9]$")
MAIN_SECTIONS = {"4", "5", "6", "7", "8", "9", "14", "15", "16"}
DIRECT_ROWS = {"10", "11", "12", "13"}

VALUE_FIELDS = {
    "4": ("taxable_value", "cgst", "sgst", "igst", "cess"),
    "5": ("taxable_value", "cgst", "sgst", "igst", "cess"),
    "6": ("cgst", "sgst", "igst", "cess"),
    "7": ("cgst", "sgst", "igst", "cess"),
    "8": ("cgst", "sgst", "igst", "cess"),
    "9": ("tax_payable", "paid_cash", "paid_itc_cgst", "paid_itc_sgst",
          "paid_itc_igst", "paid_itc_cess", "total_tax_paid", "difference"),
    "10": ("taxable_value", "cgst", "sgst", "igst", "cess"),
    "11": ("taxable_value", "cgst", "sgst", "igst", "cess"),
    "12": ("taxable_value", "cgst", "sgst", "igst", "cess"),
    "13": ("taxable_value", "cgst", "sgst", "igst", "cess"),
    "14": ("payable", "paid", "difference"),
    "15": ("cgst", "sgst", "igst", "cess", "interest", "penalty", "late_fee_others"),
    "16": ("taxable_value", "cgst", "sgst", "igst", "cess"),
}

SUBTYPES = {
    "inputs": "inputs",
    "capital goods": "capital_goods",
    "input services": "input_services",
}

# FY 2025-26 row schema. Strict parsing catches partially extracted pages.
EXPECTED_CODES = {
    "4": "A B C D E F G G1 H I J K L M N".split(),
    "5": "A B C C1 D E F G H I J K L M N".split(),
    "6": (
        "A A1 A2".split()
        + [f"{code}_{kind}" for code in "BCD" for kind in
           ("inputs", "capital_goods", "input_services")]
        + [f"E_{kind}" for kind in ("inputs", "capital_goods")]
        + "F G H I J K L M N O".split()
    ),
    "7": "A A1 A2 B C D E F G H1 I J".split(),
    "8": "A B C D E F G H H1 I J K".split(),
    "9": "A B C D E F G H".split(),
    "10": ["10"], "11": ["11"], "12": ["12"], "13": ["13"],
    "14": "A B C D E".split(),
    "15": "A B C D E F G".split(),
    "16": "A B C".split(),
}


def clean_text(value: Any) -> str:
    """Normalize whitespace only; do not rewrite GST descriptions."""
    return re.sub(r"\s+", " ", str(value or "")).strip()


def number(value: Any) -> str | None:
    """Losslessly normalize numeric cell, distinguishing zero/blank/dash."""
    value = clean_text(value).replace("₹", "").strip()
    if not value:
        return None
    if value in {"-", "–", "—"}:
        return "-"
    if not MONEY_RE.fullmatch(value):
        raise GSTR9ParseError("Unexpected content in numeric cell")
    return value.replace(",", "")


def _filtered_page(page: Any) -> Any:
    # The watermark is enormous text in these PDFs; removing only its glyphs
    # preserves all ruling lines / rectangles used by table detection.
    return page.filter(
        lambda obj: obj.get("object_type") != "char" or float(obj.get("size", 0)) < 30
    )


def _row_bounds(row: Any) -> tuple[float, float]:
    cells = [cell for cell in row.cells if cell is not None]
    return min(c[1] for c in cells), max(c[3] for c in cells)


def _recover_label(page: Any, table: Any, row: Any) -> str:
    """Some merged PDF cells are returned as None despite visible row text."""
    bounds = [c for c in row.cells if c is not None]
    if not bounds:
        return ""
    top, bottom = _row_bounds(row)
    left = table.bbox[0]
    # First column right edge varies between tables; cells may be merged.
    xs = [cell[2] for r in table.rows for cell in r.cells[:1] if cell]
    right = sorted(xs)[len(xs) // 2] if xs else left + 45
    return clean_text(page.crop((left, top, right, bottom)).extract_text())


def _recover_description(page: Any, table: Any, rows: list[Any], ri: int) -> str:
    """Capture a description spanning merged subrows, even if extract() missed it."""
    top, _ = _row_bounds(rows[ri])
    desc_left = None
    desc_right = None
    for r in rows:
        if len(r.cells) > 2 and r.cells[1] is not None and r.cells[2] is not None:
            # Ignore title/headings merged over the Type/amount columns.
            if r.cells[1][2] <= r.cells[2][0] + 0.5:
                desc_left = r.cells[1][0]
                desc_right = r.cells[1][2]
                break
    if desc_left is None:
        return ""
    # Stop before the next nonempty first-column label. A merged 'C' label
    # can begin inside a row without an actual first-column PDF cell.
    end = table.bbox[3]
    for later in rows[ri + 1:]:
        possible = _recover_label(page, table, later)
        if ROW_RE.fullmatch(possible) or possible in MAIN_SECTIONS | DIRECT_ROWS:
            end, _ = _row_bounds(later)
            break
    if end <= top:
        return ""
    return clean_text(page.crop((desc_left, top, desc_right, end)).extract_text())


def _numeric_values(section: str, row: list[str], subtype: str | None) -> dict[str, str | None]:
    fields = VALUE_FIELDS[section]
    if section == "6":
        # Table 6 has 7 columns (incl. Type), except the last continuation
        # page where the Type column is omitted entirely.
        start = 3 if len(row) == 7 else 2
    else:
        start = 2
    if len(row) != start + len(fields):
        raise GSTR9ParseError(
            f"Section {section}: expected {start + len(fields)} columns, found {len(row)}"
        )
    return {field: number(cell) for field, cell in zip(fields, row[start:])}


def _detect_kind(page: Any) -> str:
    text = page.extract_text() or ""
    if "System Drafted Annual Return" in text:
        return "system_computed"
    if "Annual Return" in text and "Form GSTR-9" in text:
        return "draft"
    raise GSTR9ParseError("Unsupported PDF (not a recognizable GSTR-9 return)")


def _metadata_from_table(rows: list[list[str]]) -> dict[str, str | None] | None:
    if not rows or not clean_text(rows[0][0]).startswith("1. Financial Year"):
        return None
    labels = {
        "1. Financial Year": "financial_year",
        "2. GSTIN": "gstin",
        "3(a). Legal name of the registered person": "legal_name",
        "3(b). Trade name, if any": "trade_name",
        "3(c). ARN": "arn",
        "3(d). Date of Filing": "date_of_filing",
    }
    result: dict[str, str | None] = {}
    for row in rows:
        name = clean_text(row[0])
        if name in labels:
            value = clean_text(row[1])
            key = labels[name]
            incoming = value if value and value != "-" else None
            if key in {"gstin", "financial_year"} and result.get(key) and incoming and result[key] != incoming:
                raise GSTR9ParseError(f"Conflicting PDF {key} declarations")
            if incoming is not None or key not in result:
                result[key] = incoming
    return result


def _section_header(label: str, desc: str, row: list[str]) -> bool:
    if label not in MAIN_SECTIONS:
        return label == "19" and desc.casefold() == "late fee payable and paid"
    if label in {"4", "5", "6", "7", "8", "14", "15", "16"}:
        return bool(desc) and not any(clean_text(v) for v in row[2:])
    # Table 9 starts with column headings in the same row as the '9' marker.
    return label == "9" and clean_text(desc).lower() == "description"


def _skip_row(label: str, desc: str) -> bool:
    if not label and not desc:
        return True
    if label.startswith("Pt.") or label in {"Sr.No", "Sr.No.", "Sr. No", "Sr. No."}:
        return True
    if not label and desc in {"1", "Description", "Nature of Supplies", "Details"}:
        return True
    if not label and re.fullmatch(r"\d", desc):
        return True
    if not label and desc.startswith("(Amount in"):
        return True
    return False


def _hsn_summary(rows: list[list[str]], page_num: int) -> dict[str, Any]:
    header = clean_text(rows[0][0]).lower()
    direction = "outward" if "outward" in header else "inward"
    if len(rows) != 2 or clean_text(rows[1][0]).lower() != "total":
        raise GSTR9ParseError(f"Unexpected HSN summary structure on page {page_num}")
    raw = rows[1]
    return {
        "record_count": number(raw[1]),
        "values": dict(zip(VALUE_FIELDS["4"], [number(x) for x in raw[2:]])),
        "source_page": page_num,
        "direction": direction,
    }


def parse_gstr9_pdf(path: str | Path, *, strict: bool = True) -> dict[str, Any]:
    """Parse a GSTR-9 PDF. Raises GSTR9ParseError on structural ambiguity.

    Return shape:
      {document_type, metadata, page_count, tables: {"4": [row, ...], ...},
       hsn_summary: {outward, inward}, warnings: [...]}
    Row shape:
      {id, code, description, subtype, values, source_page, bbox}

    `strict=False` skips strict expected-section checks but still refuses
    malformed numeric cells and unexpected duplicate row IDs.
    """
    source = Path(path)
    if not source.is_file():
        raise FileNotFoundError(source)
    tables: dict[str, list[dict[str, Any]]] = {}
    hsn: dict[str, dict[str, Any]] = {}
    warnings: list[str] = []
    metadata: dict[str, str | None] = {}
    current_section: str | None = None
    prev_record: dict[str, Any] | None = None
    last_6_parent: str | None = None
    row_ids: set[str] = set()

    with pdfplumber.open(source) as pdf:
        if not pdf.pages:
            raise GSTR9ParseError("PDF contains no pages")
        kind = _detect_kind(_filtered_page(pdf.pages[0]))
        for page_num, original_page in enumerate(pdf.pages, 1):
            page = _filtered_page(original_page)
            for table in page.find_tables(table_settings={"vertical_strategy": "lines", "horizontal_strategy": "lines"}):
                extracted = table.extract()
                if not extracted:
                    continue
                rows = [[clean_text(cell) for cell in raw] for raw in extracted]
                md = _metadata_from_table(rows)
                if md is not None:
                    for key in ("gstin", "financial_year"):
                        previous, incoming = metadata.get(key), md.get(key)
                        if previous and incoming and previous != incoming:
                            raise GSTR9ParseError(f"Conflicting PDF {key} declarations")
                    metadata.update({key: value for key, value in md.items() if value is not None})
                    continue
                if clean_text(rows[0][0]).lower().startswith("hsn wise summary of"):
                    record = _hsn_summary(rows, page_num)
                    if record["direction"] in hsn:
                        raise GSTR9ParseError(f"Duplicate HSN {record['direction']} summary")
                    hsn[record["direction"]] = record
                    continue

                for ri, row in enumerate(rows):
                    code = row[0]
                    desc = row[1] if len(row) > 1 else ""
                    row_obj = table.rows[ri]
                    y0, y1 = _row_bounds(row_obj)
                    if not code:
                        spatial_code = _recover_label(page, table, row_obj)
                        if ROW_RE.fullmatch(spatial_code) or spatial_code in MAIN_SECTIONS | DIRECT_ROWS:
                            code = spatial_code
                            # Merged description cell may be wholly missing from row extraction.
                            if not desc:
                                desc = _recover_description(page, table, table.rows, ri)
                    if _section_header(code, desc, row):
                        current_section = code
                        if current_section == "6":
                            last_6_parent = None
                        continue
                    is_6_subrow = (
                        current_section == "6" and len(row) == 7
                        and clean_text(row[2]).lower() in SUBTYPES
                    )
                    if (current_section == "19" and code not in DIRECT_ROWS) or (_skip_row(code, desc) and not is_6_subrow):
                        continue
                    if not code:
                        if is_6_subrow:
                            if last_6_parent is None:
                                raise GSTR9ParseError(f"Orphaned Table 6 subtype on page {page_num}")
                            code = last_6_parent
                        # The tax forms have one unnumbered total after 13 and
                        # two page-break-only description continuations.
                        if not code and desc.lower().startswith("total turnover(") and current_section == "13":
                            section = "13"
                            record_id = "part_v_total_turnover"
                            values = _numeric_values(section, row, None)
                            rec = {"id": record_id, "code": None, "description": desc,
                                   "subtype": None, "values": values, "source_page": page_num,
                                   "bbox": [round(table.bbox[0], 2), round(y0, 2),
                                            round(table.bbox[2], 2), round(y1, 2)]}
                            if record_id in row_ids:
                                raise GSTR9ParseError("Duplicate Part V total turnover")
                            row_ids.add(record_id)
                            tables.setdefault("part_v_total", []).append(rec)
                            prev_record = rec
                            continue
                        if not code and not any(re.fullmatch(r"-?[\d,.]+|-", val) for val in row[2:]):
                            # Description continuation split across a page boundary.
                            if prev_record is None:
                                warnings.append(f"Unassigned text at page {page_num}: {desc}")
                            else:
                                prev_record["description"] += " " + desc
                            continue
                        elif not code:
                            raise GSTR9ParseError(
                                f"Unidentified data row on page {page_num}"
                            )
                    # Standalone 10-13 rows start their own sections.
                    if code in DIRECT_ROWS:
                        current_section = code
                        section = code
                    else:
                        if current_section is None:
                            raise GSTR9ParseError(f"No table context on page {page_num}")
                        section = current_section
                        if not ROW_RE.fullmatch(code):
                            raise GSTR9ParseError(f"Unexpected code in Table {section}: {code!r}")

                    subtype = None
                    if section == "6" and len(row) == 7:
                        type_text = clean_text(row[2]).lower()
                        if type_text:
                            subtype = SUBTYPES.get(type_text)
                            if subtype is None:
                                raise GSTR9ParseError(f"Unknown Table 6 type: {row[2]!r}")
                        if code in {"B", "C", "D", "E"}:
                            last_6_parent = code
                    record_id = f"{section}{code}"
                    if subtype:
                        record_id += f"_{subtype}"
                    if record_id in row_ids:
                        raise GSTR9ParseError(f"Duplicate row {record_id} on page {page_num}")
                    row_ids.add(record_id)
                    values = _numeric_values(section, row, subtype)
                    # For a merged label/description recovered spatially, the
                    # extracted description may not cover every wrapped line.
                    rec = {
                        "id": record_id,
                        "code": code,
                        "description": desc,
                        "subtype": subtype,
                        "values": values,
                        "source_page": page_num,
                        "bbox": [round(table.bbox[0], 2), round(y0, 2),
                                 round(table.bbox[2], 2), round(y1, 2)],
                    }
                    if not rec["description"] and subtype and section == "6":
                        # Previous group description remains on first subtype only.
                        existing = [x for x in tables.get("6", []) if x["code"] == code]
                        if existing:
                            rec["description"] = existing[0]["description"]
                    tables.setdefault(section, []).append(rec)
                    prev_record = rec

        if not GSTIN_RE.fullmatch(metadata.get("gstin") or ""):
            raise GSTR9ParseError("Invalid or missing GSTIN")
        if not re.fullmatch(r"\d{4}-\d{2}", metadata.get("financial_year") or ""):
            raise GSTR9ParseError("Invalid or missing financial year")
        expected = {"4", "5", "6", "9"} if kind == "system_computed" else {
            "4", "5", "6", "7", "8", "9", "10", "11", "12", "13", "14", "15", "16"
        }
        missing = expected.difference(tables)
        if missing:
            msg = f"Missing tables: {', '.join(sorted(missing, key=int))}"
            if strict:
                raise GSTR9ParseError(msg)
            warnings.append(msg)
        if strict:
            for section in expected:
                actual = {r["id"] for r in tables.get(section, [])}
                required = {section + c for c in EXPECTED_CODES[section]}
                absent = required - actual
                surplus = actual - required
                if absent or surplus:
                    raise GSTR9ParseError(
                        f"Table {section} has missing rows {sorted(absent)} "
                        f"or unknown rows {sorted(surplus)}"
                    )
            if kind == "draft" and set(hsn) != {"inward", "outward"}:
                raise GSTR9ParseError("Missing outward or inward HSN summary")
            if kind == "draft" and len(tables.get("part_v_total", [])) != 1:
                raise GSTR9ParseError("Missing the Part V total-turnover row")
        return {
            "document_type": kind,
            "metadata": metadata,
            "page_count": len(pdf.pages),
            "tables": tables,
            "hsn_summary": hsn,
            "warnings": warnings,
        }


def parse_gstr9_pdfs(paths: Iterable[str | Path], *, strict: bool = True) -> list[dict[str, Any]]:
    return [parse_gstr9_pdf(path, strict=strict) for path in paths]


