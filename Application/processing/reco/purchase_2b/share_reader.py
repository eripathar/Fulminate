"""Read existing Purchase-vs-2B mismatch rows, without matching or editing Excel."""
from __future__ import annotations

from datetime import date, datetime
from decimal import Decimal, InvalidOperation
from pathlib import Path

from ...clients.folders import is_valid_gstin
from ...source_files.xlsx_workbook import open_xlsx
from .doc_types import B2B, OTHER, books_doc_type, two_b_doc_type

FINDINGS = {
    "books_only": ("In books, not in 2B", "Books", "books"),
    "two_b_only": ("In 2B, not in books", "2B", "2b_conso"),
}
MISMATCH = "mismatch"
SHARE_FINDINGS = (*FINDINGS, MISMATCH)  # Canonical section order of a combined letter.
ALIASES = {
    "gstin": ("Supplier GSTIN", "GSTIN"), "supplier": ("Supplier name", "Name"),
    "invoice_no": ("Invoice number", "Inv No"), "date": ("Invoice Date", "Inv Date"),
    "doc_type": ("Document type", "Doc Type"), "invoice_value": ("Invoice Value",),
}
HEADS = ("igst", "cgst", "sgst", "cess")


def text(value):
    return "" if value is None else str(value).strip()


def _amount(value):
    if isinstance(value, bool) or value is None or text(value) == "":
        return None
    try:
        result = Decimal(text(value).replace(",", ""))
        return result if result.is_finite() else None
    except InvalidOperation:
        return None


DATE_FORMAT = "%d-%b-%Y"  # 07-Aug-2025, as on the GST portal.
_INPUT_DATE_FORMATS = ("%d-%b-%Y", "%d/%m/%Y", "%d-%m-%Y", "%Y-%m-%d", "%d.%m.%Y", "%d %b %Y", "%Y-%m-%d %H:%M:%S")


def _date(value):
    if isinstance(value, (date, datetime)):
        return value.strftime(DATE_FORMAT)
    raw = text(value)
    for pattern in _INPUT_DATE_FORMATS:
        try:
            return datetime.strptime(raw, pattern).strftime(DATE_FORMAT)
        except ValueError:
            continue
    return raw  # Unrecognised text stays exactly as supplied.


def _sheet_rows(sheet):
    if hasattr(sheet, "reset_dimensions"):
        sheet.reset_dimensions()  # Some writers record a stale used range; read-only sheets would stop there.
    rows = iter(sheet.iter_rows(values_only=True))
    header = next(rows, ())
    labels = [text(v).casefold() for v in header]
    nonempty = [v for v in labels if v]
    if len(nonempty) != len(set(nonempty)):
        raise ValueError(f"Duplicate headers in {sheet.title}; correct the workbook.")
    return set(nonempty), (dict(zip(labels, row)) for row in rows if any(v is not None and v != "" for v in row))


def _field(row, field):
    for alias in ALIASES[field]:
        if alias.casefold() in row:
            return row[alias.casefold()]
    return None


def _require(headers, names, sheet):
    missing = [name for name in names if not any(alias.casefold() in headers for alias in ALIASES.get(name, (name,)))]
    if missing:
        raise ValueError(f"{sheet}: missing required headers: {', '.join(missing)}.")


def _checked_status(rows, expected, sheet):
    """Rows whose Match Status names another reconciliation state contradict the list they sit in."""
    for row in rows:
        if (status := text(row.get("match status"))) and status.casefold() != expected.casefold():
            raise ValueError(f"{sheet}: a row marked '{status}' contradicts the '{expected}' list. "
                             "Correct its Match Status or re-export the reconciliation workbook.")
        yield row


def _source_rows(book, finding):
    dedicated, side, source = FINDINGS[finding]
    names = {name.casefold(): name for name in book.sheetnames}
    for candidate in (dedicated, "unmatched", source):
        if candidate.casefold() not in names:
            continue
        sheet = book[names[candidate.casefold()]]
        headers, rows = _sheet_rows(sheet)
        _require(headers, ("invoice_no",), sheet.title)
        if candidate == "unmatched":
            _require(headers, ("Source",), sheet.title)
            rows = (row for row in rows if text(row.get("source")).casefold() == side.casefold())
        elif candidate == source:
            _require(headers, ("Match Status",), sheet.title)
            rows = (row for row in rows if text(row.get("match status")).casefold() == dedicated.casefold())
        # The old combined exporter also contains prologue-excluded rows.
        rows = (r for r in rows if not text(r.get("prologue note")).casefold().startswith("excluded:"))
        if candidate != source and "match status" in headers:
            rows = _checked_status(rows, dedicated, sheet.title)
        return sheet.title, rows
    raise ValueError(f"No supported worksheet for {dedicated} (or its fallback).")


