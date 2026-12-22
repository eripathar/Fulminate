"""Content validation for permanent GST originals, shared by saves and readers."""
from __future__ import annotations

from dataclasses import dataclass
import csv
import io
import json
from pathlib import Path
import re
from typing import TYPE_CHECKING
import zipfile

from Application.processing.clients.folders import extract_gstin_from_folder
from Application.processing.ingestion.gstr2b_files import inspect_gstr2b_json_payload
from .read_files import content_hash, read_source_bytes, source_bytes, validate_archive

if TYPE_CHECKING:
    from Application.processing.parsers.sysgen_record import SysGenFacts

ECRR_REQUIRED_HEADERS = ("itc claimed", "itc reversal", "itc reclaimed", "closing balance")


@dataclass(frozen=True)
class ValidatedFile:
    path: Path
    period: str
    return_type: str
    sha256: str
    size: int
    payload: dict | None = None
    sysgen: SysGenFacts | None = None
    preparation_status: str = ""


def load_gstr1_payload(content: bytes, *, zipped: bool) -> dict:
    if zipped:
        validate_archive(content, gstr1=True)
        with zipfile.ZipFile(io.BytesIO(content)) as archive:
            member = next(item for item in archive.infolist() if item.filename.lower().endswith(".json"))
            content = archive.read(member)
    payload = json.loads(content.decode("utf-8-sig"))
    if not isinstance(payload, dict):
        raise ValueError("The GSTR1 source must contain a JSON object.")
    return payload


def _check_identity(actual_client: str, actual_period: str, folder: str, period: str) -> None:
    expected = extract_gstin_from_folder(folder)
    if actual_client and expected and actual_client.upper() != expected.upper():
        raise ValueError("The source contents belong to another client.")
    if actual_period and period and actual_period != period:
        raise ValueError("The source contents belong to another return period.")


