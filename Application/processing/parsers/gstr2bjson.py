"""
GSTR-2B JSON Parser

Parses GSTR-2B JSON files and flattens data directly to table rows.
Extracts metadata (GSTIN, period) from file content.
Includes ITC summary extraction and structural validation.

Usage:
    from Application.processing.parsers import flatten_gstr2b, extract_itcsumm
    
    # From dict
    rows = flatten_gstr2b(json_data)
    
    # From file
    rows = flatten_gstr2b_from_file(Path("path/to/gstr2b.json"))
"""

from __future__ import annotations

import copy
import json
import math
import re
from dataclasses import dataclass, field
from decimal import Decimal, ROUND_HALF_UP
from pathlib import Path
from typing import Dict, List, Optional, Any

from .exceptions import InvalidGSTR2BJsonError, PeriodExtractionError


# ---------------------------------------------------------------------------
# Constants
# ---------------------------------------------------------------------------

# All GSTR-2B sections to flatten
GSTR2B_SECTIONS = (
    "b2b",      # B2B supplies
    "b2ba",     # B2B amendments
    "cdnr",     # Credit/Debit notes (registered)
    "cdnra",    # CDNR amendments
    "isd",      # ISD credits
    "isda",     # ISD amendments
    "impg",     # Import of goods
    "impgsez",  # Import from SEZ
)


# ---------------------------------------------------------------------------
# Dataclasses
# ---------------------------------------------------------------------------

@dataclass
class GSTR2BRow:
    """Flattened row from GSTR-2B data."""
    period: str
    section: str
    gstin: str = ""  # Owner GSTIN
    # Supplier details
    supplier_gstin: str = ""
    trade_name: str = ""
    # Document details
    document_type: str = ""
    document_no: str = ""
    document_date: str = ""
    document_value: float = 0.0
    # Location
    place_of_supply: str = ""
    # Flags
    reverse_charge: str = ""
    itc_available: str = ""
    source_type: str = ""  # E-INVOICE, etc.
    # Tax details
    taxable_value: float = 0.0
    rate: float = 0.0
    igst: float = 0.0
    cgst: float = 0.0
    sgst: float = 0.0
    cess: float = 0.0
    # Note specific
    note_type: str = ""  # C=Credit, D=Debit
    # ISD specific
    isd_doctype: str = ""
    # Import specific
    port_code: str = ""
    boe_no: str = ""
    boe_date: str = ""


@dataclass
class GSTR2BMetadata:
    """Metadata extracted from GSTR-2B JSON."""
    gstin: str
    period: str  # MMYYYY format
    return_period: str = ""  # Original rtnprd value


@dataclass(frozen=True)
class TwoBComponents:
    """Components for All Other ITC (4A5) from GSTR-2B itcsumm."""
    b2b: Dict[str, float]
    b2ba: Dict[str, float]
    cdnr: Dict[str, float]
    cdnra: Dict[str, float]
    net: Dict[str, float]


@dataclass
class GSTR2BValidationResult:
    """Validation result for GSTR-2B data."""
    period: str
    is_valid: bool = True
    errors: List[str] = field(default_factory=list)
    warnings: List[str] = field(default_factory=list)
    section_totals: Dict[str, Dict[str, float]] = field(default_factory=dict)


@dataclass(frozen=True)
class GSTR2BDiagnostic:
    """A non-sensitive parse diagnostic for a portal 2B payload."""

    severity: str
    code: str
    period: str
    section: str
    field: str
    source_reference: str
    affected_rows: int
    message: str


@dataclass(frozen=True)
class GSTR2BFlattenResult:
    """Flattened rows together with skipped-row and coverage diagnostics."""

    rows: List[dict]
    diagnostics: List[GSTR2BDiagnostic]


@dataclass(frozen=True)
class GSTR2BPreparedPayload:
    """Supported, numerically valid portal data ready for downstream use."""

    payload: dict
    diagnostics: List[GSTR2BDiagnostic]


# ---------------------------------------------------------------------------
# Utility functions
# ---------------------------------------------------------------------------

def _to_float(value: Any) -> float:
    """Convert any value to float, handling None, strings, etc."""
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


def is_valid_portal_number(value: Any) -> bool:
    """Accept normal portal numeric forms without accepting silent coercions."""
    if value is None or (isinstance(value, str) and not value.strip()):
        return True
    if isinstance(value, bool):
        return False
    try:
        normalized = value.replace(",", "").strip() if isinstance(value, str) else value
        return math.isfinite(float(normalized))
    except (TypeError, ValueError, OverflowError):
        return False


def _payload_period(payload: dict) -> str:
    data = payload.get("data", {}) if isinstance(payload, dict) else {}
    return _extract_period_from_rtnprd(str(data.get("rtnprd") or payload.get("rtnprd") or "")) or ""


def _reference(supplier: dict, document: dict, *, number_key: str) -> str:
    supplier_gstin = str(supplier.get("ctin") or supplier.get("sgstin") or "").strip().upper()
    document_no = str(document.get(number_key) or document.get("docnum") or document.get("boenum") or "").strip()
    return " | ".join(part for part in (supplier_gstin, document_no) if part)


def _invalid_numeric_field(record: dict, fields: tuple[str, ...]) -> str:
    for field_name in fields:
        if field_name in record and not is_valid_portal_number(record.get(field_name)):
            return field_name
    return ""


_ITEM_NUMERIC_FIELDS = ("txval", "rt", "igst", "cgst", "sgst", "cess", "iamt", "camt", "samt", "csamt")
_DOCUMENT_NUMERIC_FIELDS = ("val", "ntval", "invoice_value", "note_value")
_ISD_NUMERIC_FIELDS = ("igst", "cgst", "sgst", "cess", "iamt", "camt", "samt", "csamt")


def _invalid_numeric_diagnostic(
    *, period: str, section: str, field_name: str, source_reference: str, affected_rows: int,
) -> GSTR2BDiagnostic:
    return GSTR2BDiagnostic(
        severity="error",
        code="invalid_numeric_value",
        period=period,
        section=section.upper(),
        field=field_name,
        source_reference=source_reference,
        affected_rows=affected_rows,
        message="A nonblank numeric portal field is invalid; the affected row was skipped.",
    )


