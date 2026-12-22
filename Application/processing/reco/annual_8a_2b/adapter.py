"""Read the GST portal annual 8A workbook without relying on Excel dimensions."""
from __future__ import annotations

import re
from contextlib import contextmanager
from itertools import islice
from pathlib import PurePosixPath
from tempfile import TemporaryFile
from dataclasses import dataclass
from datetime import date, datetime
from pathlib import Path
from zipfile import BadZipFile, ZipFile

from Application.processing.source_files.xlsx_workbook import open_xlsx_stream
from Application.processing.source_files.read_files import MAX_ARCHIVE_MEMBERS, MAX_SOURCE_BYTES

_SHEETS = ("B2B", "B2BA", "B2B-CDNR", "B2B-CDNRA", "ECO", "ECOA")
_GSTIN = re.compile(r"\b\d{2}[A-Z]{5}\d{4}[A-Z]\d[Z][A-Z\d]\b")
_MAX_ROWS = 250_000
_MAX_COLUMNS = 256
TAX_HEADS = ("IGST", "CGST", "SGST", "Cess")
ACTUAL_TAX_HEADS = tuple(f"Actual 8A {head}" for head in TAX_HEADS)
UNVERIFIED_NOTE_SIGN = "8A Unverified Note Sign"
AMENDMENT_FAMILIES = {"B2BA": "B2B", "CDNRA": "CDNR", "ECOA": "ECO"}


@dataclass(frozen=True)
class EightAWorkbook:
    fy: str
    gstin: str
    rows: list[dict[str, object]]
    generated: datetime | None = None  # Read me "Date of generation", India time


@dataclass
class ArchiveBudget:
    expanded: int = 0
    members: int = 0


@dataclass(frozen=True)
class EightAPart:
    label: str
    digest: str  # SHA-256 of the workbook itself (inside a ZIP when zipped)
    generated: datetime | None
    rows: int


@dataclass(frozen=True)
class EightAParts:
    workbook: EightAWorkbook  # combined rows, newest generation date
    parts: tuple[EightAPart, ...]


class EightAIdentityError(ValueError):
    """A part belongs to another GSTIN or financial year."""


def load_8a_parts(paths, *, expected_gstin: str, fy: str | None, labels=None, allow_unverified_note_sign: bool = False) -> EightAParts:
    """Load user-confirmed parts as one Table 8A, tagging each row with its part number."""
    import hashlib
    paths = [Path(path) for path in paths]
    if not paths:
        raise ValueError("Select the annual GSTR 8A Excel workbook.")
    if sum(path.stat().st_size for path in paths) > MAX_SOURCE_BYTES:
        raise ValueError("The selected GSTR 8A files exceed the supported size limit.")
    expected = str(expected_gstin or "").upper()
    rows: list[dict[str, object]] = []
    first: EightAWorkbook | None = None
    parts: list[EightAPart] = []
    budget = ArchiveBudget()
    for part_number, path in enumerate(paths, 1):
        workbook = load_8a_workbook(path, budget=budget, remaining=_MAX_ROWS - len(rows),
                                    allow_unverified_note_sign=allow_unverified_note_sign)
        if fy and workbook.fy != str(fy):
            raise EightAIdentityError("The GSTR 8A workbook financial year does not match the selected financial year.")
        if not expected or workbook.gstin != expected:
            raise EightAIdentityError("The GSTR 8A workbook belongs to a different selected client.")
        if first and workbook.fy != first.fy:
            raise EightAIdentityError("The GSTR 8A files belong to different financial years.")
        first = first or workbook
        rows.extend({**row, "8A Source Part": part_number} for row in workbook.rows)
        if len(rows) > _MAX_ROWS:
            raise ValueError("The selected GSTR 8A files exceed the supported row limit.")
        digest = hashlib.sha256()
        with _workbook_source(path) as source:
            while chunk := source.read(1024 * 1024):
                digest.update(chunk)
        label = labels[part_number - 1] if labels else path.name
        parts.append(EightAPart(label, digest.hexdigest(), workbook.generated, len(workbook.rows)))
    generated = [part.generated for part in parts]
    combined = EightAWorkbook(fy=first.fy, gstin=first.gstin, rows=rows,
                              generated=None if None in generated else max(generated))
    return EightAParts(combined, tuple(parts))