def _validate_source_file(
    path: Path, return_type: str, *, folder: str, period: str = "", content: bytes | None = None,
    sysgen_action: str = "", sysgen_lookup_only: bool = False, preparation_progress=None,
) -> ValidatedFile:
    path = Path(path).resolve()
    content = read_source_bytes(path) if content is None else content
    if not content:
        raise ValueError("The source file is empty.")
    kind = return_type.upper()
    suffix = path.suffix.lower()
    payload = None
    snapshot = None
    facts = None
    preparation_status = ""
    actual_client = actual_period = ""
    if kind == "GSTR1" and suffix in {".zip", ".json"}:
        payload = load_gstr1_payload(content, zipped=suffix == ".zip")
        from Application.processing.parsers import extract_gstr1_metadata
        archive_content = content
        if suffix == ".json":
            buffer = io.BytesIO()
            with zipfile.ZipFile(buffer, "w", compression=zipfile.ZIP_DEFLATED) as archive:
                archive.writestr("return.json", content)
            archive_content = buffer.getvalue()
        metadata = extract_gstr1_metadata(archive_content)
        actual_client, actual_period = metadata.gstin, metadata.period
    elif suffix == ".json":
        payload = json.loads(content.decode("utf-8-sig"))
        if not isinstance(payload, dict):
            raise ValueError("The return source must contain a JSON object.")
        if kind == "GSTR2B":
            details = inspect_gstr2b_json_payload(payload, filename=path.name)
            if details["classification"] == "invalid":
                raise ValueError("The file is not a supported GSTR2B return.")
            actual_client, actual_period = details["gstin"], details["period"]
            if not actual_client:
                raise ValueError("The GSTR2B source has no client identity.")
        elif kind == "GSTR3B":
            from Application.processing.parsers.gstr3bjson import extract_metadata
            data = payload.get("summary", {}).get("data") or payload.get("data") or payload
            normalized = dict(data)
            normalized.setdefault("rtnprd", data.get("ret_period") or payload.get("period") or "")
            metadata = extract_metadata(normalized)
            actual_client, actual_period = metadata.gstin, metadata.period
            data = payload.get("summary", {}).get("data") or payload.get("data") or payload
            if not any(key in data for key in ("sup_details", "itc_elg", "tax_pmt", "intr_ltfee")):
                raise ValueError("The file does not contain GSTR3B return sections.")
        elif kind == "GSTR2A":
            data = payload.get("data", payload)
            if not isinstance(data, dict):
                raise ValueError("The GSTR2A source has an invalid payload.")
            actual_client = str(data.get("gstin") or payload.get("gstin") or "")
            actual_period = str(data.get("rtnprd") or data.get("fp") or payload.get("fp") or "")
            if not actual_client or not actual_period:
                raise ValueError("The GSTR2A source has no client or period identity.")
        else:
            raise ValueError("This GST source does not support JSON files.")
    elif suffix == ".pdf":
        if not content.startswith(b"%PDF-") or b"%%EOF" not in content[-1024:]:
            raise ValueError("The PDF source is invalid or incomplete.")
        if kind == "GSTR3B":
            if sysgen_action or sysgen_lookup_only:
                from Application.processing.parsers.sysgen_preparation import PREPARATION
                from Application.processing.parsers.sysgen_record import SourceSnapshot
                snapshot = SourceSnapshot.from_bytes(content)
                if sysgen_lookup_only:
                    lookup = PREPARATION.store.lookup(path, snapshot)
                    facts, preparation_status = lookup.facts, lookup.status
                else:
                    facts = PREPARATION.prepare(
                        path, snapshot, action=sysgen_action or "source_selection", managed=bool(sysgen_action),
                        retry=sysgen_action in {"rescan", "rebuild"},
                        progress=preparation_progress or (lambda _: None),
                        publish_if=lambda result: result.matches(extract_gstin_from_folder(folder), period),
                    )
                if facts is not None:
                    if not facts.matches(extract_gstin_from_folder(folder), period):
                        if not sysgen_lookup_only or not period:
                            raise ValueError("The PDF identity does not match the selected SysGen return.")
                        facts, preparation_status = None, "identity_mismatch"
                    else:
                        actual_client, actual_period = facts.gstin, facts.period
                elif not period:
                    raise ValueError("SysGen source preparation is required to identify this return.")
            else:
                from Application.processing.parsers.gstr3bpdf import extract_metadata
                metadata = extract_metadata(path)
                actual_client, actual_period = metadata.gstin, metadata.period
        elif kind == "GSTR1":
            from Application.processing.parsers.gstr1pdf import extract_meta
            from Application.processing.validation.gstr1_pdf.artifacts import _period_from_pdf_metadata
            metadata = extract_meta(path)
            metadata["period"] = _period_from_pdf_metadata(metadata)
            actual_client = str(metadata.get("gstin") or "")
            actual_period = str(metadata.get("period") or "")
        elif kind != "GSTR2X":
            raise ValueError("This GST source does not support PDF files.")
    elif kind in {"EWB", "EINV"}:
        if suffix in {".zip", ".xlsx"}:
            validate_archive(content)
        from .outward_files import validate_outward_file
        validate_outward_file(path, kind)
    elif kind == "GSTR2B" and suffix == ".xlsx":
        validate_archive(content)
        import openpyxl
        workbook = openpyxl.load_workbook(io.BytesIO(content), read_only=True, data_only=True)
        workbook.close()
    elif kind in {"ECL", "ECRL", "ECRR"} and suffix == ".csv":
        text = content.decode("utf-8-sig")
        if kind == "ECRR":
            lowered = text.lower()
            if not re.search(r"s\.?\s*no\.?", lowered) or not all(header in lowered for header in ECRR_REQUIRED_HEADERS):
                raise ValueError("The ECRR source has no supported statement header.")
            for index, row in enumerate(csv.reader(io.StringIO(text))):
                if index >= 10:
                    break
                fields = [value.strip() for value in row]
                labels = [value.lower() for value in fields]
                if "gstin" in labels:
                    position = labels.index("gstin")
                    actual_client = fields[position + 1] if position + 1 < len(fields) else ""
                    break
            if not actual_client:
                raise ValueError("The ECRR source has no client identity.")
        else:
            if "," not in text or "ledger" not in text.lower():
                raise ValueError("The ledger source has no supported ledger header.")
            match = re.search(r"GSTIN\s*[,;:]\s*([A-Z0-9]{15})", text, re.IGNORECASE)
            actual_client = match.group(1) if match else ""
    else:
        raise ValueError("The file format is not supported for this GST source.")
    _check_identity(actual_client, actual_period, folder, period)
    digest = snapshot.sha256 if snapshot is not None else content_hash(content)
    return ValidatedFile(path, actual_period or period, kind, digest, len(content), payload, facts, preparation_status)


def validate_source_file(path: Path, return_type: str, *, folder: str, period: str = "", content: bytes | None = None,
                         sysgen_action: str = "", sysgen_lookup_only: bool = False, preparation_progress=None) -> ValidatedFile:
    from Application.processing.parsers.exceptions import GSTRParseError
    from .pdf_validation import current_pdf_validations
    try:
        original = read_source_bytes(path) if content is None else content
        cache = current_pdf_validations() if Path(path).suffix.lower() == ".pdf" and not (sysgen_action or sysgen_lookup_only) else None
        key = (Path(path).resolve(), return_type.upper(), folder, period, content_hash(original)) if cache is not None else None
        if cache is not None:
            cached = cache.get(key)
            if cached is not None:
                return cached
        with source_bytes(path, original):
            result = _validate_source_file(path, return_type, folder=folder, period=period, content=original,
                                           sysgen_action=sysgen_action, sysgen_lookup_only=sysgen_lookup_only,
                                           preparation_progress=preparation_progress)
        if cache is not None:
            cache.put(key, result)
        return result
    except (GSTRParseError, zipfile.BadZipFile, RuntimeError) as exc:
        raise ValueError("The GST source is invalid or unsupported. Check the original file.") from exc