def gstr2b_isd_document_key(supplier: dict) -> str:
    """Select the GSTN ISD collection, with a fallback for legacy files."""
    portal, legacy = supplier.get("doclist"), supplier.get("doc")
    if portal and legacy and portal != legacy:
        raise ValueError("Conflicting ISD document collections.")
    return "doclist" if portal or ("doclist" in supplier and not legacy) else "doc"


def _sanitize_supplier_documents(
    entries: Any,
    *,
    period: str,
    section: str,
    document_key: str | None,
    number_key: str,
    document_numeric_fields: tuple[str, ...] = _DOCUMENT_NUMERIC_FIELDS,
    item_numeric_fields: tuple[str, ...] = _ITEM_NUMERIC_FIELDS,
) -> tuple[list[dict], list[GSTR2BDiagnostic]]:
    cleaned_entries: list[dict] = []
    diagnostics: list[GSTR2BDiagnostic] = []
    if not isinstance(entries, list):
        return cleaned_entries, diagnostics
    for supplier in entries:
        if not isinstance(supplier, dict):
            continue
        cleaned_supplier = dict(supplier)
        if document_key is None:
            try:
                active_key = gstr2b_isd_document_key(supplier)
            except ValueError as exc:
                diagnostics.append(GSTR2BDiagnostic(
                    severity="warning", code="conflicting_document_collections", period=period,
                    section=section, field="doclist", source_reference="", affected_rows=0, message=str(exc),
                ))
                continue
            cleaned_supplier.pop("doc" if active_key == "doclist" else "doclist", None)
        else:
            active_key = document_key
        documents = supplier.get(active_key, [])
        if not isinstance(documents, list):
            continue
        cleaned_documents: list[dict] = []
        for document in documents:
            if not isinstance(document, dict):
                continue
            reference = _reference(supplier, document, number_key=number_key)
            bad_document_field = _invalid_numeric_field(document, document_numeric_fields)
            if bad_document_field:
                diagnostics.append(_invalid_numeric_diagnostic(
                    period=period, section=section, field_name=bad_document_field,
                    source_reference=reference, affected_rows=max(1, len(document.get("items") or [])),
                ))
                continue
            cleaned_document = dict(document)
            items = document.get("items")
            if isinstance(items, list) and items:
                cleaned_items: list[dict] = []
                for item in items:
                    if not isinstance(item, dict):
                        continue
                    bad_item_field = _invalid_numeric_field(item, item_numeric_fields)
                    if bad_item_field:
                        diagnostics.append(_invalid_numeric_diagnostic(
                            period=period, section=section, field_name=bad_item_field,
                            source_reference=reference, affected_rows=1,
                        ))
                        continue
                    cleaned_items.append(dict(item))
                if not cleaned_items:
                    continue
                cleaned_document["items"] = cleaned_items
            else:
                bad_item_field = _invalid_numeric_field(document, item_numeric_fields)
                if bad_item_field:
                    diagnostics.append(_invalid_numeric_diagnostic(
                        period=period, section=section, field_name=bad_item_field,
                        source_reference=reference, affected_rows=1,
                    ))
                    continue
            cleaned_documents.append(cleaned_document)
        if cleaned_documents:
            cleaned_supplier[active_key] = cleaned_documents
            cleaned_entries.append(cleaned_supplier)
    return cleaned_entries, diagnostics


def _sanitize_direct_entries(
    entries: Any,
    *,
    period: str,
    section: str,
    number_key: str,
    numeric_fields: tuple[str, ...],
) -> tuple[list[dict], list[GSTR2BDiagnostic]]:
    cleaned_entries: list[dict] = []
    diagnostics: list[GSTR2BDiagnostic] = []
    if not isinstance(entries, list):
        return cleaned_entries, diagnostics
    for entry in entries:
        if not isinstance(entry, dict):
            continue
        bad_field = _invalid_numeric_field(entry, numeric_fields)
        if bad_field:
            diagnostics.append(_invalid_numeric_diagnostic(
                period=period, section=section, field_name=bad_field,
                source_reference=_reference({}, entry, number_key=number_key), affected_rows=1,
            ))
            continue
        cleaned_entries.append(dict(entry))
    return cleaned_entries, diagnostics


def prepare_gstr2b_payload(json_data: dict) -> GSTR2BPreparedPayload:
    """Remove unsafe/unsupported records before any rows, totals, or matches use them."""
    payload = copy.deepcopy(json_data if isinstance(json_data, dict) else {})
    data = payload.get("data")
    if not isinstance(data, dict):
        return GSTR2BPreparedPayload(payload=payload, diagnostics=[])
    period = _payload_period(payload)
    diagnostics: list[GSTR2BDiagnostic] = []
    docdata = data.get("docdata")
    if not isinstance(docdata, dict):
        return GSTR2BPreparedPayload(payload=payload, diagnostics=diagnostics)

    cleaned_docdata: dict[str, list[dict]] = {}
    supplier_sections = {
        "b2b": ("inv", "inum"), "b2ba": ("inv", "inum"),
        "cdnr": ("nt", "ntnum"), "cdnra": ("nt", "ntnum"),
    }
    isd_sections = {"isd", "isda"}
    direct_sections = {"impg", "impgsez"}
    for section_name, entries in docdata.items():
        normalized_section = str(section_name or "").lower()
        if normalized_section not in GSTR2B_SECTIONS:
            if isinstance(entries, list) and entries:
                diagnostics.append(GSTR2BDiagnostic(
                    severity="warning", code="unsupported_nonempty_section", period=period,
                    section=str(section_name), field="", source_reference="", affected_rows=len(entries),
                    message="This nonempty GSTR-2B section is not supported and was excluded.",
                ))
            continue
        if normalized_section in supplier_sections:
            document_key, number_key = supplier_sections[normalized_section]
            cleaned, section_diagnostics = _sanitize_supplier_documents(
                entries, period=period, section=normalized_section, document_key=document_key, number_key=number_key,
            )
        elif normalized_section in isd_sections:
            cleaned, section_diagnostics = _sanitize_supplier_documents(
                entries, period=period, section=normalized_section, document_key=None, number_key="docnum",
                document_numeric_fields=_ISD_NUMERIC_FIELDS, item_numeric_fields=_ISD_NUMERIC_FIELDS,
            )
        else:
            cleaned, section_diagnostics = _sanitize_direct_entries(
                entries, period=period, section=normalized_section, number_key="boenum", numeric_fields=_ITEM_NUMERIC_FIELDS,
            )
        cleaned_docdata[normalized_section] = cleaned
        diagnostics.extend(section_diagnostics)
    data["docdata"] = cleaned_docdata

    rejected = data.pop("docRejdata", None)
    if isinstance(rejected, dict):
        for section_name, entries in rejected.items():
            if isinstance(entries, list) and entries:
                diagnostics.append(GSTR2BDiagnostic(
                    severity="warning", code="unsupported_nonempty_section", period=period,
                    section=f"docRejdata.{section_name}", field="", source_reference="", affected_rows=len(entries),
                    message="This rejected GSTR-2B section is not supported and was excluded.",
                ))
    return GSTR2BPreparedPayload(payload=payload, diagnostics=diagnostics)