def load_8a_workbook(path: Path, *, budget: ArchiveBudget | None = None, remaining: int = _MAX_ROWS,
                     require_metadata: bool = True, allow_unverified_note_sign: bool = False) -> EightAWorkbook:
    try:
        with _workbook_source(path, budget=budget) as workbook_source:
            _validate_archive(workbook_source, workbook=True, budget=budget)
            with open_xlsx_stream(workbook_source) as book:
                return _read_book(book, remaining=remaining, require_metadata=require_metadata,
                                  allow_unverified_note_sign=allow_unverified_note_sign)
    except (BadZipFile, OSError, EOFError) as exc:
        raise ValueError("The selected GSTR 8A workbook could not be read.") from exc


def _read_book(book, *, remaining: int = _MAX_ROWS, require_metadata: bool = True,
               allow_unverified_note_sign: bool = False) -> EightAWorkbook:
    if "Read me" in book.sheetnames:
        readme = book["Read me"]
        fy = _value_after(readme, "Financial Year")
        gstin = _value_after(readme, "GSTIN").upper()
        generated = _generated(_value_after(readme, "Date of generation"))
        if not re.fullmatch(r"\d{4}-\d{2}", fy):
            raise ValueError("The GSTR 8A workbook does not contain a valid financial year.")
        if not _GSTIN.fullmatch(gstin):
            raise ValueError("The GSTR 8A workbook does not contain a valid GSTIN.")
    elif require_metadata:
        raise ValueError("The GSTR 8A workbook is missing its Read me sheet.")
    else:
        fy = gstin = ""
        generated = None

    rows: list[dict[str, object]] = []
    legacy = {"B2B", "B2BA", "CDNR", "CDNRA"}.issubset(book.sheetnames)
    sheets = ("B2B", "B2BA", "CDNR", "CDNRA") if legacy else _SHEETS
    for name in sheets:
        if name not in book.sheetnames:
            continue
        ws = book[name]
        # Portal files can underreport physical rows in their Excel dimensions.
        ws.reset_dimensions()
        rows.extend(_sheet_rows(name, ws.iter_rows(values_only=True), remaining=remaining - len(rows), legacy=legacy,
                                allow_unverified_note_sign=allow_unverified_note_sign))
    if not set(sheets).intersection(book.sheetnames):
        raise ValueError("The GSTR 8A workbook has no supported document sheets.")
    if not rows:
        if legacy or not set(_SHEETS).issubset(book.sheetnames):
            raise ValueError("The GSTR 8A workbook has no valid document rows.")
        for name in _SHEETS:
            ws = book[name]
            ws.reset_dimensions()
            lines = ws.iter_rows(values_only=True)
            header_count = 7 if name in {"B2BA", "B2B-CDNRA", "ECOA"} else 6
            headers = list(islice(lines, header_count))
            text = " ".join(str(value).lower() for line in headers for value in line if value is not None)
            if ("gstr-8a" not in text or "number" not in text
                    or any(any(value not in (None, "") for value in line) for line in lines)):
                raise ValueError("The GSTR 8A workbook has no valid document rows.")
    return EightAWorkbook(fy=fy, gstin=gstin, rows=rows, generated=generated)


@contextmanager
def _workbook_source(path: Path, *, budget: ArchiveBudget | None = None):
    if path.stat().st_size > MAX_SOURCE_BYTES:
        raise ValueError("The GSTR 8A file exceeds the supported size limit.")
    if path.suffix.lower() != ".zip":
        with path.open("rb") as source:
            yield source
        return
    with ZipFile(path) as archive:
        _validate_members(archive, budget=budget)
        workbooks = [item for item in archive.infolist() if not item.is_dir() and item.filename.lower().endswith((".xlsx", ".xlsm"))]
        if len(workbooks) != 1:
            raise ValueError("The GSTR 8A ZIP must contain exactly one Excel workbook.")
        with archive.open(workbooks[0]) as source, TemporaryFile() as target:
            while chunk := source.read(1024 * 1024):
                target.write(chunk)
            target.seek(0)
            yield target


