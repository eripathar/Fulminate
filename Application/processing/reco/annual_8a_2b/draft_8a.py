"""Table 8A from the draft GSTR-9 PDF, for the Summary's portal check.

Only the client's canonical ``<client>/<FY>/GSTR9`` folder is read. Portal downloads and Annual Package
uploads both save the PDFs there, so a standalone reco and one run after an Annual Package see the same file.
A PDF is used only when its own content confirms the draft type, the financial year and the client GSTIN.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path

from Application.path_layout import client_dir
from Application.storage_paths import checked_path

from .adapter import TAX_HEADS

DRAFT_FOLDER = "GSTR9"
MAX_DRAFT_PDF_BYTES = 25 * 1024 * 1024  # same limit as GSTR-9 PDF uploads
_IST = timezone(timedelta(hours=5, minutes=30))
_FIELDS = {"IGST": "igst", "CGST": "cgst", "SGST": "sgst", "Cess": "cess"}


@dataclass(frozen=True)
class DraftTable8A:
    file_name: str
    heads: tuple[float, ...]  # TAX_HEADS order
    created: datetime | None  # India time


def _amount(value: object) -> float:
    return 0.0 if value in (None, "", "-") else float(str(value).replace(",", ""))


def pdf_created(path: Path) -> datetime | None:
    """The PDF's own creation stamp (``D:YYYYMMDDHHmmSS``, UTC when marked ``Z``), in India time."""
    import pdfplumber
    try:
        with pdfplumber.open(path) as pdf:
            stamp = str(pdf.metadata.get("CreationDate") or "")
        moment = datetime.strptime(stamp[2:16], "%Y%m%d%H%M%S")
    except Exception:
        return None
    return moment.replace(tzinfo=timezone.utc).astimezone(_IST).replace(tzinfo=None) if stamp[16:17] == "Z" else moment


def _read(path: Path, fy: str, gstin: str) -> DraftTable8A | str | None:
    """The draft's Table 8A, a reason it cannot be used, or None when the PDF is not a GSTR-9 draft."""
    from Application.processing.parsers.gstr9_pdf import parse_gstr9_pdf
    size = path.stat().st_size
    if not 0 < size <= MAX_DRAFT_PDF_BYTES:
        return "it is empty or larger than 25 MB"
    try:
        data = parse_gstr9_pdf(path, strict=False)
    except Exception:
        return None  # not a readable GSTR-9 PDF; other files may share the folder
    if data.get("document_type") != "draft":
        return None
    metadata = data.get("metadata") or {}
    if metadata.get("financial_year") != fy:
        return "it is for a different financial year"
    if str(metadata.get("gstin") or "").upper() != gstin.upper():
        return "it belongs to a different GSTIN"
    row = next((row for row in data.get("tables", {}).get("8", []) if row.get("id") == "8A"), None)
    if row is None:
        return "Table 8A was not found in it"
    try:
        heads = tuple(_amount(row["values"].get(_FIELDS[head])) for head in TAX_HEADS)
    except (TypeError, ValueError):
        return "its Table 8A amounts could not be read"
    return DraftTable8A(path.name, heads, pdf_created(path))


def find_draft_8a(base_dir: Path, gstin_folder: str, fy: str, gstin: str) -> tuple[DraftTable8A | None, str]:
    """Newest confirmed draft in the canonical folder, else (None, reason) when a draft PDF had to be skipped."""
    try:
        folder = checked_path(client_dir(base_dir, gstin_folder), fy, DRAFT_FOLDER)
        paths = [path for path in folder.glob("*.pdf") if path.is_file() and not path.is_symlink()] if folder.is_dir() else []
        paths.sort(key=lambda path: path.stat().st_mtime_ns, reverse=True)
    except (OSError, ValueError):
        return None, ""
    reason = ""
    for path in paths:
        try:
            result = _read(path, fy, gstin)
        except OSError:
            continue
        if isinstance(result, DraftTable8A):
            return result, ""
        if result and not reason:
            reason = f"GSTR-9 draft PDF {path.name} not used: {result}."
    return None, reason


def draft_source_note(draft: DraftTable8A, eight_a_generated: datetime | None) -> str:
    note = f"Portal Table 8A from GSTR-9 draft PDF {draft.file_name}"
    if draft.created:
        note += f", dated {draft.created:%d-%m-%Y}"
        if eight_a_generated and draft.created < eight_a_generated:
            note += f". Draft is older than the 8A file ({eight_a_generated:%d-%m-%Y})"
    return note + "."