def _round2(value: float) -> float:
    """Round to 2 decimals using half-up rounding (portal style)."""
    try:
        return float(Decimal(str(value)).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP))
    except Exception:
        return float(value)


def _extract_period_from_rtnprd(rtnprd: str) -> Optional[str]:
    """Extract period MMYYYY from 'rtnprd' field."""
    if not rtnprd:
        return None
    # Direct MMYYYY format
    if re.match(r"^(0[1-9]|1[0-2])(20\d{2})$", rtnprd):
        return rtnprd
    # YYYY-MM format
    m = re.match(r"^(20\d{2})-(0[1-9]|1[0-2])$", rtnprd)
    if m:
        return m.group(2) + m.group(1)
    return None


def gstr2b_note_direction(section: str, doc_type: object) -> int:
    section = section.upper()
    if section not in {"CDNR", "CDNRA", "ISD", "ISDA"}:
        return 0
    token = str(doc_type or "").strip().upper()
    if section in {"ISD", "ISDA"} and token == "ISDC":
        return -1
    if token in {"D", "DR", "DB", "DN", "DEBIT", "DEBIT NOTE"}:
        return 1
    return -1 if token in {"C", "CR", "CN", "CREDIT", "CREDIT NOTE"} else 0


def signed_gstr2b_amount(amount: float, direction: int) -> float:
    return direction * abs(amount) if direction else amount


def _has_value(v: Any) -> bool:
    """Check if value is non-empty."""
    if v is None:
        return False
    if isinstance(v, str) and not v.strip():
        return False
    if isinstance(v, (list, dict)) and not v:
        return False
    return True


# ---------------------------------------------------------------------------
# JSON loading
# ---------------------------------------------------------------------------

def _load_json(filepath: Path) -> dict:
    from Application.processing.source_files.read_files import load_source_json
    return load_source_json(filepath)


# ---------------------------------------------------------------------------
# Metadata extraction
# ---------------------------------------------------------------------------

def extract_metadata(json_data: dict) -> GSTR2BMetadata:
    """Extract GSTIN, period, and other metadata from GSTR-2B JSON.
    
    Args:
        json_data: Parsed GSTR-2B JSON dict
        
    Returns:
        GSTR2BMetadata with extracted values
        
    Raises:
        InvalidGSTR2BJsonError: If required fields missing
        PeriodExtractionError: If period cannot be extracted
    """
    data = json_data.get("data", {})
    
    gstin = str(data.get("gstin") or json_data.get("gstin") or "").strip().upper()
    if not gstin:
        raise InvalidGSTR2BJsonError("GSTIN not found in JSON")
    
    rtnprd = data.get("rtnprd") or json_data.get("rtnprd") or ""
    period = _extract_period_from_rtnprd(rtnprd)
    if not period:
        # Try fp field as fallback
        fp = data.get("fp") or json_data.get("fp") or ""
        period = _extract_period_from_rtnprd(fp)
    if not period:
        raise PeriodExtractionError(f"Cannot extract period from rtnprd='{rtnprd}'")
    
    return GSTR2BMetadata(
        gstin=gstin,
        period=period,
        return_period=rtnprd,
    )


def extract_metadata_from_file(filepath: Path) -> GSTR2BMetadata:
    """Extract metadata from a GSTR-2B JSON file path."""
    json_data = _load_json(filepath)
    return extract_metadata(json_data)


# ---------------------------------------------------------------------------
# ITC Summary extraction
# ---------------------------------------------------------------------------