def _validate_members(archive: ZipFile, *, budget: ArchiveBudget | None = None) -> None:
    entries = archive.infolist()
    expanded = sum(item.file_size for item in entries)
    if budget is not None:
        budget.members += len(entries)
        budget.expanded += expanded
    if len(entries) > MAX_ARCHIVE_MEMBERS or expanded > MAX_SOURCE_BYTES or (budget is not None and (budget.members > MAX_ARCHIVE_MEMBERS or budget.expanded > MAX_SOURCE_BYTES)):
        raise ValueError("The GSTR 8A archive exceeds the supported expansion limit.")
    for item in entries:
        name = item.filename.replace("\\", "/")
        if PurePosixPath(name).is_absolute() or ".." in PurePosixPath(name).parts or ":" in name or item.flag_bits & 1:
            raise ValueError("The GSTR 8A archive contains an unsafe entry.")


def _validate_archive(source, *, workbook: bool, budget: ArchiveBudget | None = None) -> None:
    with ZipFile(source) as archive:
        _validate_members(archive, budget=budget)
        if workbook and "xl/workbook.xml" not in archive.namelist():
            raise ValueError("The selected GSTR 8A workbook could not be read.")
    if hasattr(source, "seek"):
        source.seek(0)


def fy_periods_with_8a_window(fy: str) -> list[str]:
    start = int(fy[:4])
    months = [(year, month) for year in (start, start + 1) for month in range(1, 13)]
    selected = [(year, month) for year, month in months if (year == start and month >= 4) or (year == start + 1 and month <= 3)]
    selected.extend((start + 1, month) for month in range(4, 11))
    return [f"{month:02d}{year}" for year, month in selected]


def selected_fy_date(value: object, fy: str) -> bool:
    parsed = _date(value)
    if parsed is None:
        return False
    start = date(int(fy[:4]), 4, 1)
    end = date(int(fy[:4]) + 1, 3, 31)
    return start <= parsed <= end


def _sheet_rows(sheet: str, source_rows, *, remaining: int = _MAX_ROWS, legacy: bool = False,
                allow_unverified_note_sign: bool = False) -> list[dict[str, object]]:
    result: list[dict[str, object]] = []
    start = 7 if sheet in {"B2BA", "B2B-CDNRA", "CDNRA", "ECOA"} else 6
    for row_number, row in enumerate(islice(source_rows, start, None), start=start + 1):
        if row_number > _MAX_ROWS or len(row) > _MAX_COLUMNS:
            raise ValueError("The GSTR 8A workbook exceeds the supported row or column limit.")
        if not any(value not in (None, "") for value in row):
            continue
        row = tuple(row) + (None,) * max(0, 31 - len(row))
        record = _map_legacy_row(sheet, row) if legacy else _map_row(sheet, row)
        has_identity = record["Invoice number"] or record["Supplier GSTIN"]
        if record.get(UNVERIFIED_NOTE_SIGN) and (not allow_unverified_note_sign or not has_identity):
            raise ValueError(f"{sheet}: verify the sign of Actual ITC against the portal Table 8A totals before using this credit or debit note.")
        if has_identity:
            record["8A Source Row"] = row_number
            if len(result) >= remaining:
                raise ValueError("The GSTR 8A workbook exceeds the supported row limit.")
            result.append(record)
    return result