def _supplier_names(book):
    sheet = next((name for name in book.sheetnames if name.casefold() == "2b_conso"), None)
    if not sheet:
        return {}
    _, rows = _sheet_rows(book[sheet])
    names = {}
    for row in rows:
        gstin = text(_field(row, "gstin")).upper()
        name = text(_field(row, "supplier"))
        if is_valid_gstin(gstin) and name:  # A placeholder GSTIN must not rename another supplier.
            names.setdefault(gstin, name)
    return names


def _document_type(row, finding):
    """GSTR-2B: the source-aware type. Books: the category exactly as supplied, with invoices left unlabelled.
    Blank when neither the source nor the category establishes a type."""
    supplied = text(_field(row, "doc_type"))
    if finding == "books_only":
        return B2B if books_doc_type({"Document type": supplied}) == B2B else supplied
    raw = supplied.upper()
    source = text(row.get("source")).upper()
    if source not in {"", "2B"}:
        kind = two_b_doc_type({"Document type": raw, "source": source})
    else:
        # Combined sheets discard the portal section, but R is the regular invoice code.
        kind = B2B if raw == "R" else books_doc_type({"Document type": raw})
    return raw if kind == OTHER else kind


def _gst(row, finding):
    total = _amount(row.get("total tax"))
    note = text(row.get("prologue note")).casefold()
    if finding == "books_only" and ("total tax selected" in note or "total tax used because tax heads are absent" in note):
        return total  # No guessing when combined sheet omits the selected total.
    heads = [_amount(row.get(key)) for key in HEADS]
    if finding == "books_only" and total is not None and not any(v is not None for v in heads):
        return total
    if all(v is not None for v in heads):
        return sum(heads, Decimal(0))  # 2B may contain a synthetic zero Total Tax; prefer actual heads.
    # Legacy unmatched explicitly contains Total Tax including Cess, but no Cess column.
    if total is not None and "cess" not in row:
        return total
    return None


def read_share_rows(workbook: Path, finding: str, *, expected_gstin: str = ""):
    """Return rows in workbook order plus provenance and non-sensitive warnings."""
    if finding not in SHARE_FINDINGS:
        raise ValueError("Unsupported reconciliation finding.")
    if Path(workbook).suffix.lower() != ".xlsx":
        raise ValueError("Supply the completed .xlsx reconciliation workbook.")
    with open_xlsx(Path(workbook)) as book:
        period = ""
        summary_sheet = next((name for name in book.sheetnames if name.casefold() == "summary"), None)
        if summary_sheet:
            summary = text(book[summary_sheet]["A2"].value)
            identity, separator, context = summary.partition(" | ")
            if identity.upper().startswith("GSTIN "):
                declared_gstin = identity[6:].strip().upper()
                if expected_gstin and is_valid_gstin(declared_gstin) and declared_gstin != expected_gstin:
                    raise ValueError("This reconciliation workbook belongs to a different GST registration. Select the workbook for the selected client.")
                if separator and context.startswith("Reconciliation period "):
                    period = context.removeprefix("Reconciliation period ")
                    if period.casefold() == "unavailable":
                        period = ""
        if finding == MISMATCH:
            from .share_pairs import read_pairs  # share_pairs reuses this module's cell helpers.
            source, rows, finding_warnings = read_pairs(book)
        else:
            source, rows, finding_warnings = *_source_list(book, finding), []
        warnings = []
        if "Coverage" in book.sheetnames:
            warnings.append("Workbook indicates partial GSTR-2B coverage; verify the period before sharing.")
        return rows, source, [*warnings, *finding_warnings], period


def _source_list(book, finding):
    source, raw_rows = _source_rows(book, finding)
    names = _supplier_names(book) if finding == "books_only" else {}
    rows = []
    for row in raw_rows:
        gstin = text(_field(row, "gstin")).upper()
        rows.append({"gstin": gstin, "supplier": names.get(gstin) or text(_field(row, "supplier")),
                     "invoice_no": text(_field(row, "invoice_no")), "date": _date(_field(row, "date")),
                     "doc_type": _document_type(row, finding), "invoice_value": _amount(_field(row, "invoice_value")),
                     "gst": _gst(row, finding)})
    return source, rows