def extract_itcsumm(json_data: dict) -> Optional[TwoBComponents]:
    """Extract 2B components for All Other ITC (4A5) from itcsumm.
    
    Parses the nested itcsumm.itcavl structure to extract:
    - B2B: Non-reverse-supply B2B amounts
    - B2BA: B2B amendments
    - CDNR: Credit/Debit notes
    - CDNRA: CDN amendments
    - NET: Computed net (B2B + B2BA - CDNR - CDNRA)
    
    Args:
        json_data: Parsed GSTR-2B JSON dict
        
    Returns:
        TwoBComponents with extracted values, or None if not available
    """
    itcavl = json_data.get("data", {}).get("itcsumm", {}).get("itcavl", {})
    if not isinstance(itcavl, dict):
        return None
    
    nonrevsup = itcavl.get("nonrevsup")
    if not isinstance(nonrevsup, dict):
        return None
    
    othersup = itcavl.get("othersup")
    if not isinstance(othersup, dict):
        othersup = {}
    
    def node_amounts(node: Any) -> Dict[str, float]:
        if not isinstance(node, dict):
            node = {}
        return {
            "Taxable": _round2(_to_float(node.get("txval"))),
            "IGST": _round2(_to_float(node.get("igst"))),
            "CGST": _round2(_to_float(node.get("cgst"))),
            "SGST": _round2(_to_float(node.get("sgst"))),
            "Cess": _round2(_to_float(node.get("cess"))),
        }
    
    b2b = node_amounts(nonrevsup.get("b2b"))
    b2ba = node_amounts(nonrevsup.get("b2ba"))
    cdnr = node_amounts(othersup.get("cdnr"))
    cdnra = node_amounts(othersup.get("cdnra"))
    
    # If detailed blocks absent but rolled-up totals exist, use those
    if (b2b["IGST"], b2b["CGST"], b2b["SGST"], b2b["Cess"]) == (0.0, 0.0, 0.0, 0.0):
        if any(k in nonrevsup for k in ("igst", "cgst", "sgst", "cess")):
            b2b = {
                "Taxable": _round2(_to_float(nonrevsup.get("txval"))),
                "IGST": _round2(_to_float(nonrevsup.get("igst"))),
                "CGST": _round2(_to_float(nonrevsup.get("cgst"))),
                "SGST": _round2(_to_float(nonrevsup.get("sgst"))),
                "Cess": _round2(_to_float(nonrevsup.get("cess"))),
            }
        else:
            return None
    
    # Prefer rolled non-reverse-supply totals (includes IMS effects)
    nonrev_total = {
        "IGST": _round2(_to_float(nonrevsup.get("igst"))),
        "CGST": _round2(_to_float(nonrevsup.get("cgst"))),
        "SGST": _round2(_to_float(nonrevsup.get("sgst"))),
        "Cess": _round2(_to_float(nonrevsup.get("cess"))),
    }
    has_nonrev_total = any(abs(nonrev_total[k]) > 0.0 for k in ("IGST", "CGST", "SGST", "Cess"))
    
    base_for_net = nonrev_total if has_nonrev_total else {
        "IGST": _round2(b2b["IGST"] + b2ba["IGST"]),
        "CGST": _round2(b2b["CGST"] + b2ba["CGST"]),
        "SGST": _round2(b2b["SGST"] + b2ba["SGST"]),
        "Cess": _round2(b2b["Cess"] + b2ba["Cess"]),
    }
    
    net = {
        "IGST": _round2(base_for_net["IGST"] - (cdnr["IGST"] + cdnra["IGST"])),
        "CGST": _round2(base_for_net["CGST"] - (cdnr["CGST"] + cdnra["CGST"])),
        "SGST": _round2(base_for_net["SGST"] - (cdnr["SGST"] + cdnra["SGST"])),
        "Cess": _round2(base_for_net["Cess"] - (cdnr["Cess"] + cdnra["Cess"])),
    }
    
    return TwoBComponents(b2b=b2b, b2ba=b2ba, cdnr=cdnr, cdnra=cdnra, net=net)


# ---------------------------------------------------------------------------
# Section totals computation
# ---------------------------------------------------------------------------

def _sum_section(entries: List[dict]) -> Dict[str, float]:
    """Sum tax fields from a list of entries."""
    totals = {"txval": 0.0, "igst": 0.0, "cgst": 0.0, "sgst": 0.0, "cess": 0.0}
    for entry in entries:
        if not isinstance(entry, dict):
            continue
        # Handle supplier → inv structure
        invs = entry.get("inv", [])
        if isinstance(invs, list):
            for inv in invs:
                if isinstance(inv, dict):
                    totals["txval"] += _to_float(inv.get("txval"))
                    totals["igst"] += _to_float(inv.get("igst") or inv.get("iamt"))
                    totals["cgst"] += _to_float(inv.get("cgst") or inv.get("camt"))
                    totals["sgst"] += _to_float(inv.get("sgst") or inv.get("samt"))
                    totals["cess"] += _to_float(inv.get("cess") or inv.get("csamt"))
        # Direct entry values
        else:
            totals["txval"] += _to_float(entry.get("txval"))
            totals["igst"] += _to_float(entry.get("igst") or entry.get("iamt"))
            totals["cgst"] += _to_float(entry.get("cgst") or entry.get("camt"))
            totals["sgst"] += _to_float(entry.get("sgst") or entry.get("samt"))
            totals["cess"] += _to_float(entry.get("cess") or entry.get("csamt"))
    return totals


def compute_section_totals(json_data: dict) -> Dict[str, Dict[str, float]]:
    """Compute section-wise totals from GSTR-2B JSON.
    
    Args:
        json_data: Parsed GSTR-2B JSON dict
        
    Returns:
        Dict mapping section name to totals dict
    """
    docdata = json_data.get("data", {}).get("docdata", {})
    totals: Dict[str, Dict[str, float]] = {}
    
    for section in GSTR2B_SECTIONS:
        section_data = docdata.get(section, [])
        if isinstance(section_data, list) and section_data:
            totals[section] = _sum_section(section_data)
    
    return totals


def compute_section_totals_from_file(filepath: Path) -> Dict[str, Dict[str, float]]:
    """Compute section totals from a GSTR-2B JSON file path."""
    return compute_section_totals(_load_json(filepath))


# ---------------------------------------------------------------------------
# Validation
# ---------------------------------------------------------------------------

def validate_structure(json_data: dict) -> List[str]:
    """Validate GSTR-2B JSON structure and return list of errors.
    
    Returns:
        List of error messages (empty if valid)
    """
    errors: List[str] = []
    
    data = json_data.get("data")
    if not isinstance(data, dict):
        errors.append("Missing or invalid 'data' object")
        return errors
    
    # Check required fields
    if not data.get("gstin") and not json_data.get("gstin"):
        errors.append("Missing required field: gstin")
    
    if not data.get("rtnprd") and not json_data.get("rtnprd"):
        errors.append("Missing required field: rtnprd (return period)")
    
    # Validate gstin format
    gstin = str(data.get("gstin") or json_data.get("gstin") or "").upper()
    if gstin and not re.match(r"^[0-9]{2}[A-Z]{5}[0-9]{4}[A-Z][A-Z0-9][Z][A-Z0-9]$", gstin):
        errors.append(f"Invalid GSTIN format: {gstin}")
    
    # Check docdata structure
    docdata = data.get("docdata")
    if docdata is not None and not isinstance(docdata, dict):
        errors.append("'docdata' should be a dict")

    for diagnostic in prepare_gstr2b_payload(json_data).diagnostics:
        if diagnostic.severity == "error":
            errors.append(f"{diagnostic.code}: {diagnostic.section}.{diagnostic.field}")
    
    return errors