def _map_row(sheet: str, row: tuple[object, ...]) -> dict[str, object]:
    # All portal sheets place the revised/current document in the last document
    # block. These explicit layouts avoid false header-name matches in merged cells.
    amendment = sheet in {"B2BA", "B2B-CDNRA", "ECOA"}
    note = "CDN" in sheet
    eco = sheet.startswith("ECO")
    if sheet == "B2B":
        fields = (0, 1, 2, 3, 4, 5, 7, 8, 9, 10, 11, 12, 13, 14, 15, 16, 17, 18, 19, 20, 21)
    elif sheet == "B2BA":
        fields = (2, 3, 4, 5, 6, 7, 9, 10, 11, 12, 13, 14, 20, 21, 22, 23, 24, 25, 26, 27, 28)
    elif sheet == "B2B-CDNR":
        fields = (0, 1, 2, 3, 5, 6, 8, 9, 10, 11, 12, 13, 19, 20, 21, 22, 23, 24, 25, 26, 27)
    elif sheet == "B2B-CDNRA":
        fields = (3, 4, 5, 6, 8, 9, 11, 12, 13, 14, 15, 16, 22, 23, 24, 25, 26, 27, 28, 29, 30)
    elif sheet == "ECO":
        fields = (0, 1, 2, 3, 4, 5, None, 7, 8, 9, 10, 11, 12, 13, 14, 15, 16, 17, 18, 19, 20)
    else:
        fields = (2, 3, 4, 5, 6, 7, None, 9, 10, 11, 12, 13, 19, 20, 21, 22, 23, 24, 25, 26, 27)
    value = lambda index: row[index] if index is not None and index < len(row) else ""
    (gstin, supplier, number, kind, invoice_date, invoice_value, rcm, taxable, igst, cgst, sgst, cess,
     filing_period, filing_date, two_b_period, availability, actual_igst, actual_cgst, actual_sgst, actual_cess, reason) = map(value, fields)
    source = {"B2B-CDNR": "CDNR", "B2B-CDNRA": "CDNRA"}.get(sheet, sheet)
    document_type = "OTHER" if eco else ("CREDIT NOTE" if note and _note_kind(kind) == "credit" else "DEBIT NOTE" if note else "B2B")
    credit_note = document_type == "CREDIT NOTE"

    def face_amount(amount: object) -> float:
        number = _number(amount)
        return -abs(number) if credit_note else number

    actual = tuple(map(_number, (actual_igst, actual_cgst, actual_sgst, actual_cess)))
    original_kind = value(0) if sheet == "B2B-CDNRA" else ""
    unverified = _unverified_note_contribution(sheet, kind, original_kind, actual)
    if credit_note and not unverified:
        actual = tuple(-amount for amount in actual)
    supply_kind = value(4 if sheet == "B2B-CDNR" else 7) if note else kind
    ims_flag_index = {"B2BA": 15, "B2B-CDNR": 14, "B2B-CDNRA": 17, "ECOA": 14}.get(sheet)
    ims = {} if ims_flag_index is None else {
        f"IMS {head}": value(ims_flag_index + offset)
        for offset, head in enumerate(TAX_HEADS, 1)
    }
    original_number = row[1 if sheet == "B2B-CDNRA" else 0] if amendment else ""
    original_date = row[2 if sheet == "B2B-CDNRA" else 1] if amendment else None
    return {
        "Supplier GSTIN": str(gstin or "").strip().upper(), "Supplier name": str(supplier or "").strip(),
        "Invoice number": str(number or "").strip(), "Document type": document_type,
        "Invoice Date": _date(invoice_date) or invoice_date, "Invoice Value": face_amount(invoice_value),
        "Taxable value": face_amount(taxable),
        **dict(zip(TAX_HEADS, map(face_amount, (igst, cgst, sgst, cess)))),
        **dict(zip(ACTUAL_TAX_HEADS, actual)),
        **({UNVERIFIED_NOTE_SIGN: True} if unverified else {}),
        "source": source,
        "Period": _period(two_b_period), "Original document number": str(original_number or "").strip(),
        "Original document date": _date(original_date), "itcavl": str(availability or "").strip(), "rev": str(rcm or "").strip(),
        "8A Source Sheet": sheet, "8A 2B Period": _period(two_b_period), "8A Filing Period": str(filing_period or "").strip(),
        "8A Filing Date": _date(filing_date) or filing_date, "8A ITC Availability": str(availability or "").strip(),
        "8A RCM": str(rcm or "").strip(), "8A Reason": str(reason or "").strip(),
        "8A Amendment Status": "Amended" if amendment else "Original",
        "Supply Type": supply_kind, "Place of Supply": value(fields[5] + 1),
        "Note Type": kind if note else "", "Original Note Type": original_kind,
        "Whether ITC to be reduced (IMS)": value(ims_flag_index), **ims,
    }