def validate_totals(json_data: dict) -> GSTR2BValidationResult:
    """Validate GSTR-2B totals and return comprehensive validation result."""
    try:
        metadata = extract_metadata(json_data)
    except Exception as e:
        return GSTR2BValidationResult(
            period="",
            is_valid=False,
            errors=[str(e)],
        )
    
    prepared = prepare_gstr2b_payload(json_data)
    errors = validate_structure(json_data)
    warnings = [diagnostic.message for diagnostic in prepared.diagnostics if diagnostic.severity == "warning"]
    section_totals = compute_section_totals(prepared.payload)
    
    return GSTR2BValidationResult(
        period=metadata.period,
        is_valid=len(errors) == 0,
        errors=errors,
        warnings=warnings,
        section_totals=section_totals,
    )


# ---------------------------------------------------------------------------
# Flattening functions
# ---------------------------------------------------------------------------

def _flatten_b2b(docdata: dict, period: str, gstin: str) -> List[dict]:
    """Flatten B2B section (supplier → invoice → items)."""
    rows: List[dict] = []
    for supplier in docdata.get("b2b", []):
        if not isinstance(supplier, dict):
            continue
        ctin = supplier.get("ctin", "")
        trdnm = supplier.get("trdnm", "")
        for inv in supplier.get("inv", []):
            if not isinstance(inv, dict):
                continue
            base = {
                "period": period,
                "section": "B2B",
                "gstin": gstin,
                "supplier_gstin": ctin,
                "trade_name": trdnm,
                "document_type": "INV",
                "document_no": inv.get("inum", ""),
                "document_date": inv.get("dt", ""),
                "document_value": _to_float(inv.get("val", 0)),
                "place_of_supply": inv.get("pos", ""),
                "reverse_charge": inv.get("rev", ""),
                "itc_available": inv.get("itcavl", ""),
                "source_type": inv.get("srctyp", ""),
            }
            # Handle both items[] and flat format
            items = inv.get("items", [])
            if items:
                for item in items:
                    if not isinstance(item, dict):
                        continue
                    rows.append({
                        **base,
                        "taxable_value": _to_float(item.get("txval", 0)),
                        "rate": _to_float(item.get("rt", 0)),
                        "igst": _to_float(item.get("igst", 0)),
                        "cgst": _to_float(item.get("cgst", 0)),
                        "sgst": _to_float(item.get("sgst", 0)),
                        "cess": _to_float(item.get("cess", 0)),
                    })
            else:
                # Flat format: tax values on invoice directly
                rows.append({
                    **base,
                    "taxable_value": _to_float(inv.get("txval", 0)),
                    "rate": _to_float(inv.get("rt", 0)),
                    "igst": _to_float(inv.get("igst", 0)),
                    "cgst": _to_float(inv.get("cgst", 0)),
                    "sgst": _to_float(inv.get("sgst", 0)),
                    "cess": _to_float(inv.get("cess", 0)),
                })
    return rows


def _flatten_b2ba(docdata: dict, period: str, gstin: str) -> List[dict]:
    """Flatten B2B Amendments section."""
    rows: List[dict] = []
    for supplier in docdata.get("b2ba", []):
        if not isinstance(supplier, dict):
            continue
        ctin = supplier.get("ctin", "")
        trdnm = supplier.get("trdnm", "")
        for inv in supplier.get("inv", []):
            if not isinstance(inv, dict):
                continue
            base = {
                "period": period,
                "section": "B2BA",
                "gstin": gstin,
                "supplier_gstin": ctin,
                "trade_name": trdnm,
                "document_type": "INV_AMD",
                "document_no": inv.get("inum", ""),
                "document_date": inv.get("dt", ""),
                "document_value": _to_float(inv.get("val", 0)),
                "place_of_supply": inv.get("pos", ""),
                "itc_available": inv.get("itcavl", ""),
                "original_invoice_no": inv.get("oinum", ""),
                "original_invoice_date": inv.get("odt", ""),
            }
            items = inv.get("items", [])
            if items:
                for item in items:
                    if not isinstance(item, dict):
                        continue
                    rows.append({
                        **base,
                        "taxable_value": _to_float(item.get("txval", 0)),
                        "rate": _to_float(item.get("rt", 0)),
                        "igst": _to_float(item.get("igst", 0)),
                        "cgst": _to_float(item.get("cgst", 0)),
                        "sgst": _to_float(item.get("sgst", 0)),
                        "cess": _to_float(item.get("cess", 0)),
                    })
            else:
                rows.append({
                    **base,
                    "taxable_value": _to_float(inv.get("txval", 0)),
                    "rate": _to_float(inv.get("rt", 0)),
                    "igst": _to_float(inv.get("igst", 0)),
                    "cgst": _to_float(inv.get("cgst", 0)),
                    "sgst": _to_float(inv.get("sgst", 0)),
                    "cess": _to_float(inv.get("cess", 0)),
                })
    return rows


def _flatten_cdnr(docdata: dict, period: str, gstin: str) -> List[dict]:
    """Flatten CDNR (Credit/Debit Notes) section."""
    rows: List[dict] = []
    for supplier in docdata.get("cdnr", []):
        if not isinstance(supplier, dict):
            continue
        ctin = supplier.get("ctin", "")
        trdnm = supplier.get("trdnm", "")
        for nt in supplier.get("nt", []):
            if not isinstance(nt, dict):
                continue
            note_type = nt.get("typ") or nt.get("ntty", "")
            sign = gstr2b_note_direction("CDNR", note_type)
            base = {
                "period": period,
                "section": "CDNR",
                "gstin": gstin,
                "supplier_gstin": ctin,
                "trade_name": trdnm,
                "document_type": "CDN",
                "document_no": nt.get("ntnum", ""),
                "document_date": nt.get("dt", ""),
                "document_value": signed_gstr2b_amount(_to_float(nt.get("val", 0)), sign),
                "place_of_supply": nt.get("pos", ""),
                "reverse_charge": nt.get("rev", ""),
                "itc_available": nt.get("itcavl", ""),
                "note_type": note_type,
            }
            items = nt.get("items", [])
            if items:
                for item in items:
                    if not isinstance(item, dict):
                        continue
                    rows.append({
                        **base,
                        "taxable_value": signed_gstr2b_amount(_to_float(item.get("txval", 0)), sign),
                        "rate": _to_float(item.get("rt", 0)),
                        "igst": signed_gstr2b_amount(_to_float(item.get("igst", 0)), sign),
                        "cgst": signed_gstr2b_amount(_to_float(item.get("cgst", 0)), sign),
                        "sgst": signed_gstr2b_amount(_to_float(item.get("sgst", 0)), sign),
                        "cess": signed_gstr2b_amount(_to_float(item.get("cess", 0)), sign),
                    })
            else:
                rows.append({
                    **base,
                    "taxable_value": signed_gstr2b_amount(_to_float(nt.get("txval", 0)), sign),
                    "rate": _to_float(nt.get("rt", 0)),
                    "igst": signed_gstr2b_amount(_to_float(nt.get("igst", 0)), sign),
                    "cgst": signed_gstr2b_amount(_to_float(nt.get("cgst", 0)), sign),
                    "sgst": signed_gstr2b_amount(_to_float(nt.get("sgst", 0)), sign),
                    "cess": signed_gstr2b_amount(_to_float(nt.get("cess", 0)), sign),
                })
    return rows


def _flatten_cdnra(docdata: dict, period: str, gstin: str) -> List[dict]:
    """Flatten CDNR Amendments section."""
    rows: List[dict] = []
    for supplier in docdata.get("cdnra", []):
        if not isinstance(supplier, dict):
            continue
        ctin = supplier.get("ctin", "")
        trdnm = supplier.get("trdnm", "")
        for nt in supplier.get("nt", []):
            if not isinstance(nt, dict):
                continue
            note_type = nt.get("typ") or nt.get("ntty", "")
            sign = gstr2b_note_direction("CDNRA", note_type)
            base = {
                "period": period,
                "section": "CDNRA",
                "gstin": gstin,
                "supplier_gstin": ctin,
                "trade_name": trdnm,
                "document_type": "CDN_AMD",
                "document_no": nt.get("ntnum", ""),
                "document_date": nt.get("dt", ""),
                "document_value": signed_gstr2b_amount(_to_float(nt.get("val", 0)), sign),
                "place_of_supply": nt.get("pos", ""),
                "itc_available": nt.get("itcavl", ""),
                "note_type": note_type,
                "original_note_no": nt.get("ontnum", ""),
                "original_note_date": nt.get("odt", ""),
            }
            items = nt.get("items", [])
            if items:
                for item in items:
                    if not isinstance(item, dict):
                        continue
                    rows.append({
                        **base,
                        "taxable_value": signed_gstr2b_amount(_to_float(item.get("txval", 0)), sign),
                        "rate": _to_float(item.get("rt", 0)),
                        "igst": signed_gstr2b_amount(_to_float(item.get("igst", 0)), sign),
                        "cgst": signed_gstr2b_amount(_to_float(item.get("cgst", 0)), sign),
                        "sgst": signed_gstr2b_amount(_to_float(item.get("sgst", 0)), sign),
                        "cess": signed_gstr2b_amount(_to_float(item.get("cess", 0)), sign),
                    })
            else:
                rows.append({
                    **base,
                    "taxable_value": signed_gstr2b_amount(_to_float(nt.get("txval", 0)), sign),
                    "rate": _to_float(nt.get("rt", 0)),
                    "igst": signed_gstr2b_amount(_to_float(nt.get("igst", 0)), sign),
                    "cgst": signed_gstr2b_amount(_to_float(nt.get("cgst", 0)), sign),
                    "sgst": signed_gstr2b_amount(_to_float(nt.get("sgst", 0)), sign),
                    "cess": signed_gstr2b_amount(_to_float(nt.get("cess", 0)), sign),
                })
    return rows


def _flatten_isd(docdata: dict, period: str, gstin: str, *, section: str) -> List[dict]:
    """Flatten Input Service Distributor documents and their amendments."""
    rows: List[dict] = []
    amended = section == "isda"
    for supplier in docdata.get(section, []):
        for doc in supplier[gstr2b_isd_document_key(supplier)]:
            doc_type = doc.get("doctyp") or doc.get("isd_docty", "")
            sign = gstr2b_note_direction(section, doc_type)
            row = {
                "period": period,
                "section": section.upper(),
                "gstin": gstin,
                "supplier_gstin": supplier.get("ctin", ""),
                "trade_name": supplier.get("trdnm", ""),
                "document_type": "ISD_AMD" if amended else "ISD",
                "document_no": doc.get("docnum", ""),
                "document_date": doc.get("docdt", ""),
                "isd_doctype": doc_type,
                "itc_available": doc.get("itcelg") or doc.get("itcavl", ""),
                "taxable_value": 0.0,
                "igst": signed_gstr2b_amount(_to_float(doc.get("igst", doc.get("iamt"))), sign),
                "cgst": signed_gstr2b_amount(_to_float(doc.get("cgst", doc.get("camt"))), sign),
                "sgst": signed_gstr2b_amount(_to_float(doc.get("sgst", doc.get("samt"))), sign),
                "cess": signed_gstr2b_amount(_to_float(doc.get("cess", doc.get("csamt"))), sign),
            }
            if amended:
                row.update(original_doc_no=doc.get("odocnum", ""), original_doc_date=doc.get("odocdt", ""))
            rows.append(row)
    return rows


def _flatten_impg(docdata: dict, period: str, gstin: str) -> List[dict]:
    """Flatten Import of Goods section."""
    rows: List[dict] = []
    for entry in docdata.get("impg", []):
        if not isinstance(entry, dict):
            continue
        rows.append({
            "period": period,
            "section": "IMPG",
            "gstin": gstin,
            "document_type": "IMPG",
            "port_code": entry.get("portcd", ""),
            "boe_no": entry.get("boenum", ""),
            "boe_date": entry.get("boedt", ""),
            "itc_available": entry.get("itcavl", ""),
            "taxable_value": _to_float(entry.get("txval", 0)),
            "igst": _to_float(entry.get("igst", 0)),
            "cgst": 0.0,
            "sgst": 0.0,
            "cess": _to_float(entry.get("cess", 0)),
        })
    return rows