def _map_legacy_row(sheet: str, row: tuple[object, ...]) -> dict[str, object]:
    # Older exports included a rate and a single period and lacked Actual ITC.
    if sheet == "B2B":
        layout, rate = (1, 2, 3, 4, 5, 6, 7, 8, 10, 11, 12, 13, 14, None, 15, 0, 16), 9
    elif sheet == "B2BA":
        layout, rate = (1, 2, 3, 4, 6, 5, 7, 8, 9, 10, 12, 13, 14, 15, 16,
                        None, None, None, None, None, None, 17, 0, 18), 11
    elif sheet == "CDNR":
        layout, rate = (1, 2, 5, 3, 4, 6, 7, 8, 9, 11, 12, 13, 14, 15,
                        None, None, None, None, None, None, 16, 0, 17), 10
    else:
        layout, rate = (1, 2, 3, 4, 5, 9, 6, 7, 8, 10, 11, 12, 14, 15, 16, 17, 18,
                        None, None, None, None, None, None, 19, 0, 20), 13
    modern = [row[index] if index is not None else None for index in layout] + [None] * (31 - len(layout))
    modern[{"B2B": 21, "B2BA": 28, "CDNR": 27, "CDNRA": 30}[sheet]] = row[{"B2B": 17, "B2BA": 19, "CDNR": 18, "CDNRA": 21}[sheet]]
    record = _map_row(f"B2B-{sheet}" if sheet.startswith("CDN") else sheet, tuple(modern))
    return {**record, **dict.fromkeys(ACTUAL_TAX_HEADS), "8A Source Sheet": sheet, "Rate": _optional_number(row[rate])}


def _unverified_note_contribution(sheet: str, kind: object, original_kind: object, amounts: tuple[float, ...]) -> bool:
    if sheet == "B2B-CDNR":
        return _note_kind(kind) == "credit" and any(amount < 0 for amount in amounts)
    if sheet != "B2B-CDNRA" or not any(amounts):
        return False
    return _note_kind(kind) != "debit" or _note_kind(original_kind) != "debit"


def _note_kind(value: object) -> str:
    label = str(value or "").strip().upper()
    if label in {"C", "CN", "CR", "CREDIT", "CREDIT NOTE"}:
        return "credit"
    if label in {"D", "DN", "DR", "DEBIT", "DEBIT NOTE"}:
        return "debit"
    return ""


def _generated(value: str) -> datetime | None:
    for pattern in ("%d/%m/%Y %H:%M:%S", "%d/%m/%Y"):
        try:
            return datetime.strptime(value, pattern)
        except ValueError:
            continue
    return None


def _value_after(ws, label: str) -> str:
    for row_number, row in enumerate(ws.iter_rows(values_only=True), start=1):
        if row_number > _MAX_ROWS or len(row) > _MAX_COLUMNS:
            raise ValueError("The GSTR 8A workbook exceeds the supported row or column limit.")
        for index, value in enumerate(row):
            if str(value or "").strip().lower() == label.lower() and index + 2 < len(row):
                return str(row[index + 2] or "").strip()
    return ""


def _period(value: object) -> str:
    text = str(value or "").strip().upper()
    match = re.fullmatch(r"([A-Z]{3})[- /]?(\d{2,4})", text)
    if not match:
        return text
    month = {name: index for index, name in enumerate(("JAN", "FEB", "MAR", "APR", "MAY", "JUN", "JUL", "AUG", "SEP", "OCT", "NOV", "DEC"), 1)}[match.group(1)]
    year = match.group(2)
    return f"{month:02d}{'20' + year if len(year) == 2 else year}"


def _date(value: object) -> date | None:
    if isinstance(value, datetime): return value.date()
    if isinstance(value, date): return value
    for pattern in ("%d-%m-%Y", "%d/%m/%Y", "%Y-%m-%d"):
        try: return datetime.strptime(str(value).strip(), pattern).date()
        except (ValueError, TypeError): pass
    return None


def _number(value: object) -> float:
    try: return float(value or 0)
    except (TypeError, ValueError): return 0.0


def _optional_number(value: object) -> float | None:
    return None if value in (None, "") else _number(value)