def _flatten_impgsez(docdata: dict, period: str, gstin: str) -> List[dict]:
    """Flatten Import from SEZ section."""
    rows: List[dict] = []
    for entry in docdata.get("impgsez", []):
        if not isinstance(entry, dict):
            continue
        rows.append({
            "period": period,
            "section": "IMPGSEZ",
            "gstin": gstin,
            "supplier_gstin": entry.get("sgstin", ""),
            "trade_name": entry.get("tdname", ""),
            "document_type": "IMPGSEZ",
            "document_no": entry.get("boenum", ""),
            "document_date": entry.get("boedt", ""),
            "itc_available": entry.get("itcavl", ""),
            "taxable_value": _to_float(entry.get("txval", 0)),
            "igst": _to_float(entry.get("igst", 0)),
            "cgst": 0.0,
            "sgst": 0.0,
            "cess": _to_float(entry.get("cess", 0)),
        })
    return rows


# ---------------------------------------------------------------------------
# Main flattening functions
# ---------------------------------------------------------------------------

def flatten_gstr2b_with_diagnostics(json_data: dict) -> GSTR2BFlattenResult:
    """Flatten supported GSTR-2B rows and retain all parse diagnostics."""
    prepared = prepare_gstr2b_payload(json_data)
    data = prepared.payload.get("data", {})
    docdata = data.get("docdata", {})
    gstin = str(data.get("gstin") or prepared.payload.get("gstin") or "").strip().upper()
    rtnprd = data.get("rtnprd") or prepared.payload.get("rtnprd") or ""
    period = _extract_period_from_rtnprd(rtnprd) or ""
    rows: List[dict] = []
    rows.extend(_flatten_b2b(docdata, period, gstin))
    rows.extend(_flatten_b2ba(docdata, period, gstin))
    rows.extend(_flatten_cdnr(docdata, period, gstin))
    rows.extend(_flatten_cdnra(docdata, period, gstin))
    rows.extend(_flatten_isd(docdata, period, gstin, section="isd"))
    rows.extend(_flatten_isd(docdata, period, gstin, section="isda"))
    rows.extend(_flatten_impg(docdata, period, gstin))
    rows.extend(_flatten_impgsez(docdata, period, gstin))
    return GSTR2BFlattenResult(rows=rows, diagnostics=prepared.diagnostics)


def flatten_gstr2b(json_data: dict) -> List[dict]:
    """Flatten GSTR-2B JSON to table rows.
    
    Extracts all sections (B2B, CDNR, ISD, IMPG, etc.)
    and returns a flat list of row dictionaries.
    
    Args:
        json_data: Parsed GSTR-2B JSON dict
        
    Returns:
        List of flattened row dictionaries with standardized columns
        
    Raises:
        InvalidGSTR2BJsonError: If JSON cannot be parsed
    """
    return flatten_gstr2b_with_diagnostics(json_data).rows


def flatten_gstr2b_from_file(filepath: Path) -> List[dict]:
    """Flatten GSTR-2B from a JSON file path.
    
    Args:
        filepath: Path to GSTR-2B JSON file
        
    Returns:
        List of flattened row dictionaries
        
    Raises:
        InvalidGSTR2BJsonError: If file cannot be read or parsed
    """
    json_data = _load_json(filepath)
    return flatten_gstr2b(json_data)


# ---------------------------------------------------------------------------
# Consolidated rows (for export compatibility)
# ---------------------------------------------------------------------------

def flatten_gstr2b_conso(json_data: dict, period: str = "") -> List[dict]:
    """Flatten GSTR-2B to consolidated export format.
    
    This format normalizes column names for Excel export compatibility.
    
    Args:
        json_data: Parsed GSTR-2B JSON dict
        period: Period override (uses metadata if empty)
        
    Returns:
        List of normalized row dictionaries
    """
    data = json_data.get("data", {})
    docdata = data.get("docdata", {})
    
    if not period:
        rtnprd = data.get("rtnprd") or json_data.get("rtnprd") or ""
        period = _extract_period_from_rtnprd(rtnprd) or ""
    
    rows: List[dict] = []
    
    for section_name, entries in docdata.items():
        if not isinstance(entries, list):
            continue
        if section_name.lower() in {"isd", "isda"}:
            entries, _ = _sanitize_supplier_documents(
                entries, period=period, section=section_name.lower(), document_key=None, number_key="docnum",
                document_numeric_fields=_ISD_NUMERIC_FIELDS, item_numeric_fields=_ISD_NUMERIC_FIELDS,
            )
        for entry in entries:
            if not isinstance(entry, dict):
                continue
            flattened = _flatten_entry_recursive(entry, prefix="")
            for rec in flattened:
                rows.append(_normalize_conso_row(section_name, period, rec))
    
    return rows


def _flatten_entry_recursive(obj: dict, prefix: str = "") -> List[dict]:
    """Recursively flatten nested dict/list structures."""
    scalar_part: Dict[str, Any] = {}
    child_lists: List[tuple[str, List[dict]]] = []
    
    for key, value in obj.items():
        full_key = f"{prefix}{key}"
        if isinstance(value, dict):
            nested = _flatten_entry_recursive(value, prefix=f"{full_key}.")
            if nested:
                scalar_part.update(nested[0])
        elif isinstance(value, list):
            if value and all(isinstance(item, dict) for item in value):
                child_lists.append((key, value))
            elif value:
                scalar_part[full_key] = json.dumps(value, ensure_ascii=False)
        else:
            scalar_part[full_key] = value
    
    if not child_lists:
        return [scalar_part]
    
    out: List[dict] = []
    for list_key, items in child_lists:
        for item in items:
            for nested in _flatten_entry_recursive(item, prefix=f"{prefix}{list_key}."):
                merged = dict(scalar_part)
                merged.update(nested)
                merged[f"{prefix}__line_group"] = list_key
                out.append(merged)
    return out


def _normalize_conso_row(section_name: str, period: str, raw: Dict[str, Any]) -> Dict[str, Any]:
    """Normalize flattened row to standard export columns."""
    def pick_value(candidates: List[str]) -> Any:
        cand_lower = [c.lower() for c in candidates]
        for key, value in raw.items():
            if not _has_value(value):
                continue
            lk = key.lower()
            for c in cand_lower:
                if lk == c or lk.endswith(f".{c}"):
                    return value
        return None
    
    supplier_gstin = pick_value(["ctin", "supplier_gstin", "gstin", "sgstin"])
    supplier_name = pick_value(["trdnm", "trade_name", "supplier_name", "name", "tdname"])
    invoice_no = pick_value(["inum", "oinum", "ntnum", "docnum", "boenum"])
    doc_type = pick_value(["typ", "ntty", "note_type", "doctype", "doc_type", "doctyp", "isd_docty", "__line_group"])
    invoice_date = pick_value(["dt", "idt", "nt_dt", "boedt", "odt", "docdt", "invdt"])
    
    sign = gstr2b_note_direction(section_name, doc_type)
    
    taxable = signed_gstr2b_amount(_to_float(pick_value(["txval", "taxable_value"])), sign)
    igst = signed_gstr2b_amount(_to_float(pick_value(["igst", "iamt"])), sign)
    cgst = signed_gstr2b_amount(_to_float(pick_value(["cgst", "camt"])), sign)
    sgst = signed_gstr2b_amount(_to_float(pick_value(["sgst", "samt"])), sign)
    cess = signed_gstr2b_amount(_to_float(pick_value(["cess", "csamt"])), sign)
    inv_val = signed_gstr2b_amount(_to_float(pick_value(["val", "invoice_value", "ntval", "note_value"])), sign)
    
    return {
        "Period": period,
        "source": section_name.upper(),
        "Supplier GSTIN": supplier_gstin or "",
        "Supplier name": supplier_name or "",
        "Invoice number": invoice_no or "",
        "Document type": doc_type or "",
        "Invoice Date": invoice_date or "",
        "Taxable value": taxable,
        "IGST": igst,
        "CGST": cgst,
        "SGST": sgst,
        "Cess": cess,
        "Invoice Value": inv_val,
    }


# ---------------------------------------------------------------------------
# Export-compatible flatten (returns dict keyed by sheet names)
# ---------------------------------------------------------------------------

def flatten_for_export(data: dict, period: str) -> Dict[str, List[dict]]:
    """Flatten GSTR-2B JSON into row dicts keyed by sheet name.
    
    This function is compatible with export.py's expected format.
    
    Args:
        data: Parsed GSTR-2B JSON dict
        period: Period string (MMYYYY)
        
    Returns:
        Dict with keys 'b2b', 'cdnr' containing lists of row dicts
    """
    rows: Dict[str, List[dict]] = {"b2b": [], "cdnr": []}
    docdata = data.get("data", {}).get("docdata", {})
    
    # ---- B2B ----
    for supplier in docdata.get("b2b", []):
        ctin = supplier.get("ctin", "")
        trdnm = supplier.get("trdnm", "")
        for inv in supplier.get("inv", []):
            base = {
                "Period": period,
                "Supplier_GSTIN": ctin,
                "Trade_Name": trdnm,
                "Invoice_No": inv.get("inum", ""),
                "Invoice_Date": inv.get("dt", ""),
                "Invoice_Value": inv.get("val", 0),
                "Place_of_Supply": inv.get("pos", ""),
                "Reverse_Charge": inv.get("rev", ""),
                "ITC_Available": inv.get("itcavl", ""),
            }
            if "items" in inv:
                # Older format: items array with rate
                for item in inv["items"]:
                    row = {
                        **base,
                        "Taxable_Value": item.get("txval", 0),
                        "Rate": item.get("rt", 0),
                        "IGST": item.get("igst", 0),
                        "CGST": item.get("cgst", 0),
                        "SGST": item.get("sgst", 0),
                        "Cess": item.get("cess", 0),
                    }
                    rows["b2b"].append(row)
            else:
                # Newer flat format: tax values on invoice directly
                row = {
                    **base,
                    "Taxable_Value": inv.get("txval", 0),
                    "Rate": 0,
                    "IGST": inv.get("igst", 0),
                    "CGST": inv.get("cgst", 0),
                    "SGST": inv.get("sgst", 0),
                    "Cess": inv.get("cess", 0),
                }
                rows["b2b"].append(row)
    
    # ---- CDNR ----
    for supplier in docdata.get("cdnr", []):
        ctin = supplier.get("ctin", "")
        trdnm = supplier.get("trdnm", "")
        for nt in supplier.get("nt", []):
            base = {
                "Period": period,
                "Supplier_GSTIN": ctin,
                "Trade_Name": trdnm,
                "Note_No": nt.get("ntnum", ""),
                "Note_Date": nt.get("dt", ""),
                "Note_Type": nt.get("typ", ""),
                "Note_Value": nt.get("val", 0),
                "Place_of_Supply": nt.get("pos", ""),
                "Reverse_Charge": nt.get("rev", ""),
                "ITC_Available": nt.get("itcavl", ""),
            }
            if "items" in nt:
                for item in nt["items"]:
                    row = {
                        **base,
                        "Taxable_Value": item.get("txval", 0),
                        "Rate": item.get("rt", 0),
                        "IGST": item.get("igst", 0),
                        "CGST": item.get("cgst", 0),
                        "SGST": item.get("sgst", 0),
                        "Cess": item.get("cess", 0),
                    }
                    rows["cdnr"].append(row)
            else:
                row = {
                    **base,
                    "Taxable_Value": nt.get("txval", 0),
                    "Rate": 0,
                    "IGST": nt.get("igst", 0),
                    "CGST": nt.get("cgst", 0),
                    "SGST": nt.get("sgst", 0),
                    "Cess": nt.get("cess", 0),
                }
                rows["cdnr"].append(row)
    
    return rows
