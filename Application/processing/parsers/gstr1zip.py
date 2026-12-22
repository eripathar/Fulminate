"""
GSTR-1 ZIP Parser

Parses GSTR-1 ZIP files and flattens data directly to table rows.
Extracts metadata (GSTIN, period) from file content.
Includes structural validation and section totals computation.

Usage:
    from Application.processing.parsers import flatten_gstr1, extract_gstr1_metadata
    
    # From bytes
    rows = flatten_gstr1(zip_bytes)
    
    # From file
    rows = flatten_gstr1_from_file(Path("path/to/gstr1.zip"))
"""

from __future__ import annotations

import io
import json
import re
import zipfile
from dataclasses import dataclass, field
from decimal import Decimal, ROUND_HALF_UP
from Application.processing.source_files.gstr1_sets import parser_bytes as read_source_bytes
from Application.processing.source_files.read_files import ArchiveSafetyError, validate_archive
from pathlib import Path
from typing import Dict, List, Optional, Any

from .exceptions import InvalidGSTR1ZipError, GSTINMismatchError, PeriodExtractionError
from .gstr1_hsn import hsn_entries


# ---------------------------------------------------------------------------
# Constants
# ---------------------------------------------------------------------------

FIELDS = ("txval", "iamt", "camt", "samt", "csamt")

# All GSTR-1 sections to flatten
GSTR1_SECTIONS = (
    "b2b",      # B2B invoices (registered recipients)
    "b2ba",     # B2B amendments
    "b2cl",     # B2C Large (inter-state, value > 2.5L)
    "b2cla",    # B2C Large amendments
    "b2cs",     # B2C Small (summary)
    "b2csa",    # B2C Small amendments
    "cdnr",     # Credit/Debit notes (registered)
    "cdnra",    # CDNR amendments
    "cdnur",    # Credit/Debit notes (unregistered)
    "cdnura",   # CDNUR amendments
    "exp",      # Exports
    "expa",     # Export amendments
    "at",       # Advance received (tax rate wise)
    "ata",      # Advance amendments
    "atadj",    # Advance adjusted
    "atadja",   # Advance adjusted amendments
    "nil",      # Nil rated supplies
    "hsn",      # HSN summary
    "doc_issue",  # Document issued summary
)

# Document issued summary: portal doc_num -> human-readable label
_DOC_NATURE_LABELS: Dict[int, str] = {
    1: "Invoice for outward supply",
    2: "Invoice for inward supply from unregistered person",
    3: "Revised Invoice",
    4: "Debit Note",
    5: "Credit Note",
    6: "Receipt voucher",
    7: "Payment Voucher",
    8: "Refund voucher",
    9: "Delivery Challan for job work",
    10: "Delivery Challan for supply on approval",
    11: "Delivery Challan in case of liquid gas",
    12: "Delivery Challan in cases other than by way of supply",
}

# Default outward sections for non-HSN outward-by-rate aggregation (inverted refund)
_OUTWARD_RATE_SECTIONS_DEFAULT = (
    "B2B",
    "B2BA",
    "B2CL",
    "B2CLA",
    "B2CS",
    "B2CSA",
    "AT",
    "ATA",
    "ATADJ",
    "ATADJA",
    "CDNR",
    "CDNRA",
    "CDNUR",
    "CDNURA",
)

_SECTION_RATE_SIGN = {
    "B2B": 1.0,
    "B2BA": 1.0,
    "B2CL": 1.0,
    "B2CLA": 1.0,
    "B2CS": 1.0,
    "B2CSA": 1.0,
    "AT": 1.0,
    "ATA": 1.0,
    "ATADJ": -1.0,
    "ATADJA": -1.0,
    "CDNR": 1.0,
    "CDNRA": 1.0,
    "CDNUR": 1.0,
    "CDNURA": 1.0,
    "EXP": 1.0,
    "EXPA": 1.0,
}


# ---------------------------------------------------------------------------
# Dataclasses
# ---------------------------------------------------------------------------

@dataclass
class GSTR1Row:
    """Flattened row from GSTR-1 data."""
    period: str
    section: str
    gstin: str = ""  # Owner GSTIN
    # Recipient/Counterparty
    recipient_gstin: str = ""
    trade_name: str = ""
    # Document details
    document_type: str = ""  # INV, CDN, EXP, etc.
    document_no: str = ""
    document_date: str = ""
    document_value: float = 0.0
    # Location
    place_of_supply: str = ""
    # Flags
    reverse_charge: str = ""
    invoice_type: str = ""
    ecommerce_gstin: str = ""
    # Tax details
    taxable_value: float = 0.0
    rate: float = 0.0
    igst: float = 0.0
    cgst: float = 0.0
    sgst: float = 0.0
    cess: float = 0.0
    # HSN specific
    hsn_code: str = ""
    description: str = ""
    uqc: str = ""
    quantity: float = 0.0
    # Export specific
    export_type: str = ""
    shipping_bill_no: str = ""
    shipping_bill_date: str = ""
    port_code: str = ""
    # Note specific
    note_type: str = ""  # C=Credit, D=Debit
    # Nil/Exempt specific
    nil_amount: float = 0.0
    exempt_amount: float = 0.0
    nongst_amount: float = 0.0


@dataclass
class GSTR1Metadata:
    """Metadata extracted from GSTR-1 ZIP."""
    gstin: str
    period: str  # MMYYYY format
    financial_year: str = ""
    json_filename: str = ""


@dataclass
class GSTR1ValidationResult:
    """Validation result for GSTR-1 data."""
    period: str
    is_valid: bool = True
    errors: List[str] = field(default_factory=list)
    warnings: List[str] = field(default_factory=list)
    section_totals: Dict[str, Dict[str, float]] = field(default_factory=dict)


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


def _round2(value: float) -> float:
    """Round to 2 decimals using half-up rounding (portal style)."""
    try:
        return float(Decimal(str(value)).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP))
    except Exception:
        return float(value)


def _normalize_rate_key(rate: Any) -> float:
    """Normalize a GST rate key to rounded float, coercing invalid values to 0.0."""
    return _round2(_to_float(rate))


def _extract_period_from_fp(fp: str) -> Optional[str]:
    """Extract period MMYYYY from 'fp' field (may be MMYYYY or YYYY-MM)."""
    if not fp:
        return None
    # Direct MMYYYY format
    if re.match(r"^(0[1-9]|1[0-2])(20\d{2})$", fp):
        return fp
    # YYYY-MM format
    m = re.match(r"^(20\d{2})-(0[1-9]|1[0-2])$", fp)
    if m:
        return m.group(2) + m.group(1)
    return None


def _note_type_sign(note_type: Any) -> int:
    """Get sign for note type: +1 for debit, -1 for credit."""
    token = str(note_type or "").strip().upper()
    if not token:
        return -1  # Default to credit note behavior
    if token.startswith("D") or "DEBIT" in token:
        return 1
    if token.startswith("C") or "CREDIT" in token:
        return -1
    return -1


# ---------------------------------------------------------------------------
# ZIP operations
# ---------------------------------------------------------------------------

def _extract_json_from_zip(zip_data: bytes) -> tuple[dict, str]:
    """Extract and parse the first JSON file from ZIP bytes.
    
    Returns:
        Tuple of (parsed dict, json filename)
    
    Raises:
        InvalidGSTR1ZipError: If ZIP is invalid or contains no JSON
    """
    validate_archive(zip_data, gstr1=True)
    try:
        with zipfile.ZipFile(io.BytesIO(zip_data), "r") as zf:
            json_names = [n for n in zf.namelist() if n.lower().endswith(".json")]
            if not json_names:
                raise InvalidGSTR1ZipError("No JSON file found inside ZIP")
            json_name = json_names[0]
            with zf.open(json_name) as jf:
                data = json.load(jf)
            return data, json_name
    except zipfile.BadZipFile as e:
        raise InvalidGSTR1ZipError(f"Corrupt ZIP file: {e}") from e
    except json.JSONDecodeError as e:
        raise InvalidGSTR1ZipError(f"Invalid JSON in ZIP: {e}") from e


def _extract_json_from_zip_file(filepath: Path) -> tuple[dict, str]:
    """Extract and parse the first JSON file from a ZIP file path.
    
    Returns:
        Tuple of (parsed dict, json filename)
    
    Raises:
        InvalidGSTR1ZipError: If file cannot be read or is invalid
    """
    try:
        zip_data = read_source_bytes(filepath)
    except ArchiveSafetyError:
        raise
    except Exception as e:
        raise InvalidGSTR1ZipError(f"Cannot read file: {e}", path=str(filepath)) from e
    
    try:
        data, json_name = _extract_json_from_zip(zip_data)
        return data, json_name
    except InvalidGSTR1ZipError as e:
        e.path = str(filepath)
        raise


# ---------------------------------------------------------------------------
# Public JSON loaders (backward compatibility)
# ---------------------------------------------------------------------------

def load_json_from_zip(filepath: Path) -> dict:
    """Load and parse the first JSON file inside a GSTR-1 ZIP file.
    
    This is a convenience function that returns just the parsed dict.
    
    Args:
        filepath: Path to GSTR-1 ZIP file
        
    Returns:
        Parsed JSON dict
        
    Raises:
        InvalidGSTR1ZipError: If ZIP is invalid or contains no JSON
    """
    data, _ = _extract_json_from_zip_file(filepath)
    return data


def load_json_from_zip_bytes(payload: bytes) -> dict:
    """Load and parse the first JSON file inside a GSTR-1 ZIP payload (bytes).
    
    This is a convenience function that returns just the parsed dict.
    
    Args:
        payload: ZIP file content as bytes
        
    Returns:
        Parsed JSON dict
        
    Raises:
        InvalidGSTR1ZipError: If ZIP is invalid or contains no JSON
    """
    data, _ = _extract_json_from_zip(payload)
    return data


# ---------------------------------------------------------------------------
# Metadata extraction
# ---------------------------------------------------------------------------

def extract_metadata(zip_data: bytes) -> GSTR1Metadata:
    """Extract GSTIN, period, and other metadata from GSTR-1 ZIP.
    
    Args:
        zip_data: ZIP file as bytes
        
    Returns:
        GSTR1Metadata with extracted values
        
    Raises:
        InvalidGSTR1ZipError: If ZIP cannot be parsed
        PeriodExtractionError: If period cannot be extracted
    """
    data, json_name = _extract_json_from_zip(zip_data)
    
    gstin = str(data.get("gstin") or "").strip().upper()
    if not gstin:
        raise InvalidGSTR1ZipError("GSTIN not found in JSON")
    
    fp = data.get("fp", "")
    period = _extract_period_from_fp(fp)
    if not period:
        raise PeriodExtractionError(f"Cannot extract period from fp='{fp}'")
    
    fy = data.get("fy", "")
    
    return GSTR1Metadata(
        gstin=gstin,
        period=period,
        financial_year=fy,
        json_filename=json_name,
    )


def extract_metadata_from_file(filepath: Path) -> GSTR1Metadata:
    """Extract metadata from a GSTR-1 ZIP file path."""
    zip_data = read_source_bytes(filepath)
    metadata = extract_metadata(zip_data)
    return metadata


# ---------------------------------------------------------------------------
# Verification
# ---------------------------------------------------------------------------

def verify_zip(filepath: Path) -> bool:
    """Quick integrity check for GSTR-1 ZIP file.
    
    Checks:
    - File exists and is readable
    - Is a valid ZIP file
    - Contains at least one JSON file
    - JSON is parseable
    
    Returns:
        True if valid, False otherwise
    """
    if not filepath.exists():
        return False
    
    try:
        _extract_json_from_zip_file(filepath)
        return True
    except Exception:
        return False


# ---------------------------------------------------------------------------
# Section totals computation
# ---------------------------------------------------------------------------

def sum_fields_recursive(node: Any) -> Dict[str, float]:
    """Recursively sum tax fields (txval, iamt, camt, samt, csamt) from nested structure."""
    totals = {k: 0.0 for k in FIELDS}
    if isinstance(node, dict):
        for key, value in node.items():
            if key in totals:
                totals[key] += _to_float(value)
            child = sum_fields_recursive(value)
            for f in FIELDS:
                totals[f] += child[f]
    elif isinstance(node, list):
        for item in node:
            child = sum_fields_recursive(item)
            for f in FIELDS:
                totals[f] += child[f]
    return totals


def compute_section_totals(zip_data: bytes) -> Dict[str, Dict[str, float]]:
    """Compute section-wise totals from GSTR-1 ZIP.
    
    Args:
        zip_data: ZIP file as bytes
        
    Returns:
        Dict mapping section name to totals dict with keys: txval, iamt, camt, samt, csamt
    """
    data, _ = _extract_json_from_zip(zip_data)
    
    totals: Dict[str, Dict[str, float]] = {}
    
    # Standard sections - direct sum
    for section in ("b2b", "b2ba", "b2cl", "b2cla", "b2cs", "b2csa", 
                    "exp", "expa", "at", "ata", "atadj", "atadja"):
        section_data = data.get(section, [])
        if section_data:
            totals[section] = sum_fields_recursive(section_data)
    
    # Credit/Debit notes need sign handling
    for section in ("cdnr", "cdnra", "cdnur", "cdnura"):
        section_data = data.get(section, [])
        if section_data:
            # For notes, we compute absolute totals
            totals[section] = sum_fields_recursive(section_data)
    
    # Nil rated
    nil_data = data.get("nil", {})
    if nil_data:
        inv_list = nil_data.get("inv", [])
        nil_total = {"txval": 0.0, "iamt": 0.0, "camt": 0.0, "samt": 0.0, "csamt": 0.0}
        for inv in inv_list:
            if isinstance(inv, dict):
                nil_total["txval"] += _to_float(inv.get("expt_amt", 0))
                nil_total["txval"] += _to_float(inv.get("nil_amt", 0))
                nil_total["txval"] += _to_float(inv.get("ngsup_amt", 0))
        totals["nil"] = nil_total
    
    # HSN
    hsn_data = data.get("hsn", {})
    if hsn_data:
        hsn_list = hsn_data.get("data", [])
        if not hsn_list:
            hsn_list = hsn_data.get("hsn_b2b", [])
        totals["hsn"] = sum_fields_recursive(hsn_list)
    
    return totals


def compute_section_totals_from_file(filepath: Path) -> Dict[str, Dict[str, float]]:
    """Compute section totals from a GSTR-1 ZIP file path."""
    return compute_section_totals(read_source_bytes(filepath))


# ---------------------------------------------------------------------------
# Validation
# ---------------------------------------------------------------------------

def validate_structure(zip_data: bytes) -> List[str]:
    """Validate GSTR-1 ZIP structure and return list of errors.
    
    Checks:
    - Required fields present (gstin, fp)
    - Section structures are valid
    
    Returns:
        List of error messages (empty if valid)
    """
    errors: List[str] = []
    
    try:
        data, _ = _extract_json_from_zip(zip_data)
    except InvalidGSTR1ZipError as e:
        return [str(e)]
    
    # Check required fields
    if not data.get("gstin"):
        errors.append("Missing required field: gstin")
    
    if not data.get("fp"):
        errors.append("Missing required field: fp (filing period)")
    
    # Validate gstin format
    gstin = str(data.get("gstin", "")).upper()
    if gstin and not re.match(r"^[0-9]{2}[A-Z]{5}[0-9]{4}[A-Z][A-Z0-9][Z][A-Z0-9]$", gstin):
        errors.append(f"Invalid GSTIN format: {gstin}")
    
    # Check section structures
    for section in ("b2b", "b2cl", "cdnr", "cdnur", "exp"):
        section_data = data.get(section)
        if section_data is not None and not isinstance(section_data, list):
            errors.append(f"Section '{section}' should be a list, got {type(section_data).__name__}")
    
    return errors


def validate_totals(zip_data: bytes, tolerance: float = 1.0) -> GSTR1ValidationResult:
    """Validate GSTR-1 totals and return comprehensive validation result.
    
    Args:
        zip_data: ZIP file as bytes
        tolerance: Allowed difference for matching (default 1.0)
        
    Returns:
        GSTR1ValidationResult with validation status and details
    """
    try:
        metadata = extract_metadata(zip_data)
    except Exception as e:
        return GSTR1ValidationResult(
            period="",
            is_valid=False,
            errors=[str(e)],
        )
    
    errors = validate_structure(zip_data)
    section_totals = compute_section_totals(zip_data)
    
    return GSTR1ValidationResult(
        period=metadata.period,
        is_valid=len(errors) == 0,
        errors=errors,
        section_totals=section_totals,
    )


# ---------------------------------------------------------------------------
# Flattening functions
# ---------------------------------------------------------------------------

def _flatten_b2b(data: dict, period: str, gstin: str) -> List[dict]:
    """Flatten B2B section (recipient → invoice → items)."""
    rows: List[dict] = []
    for recipient in data.get("b2b", []):
        if not isinstance(recipient, dict):
            continue
        ctin = recipient.get("ctin", "")
        for inv in recipient.get("inv", []):
            if not isinstance(inv, dict):
                continue
            base = {
                "period": period,
                "section": "B2B",
                "gstin": gstin,
                "recipient_gstin": ctin,
                "document_type": "INV",
                "document_no": inv.get("inum", ""),
                "document_date": inv.get("idt", ""),
                "document_value": _to_float(inv.get("val", 0)),
                "place_of_supply": inv.get("pos", ""),
                "reverse_charge": inv.get("rchrg", ""),
                "invoice_type": inv.get("inv_typ", ""),
                "ecommerce_gstin": inv.get("etin", ""),
            }
            items = inv.get("itms", [])
            if not items:
                # No items, create single row with invoice-level values
                rows.append({
                    **base,
                    "taxable_value": _to_float(inv.get("txval", 0)),
                    "rate": _to_float(inv.get("rt", 0)),
                    "igst": _to_float(inv.get("iamt", 0)),
                    "cgst": _to_float(inv.get("camt", 0)),
                    "sgst": _to_float(inv.get("samt", 0)),
                    "cess": _to_float(inv.get("csamt", 0)),
                })
            else:
                for itm in items:
                    det = itm.get("itm_det", {}) if isinstance(itm, dict) else {}
                    rows.append({
                        **base,
                        "taxable_value": _to_float(det.get("txval", 0)),
                        "rate": _to_float(det.get("rt", 0)),
                        "igst": _to_float(det.get("iamt", 0)),
                        "cgst": _to_float(det.get("camt", 0)),
                        "sgst": _to_float(det.get("samt", 0)),
                        "cess": _to_float(det.get("csamt", 0)),
                    })
    return rows


def _flatten_b2ba(data: dict, period: str, gstin: str) -> List[dict]:
    """Flatten B2B Amendments section."""
    rows: List[dict] = []
    for recipient in data.get("b2ba", []):
        if not isinstance(recipient, dict):
            continue
        ctin = recipient.get("ctin", "")
        for inv in recipient.get("inv", []):
            if not isinstance(inv, dict):
                continue
            base = {
                "period": period,
                "section": "B2BA",
                "gstin": gstin,
                "recipient_gstin": ctin,
                "document_type": "INV_AMD",
                "document_no": inv.get("inum", ""),
                "document_date": inv.get("idt", ""),
                "document_value": _to_float(inv.get("val", 0)),
                "place_of_supply": inv.get("pos", ""),
                "reverse_charge": inv.get("rchrg", ""),
                "invoice_type": inv.get("inv_typ", ""),
                # Original values
                "original_invoice_no": inv.get("oinum", ""),
                "original_invoice_date": inv.get("oidt", ""),
            }
            for itm in inv.get("itms", []):
                det = itm.get("itm_det", {}) if isinstance(itm, dict) else {}
                rows.append({
                    **base,
                    "taxable_value": _to_float(det.get("txval", 0)),
                    "rate": _to_float(det.get("rt", 0)),
                    "igst": _to_float(det.get("iamt", 0)),
                    "cgst": _to_float(det.get("camt", 0)),
                    "sgst": _to_float(det.get("samt", 0)),
                    "cess": _to_float(det.get("csamt", 0)),
                })
    return rows


def _flatten_b2cl(data: dict, period: str, gstin: str) -> List[dict]:
    """Flatten B2C Large section (inter-state, value > 2.5L)."""
    rows: List[dict] = []
    for pos_group in data.get("b2cl", []):
        if not isinstance(pos_group, dict):
            continue
        pos = pos_group.get("pos", "")
        for inv in pos_group.get("inv", []):
            if not isinstance(inv, dict):
                continue
            base = {
                "period": period,
                "section": "B2CL",
                "gstin": gstin,
                "document_type": "INV",
                "document_no": inv.get("inum", ""),
                "document_date": inv.get("idt", ""),
                "document_value": _to_float(inv.get("val", 0)),
                "place_of_supply": pos,
                "ecommerce_gstin": inv.get("etin", ""),
            }
            for itm in inv.get("itms", []):
                det = itm.get("itm_det", {}) if isinstance(itm, dict) else {}
                rows.append({
                    **base,
                    "taxable_value": _to_float(det.get("txval", 0)),
                    "rate": _to_float(det.get("rt", 0)),
                    "igst": _to_float(det.get("iamt", 0)),
                    "cgst": 0.0,
                    "sgst": 0.0,
                    "cess": _to_float(det.get("csamt", 0)),
                })
    return rows


def _flatten_b2cla(data: dict, period: str, gstin: str) -> List[dict]:
    """Flatten B2C Large Amendments section."""
    rows: List[dict] = []
    for pos_group in data.get("b2cla", []):
        if not isinstance(pos_group, dict):
            continue
        pos = pos_group.get("pos", "")
        for inv in pos_group.get("inv", []):
            if not isinstance(inv, dict):
                continue
            base = {
                "period": period,
                "section": "B2CLA",
                "gstin": gstin,
                "document_type": "INV_AMD",
                "document_no": inv.get("inum", ""),
                "document_date": inv.get("idt", ""),
                "document_value": _to_float(inv.get("val", 0)),
                "place_of_supply": pos,
                "original_invoice_no": inv.get("oinum", ""),
                "original_invoice_date": inv.get("oidt", ""),
            }
            for itm in inv.get("itms", []):
                det = itm.get("itm_det", {}) if isinstance(itm, dict) else {}
                rows.append({
                    **base,
                    "taxable_value": _to_float(det.get("txval", 0)),
                    "rate": _to_float(det.get("rt", 0)),
                    "igst": _to_float(det.get("iamt", 0)),
                    "cgst": 0.0,
                    "sgst": 0.0,
                    "cess": _to_float(det.get("csamt", 0)),
                })
    return rows


def _b2cs_amounts_valid(row: dict) -> bool:
    try:
        return all(Decimal(str(row[key])).is_finite() for key in ("txval", "rt")) and all(
            Decimal(str(row[key])).is_finite() for key in FIELDS if key in row
        )
    except (ArithmeticError, KeyError, ValueError):
        return False


def _flatten_b2cs(data: dict, period: str, gstin: str) -> List[dict]:
    """Flatten B2C Small summary section."""
    rows: List[dict] = []
    for entry in data.get("b2cs", []):
        if not isinstance(entry, dict):
            continue
        rows.append({
            "period": period,
            "section": "B2CS",
            "gstin": gstin,
            "document_type": "SUMMARY",
            "place_of_supply": entry.get("pos", ""),
            "supply_type": entry.get("sply_ty", ""),
            "ecommerce_gstin": entry.get("etin", ""),
            "summary_type": entry.get("typ", ""),
            "summary_amounts_valid": _b2cs_amounts_valid(entry),
            "taxable_value": _to_float(entry.get("txval", 0)),
            "rate": _to_float(entry.get("rt", 0)),
            "igst": _to_float(entry.get("iamt", 0)),
            "cgst": _to_float(entry.get("camt", 0)),
            "sgst": _to_float(entry.get("samt", 0)),
            "cess": _to_float(entry.get("csamt", 0)),
        })
    return rows


def _flatten_b2csa(data: dict, period: str, gstin: str) -> List[dict]:
    """Flatten B2C Small Amendments section."""
    rows: List[dict] = []
    for entry in data.get("b2csa", []):
        if not isinstance(entry, dict):
            continue
        items = entry.get("itms", [entry])
        if not isinstance(items, list) or not items:
            items = [None]
        for item in items:
            det = item if isinstance(item, dict) else {}
            rows.append({
                "period": period,
                "section": "B2CSA",
                "gstin": gstin,
                "document_type": "SUMMARY_AMD",
                "place_of_supply": entry.get("pos", ""),
                "supply_type": entry.get("sply_ty", ""),
                "summary_type": entry.get("typ", ""),
                "ecommerce_gstin": entry.get("etin", ""),
                "summary_amounts_valid": _b2cs_amounts_valid(det),
                "original_place_of_supply": entry.get("opos", ""),
                "original_period": entry.get("omon", "") or entry.get("ofp", ""),
                "taxable_value": _to_float(det.get("txval", 0)),
                "rate": _to_float(det.get("rt", 0)),
                "igst": _to_float(det.get("iamt", 0)),
                "cgst": _to_float(det.get("camt", 0)),
                "sgst": _to_float(det.get("samt", 0)),
                "cess": _to_float(det.get("csamt", 0)),
            })
    return rows


def _flatten_cdnr(data: dict, period: str, gstin: str) -> List[dict]:
    """Flatten CDNR (Credit/Debit Notes - Registered) section."""
    rows: List[dict] = []
    for recipient in data.get("cdnr", []):
        if not isinstance(recipient, dict):
            continue
        ctin = recipient.get("ctin", "")
        for nt in recipient.get("nt", []):
            if not isinstance(nt, dict):
                continue
            note_type = nt.get("ntty", "")
            sign = _note_type_sign(note_type)
            base = {
                "period": period,
                "section": "CDNR",
                "gstin": gstin,
                "recipient_gstin": ctin,
                "document_type": "CDN",
                "document_no": nt.get("nt_num", ""),
                "document_date": nt.get("nt_dt", ""),
                "document_value": _to_float(nt.get("val", 0)),
                "place_of_supply": nt.get("pos", ""),
                "reverse_charge": nt.get("rchrg", ""),
                "note_type": note_type,
            }
            items = nt.get("itms", [])
            if not items:
                rows.append({
                    **base,
                    "taxable_value": sign * abs(_to_float(nt.get("txval", 0))),
                    "rate": _to_float(nt.get("rt", 0)),
                    "igst": sign * abs(_to_float(nt.get("iamt", 0))),
                    "cgst": sign * abs(_to_float(nt.get("camt", 0))),
                    "sgst": sign * abs(_to_float(nt.get("samt", 0))),
                    "cess": sign * abs(_to_float(nt.get("csamt", 0))),
                })
            else:
                for itm in items:
                    det = itm.get("itm_det", {}) if isinstance(itm, dict) else {}
                    rows.append({
                        **base,
                        "taxable_value": sign * abs(_to_float(det.get("txval", 0))),
                        "rate": _to_float(det.get("rt", 0)),
                        "igst": sign * abs(_to_float(det.get("iamt", 0))),
                        "cgst": sign * abs(_to_float(det.get("camt", 0))),
                        "sgst": sign * abs(_to_float(det.get("samt", 0))),
                        "cess": sign * abs(_to_float(det.get("csamt", 0))),
                    })
    return rows


def _flatten_cdnra(data: dict, period: str, gstin: str) -> List[dict]:
    """Flatten CDNR Amendments section."""
    rows: List[dict] = []
    for recipient in data.get("cdnra", []):
        if not isinstance(recipient, dict):
            continue
        ctin = recipient.get("ctin", "")
        for nt in recipient.get("nt", []):
            if not isinstance(nt, dict):
                continue
            note_type = nt.get("ntty", "")
            sign = _note_type_sign(note_type)
            base = {
                "period": period,
                "section": "CDNRA",
                "gstin": gstin,
                "recipient_gstin": ctin,
                "document_type": "CDN_AMD",
                "document_no": nt.get("nt_num", ""),
                "document_date": nt.get("nt_dt", ""),
                "document_value": _to_float(nt.get("val", 0)),
                "place_of_supply": nt.get("pos", ""),
                "note_type": note_type,
                "original_note_no": nt.get("ont_num", ""),
                "original_note_date": nt.get("ont_dt", ""),
            }
            for itm in nt.get("itms", []):
                det = itm.get("itm_det", {}) if isinstance(itm, dict) else {}
                rows.append({
                    **base,
                    "taxable_value": sign * abs(_to_float(det.get("txval", 0))),
                    "rate": _to_float(det.get("rt", 0)),
                    "igst": sign * abs(_to_float(det.get("iamt", 0))),
                    "cgst": sign * abs(_to_float(det.get("camt", 0))),
                    "sgst": sign * abs(_to_float(det.get("samt", 0))),
                    "cess": sign * abs(_to_float(det.get("csamt", 0))),
                })
    return rows


def _flatten_cdnur(data: dict, period: str, gstin: str) -> List[dict]:
    """Flatten CDNUR (Credit/Debit Notes - Unregistered) section."""
    rows: List[dict] = []
    for nt in data.get("cdnur", []):
        if not isinstance(nt, dict):
            continue
        note_type = nt.get("ntty", "")
        sign = _note_type_sign(note_type)
        base = {
            "period": period,
            "section": "CDNUR",
            "gstin": gstin,
            "document_type": "CDN",
            "document_no": nt.get("nt_num", ""),
            "document_date": nt.get("nt_dt", ""),
            "document_value": _to_float(nt.get("val", 0)),
            "place_of_supply": nt.get("pos", ""),
            "note_type": note_type,
            "ur_type": nt.get("typ", ""),  # B2CL or EXP
        }
        items = nt.get("itms", [])
        if not items:
            rows.append({
                **base,
                "taxable_value": sign * abs(_to_float(nt.get("txval", 0))),
                "rate": _to_float(nt.get("rt", 0)),
                "igst": sign * abs(_to_float(nt.get("iamt", 0))),
                "cgst": sign * abs(_to_float(nt.get("camt", 0))),
                "sgst": sign * abs(_to_float(nt.get("samt", 0))),
                "cess": sign * abs(_to_float(nt.get("csamt", 0))),
            })
        else:
            for itm in items:
                det = itm.get("itm_det", {}) if isinstance(itm, dict) else {}
                rows.append({
                    **base,
                    "taxable_value": sign * abs(_to_float(det.get("txval", 0))),
                    "rate": _to_float(det.get("rt", 0)),
                    "igst": sign * abs(_to_float(det.get("iamt", 0))),
                    "cgst": sign * abs(_to_float(det.get("camt", 0))),
                    "sgst": sign * abs(_to_float(det.get("samt", 0))),
                    "cess": sign * abs(_to_float(det.get("csamt", 0))),
                })
    return rows


def _flatten_cdnura(data: dict, period: str, gstin: str) -> List[dict]:
    """Flatten CDNUR Amendments section."""
    rows: List[dict] = []
    for nt in data.get("cdnura", []):
        if not isinstance(nt, dict):
            continue
        note_type = nt.get("ntty", "")
        sign = _note_type_sign(note_type)
        base = {
            "period": period,
            "section": "CDNURA",
            "gstin": gstin,
            "document_type": "CDN_AMD",
            "document_no": nt.get("nt_num", ""),
            "document_date": nt.get("nt_dt", ""),
            "document_value": _to_float(nt.get("val", 0)),
            "place_of_supply": nt.get("pos", ""),
            "note_type": note_type,
            "original_note_no": nt.get("ont_num", ""),
            "original_note_date": nt.get("ont_dt", ""),
        }
        for itm in nt.get("itms", []):
            det = itm.get("itm_det", {}) if isinstance(itm, dict) else {}
            rows.append({
                **base,
                "taxable_value": sign * abs(_to_float(det.get("txval", 0))),
                "rate": _to_float(det.get("rt", 0)),
                "igst": sign * abs(_to_float(det.get("iamt", 0))),
                "cgst": sign * abs(_to_float(det.get("camt", 0))),
                "sgst": sign * abs(_to_float(det.get("samt", 0))),
                "cess": sign * abs(_to_float(det.get("csamt", 0))),
            })
    return rows


def _flatten_exp(data: dict, period: str, gstin: str) -> List[dict]:
    """Flatten Exports section."""
    rows: List[dict] = []
    for exp_type_group in data.get("exp", []):
        if not isinstance(exp_type_group, dict):
            continue
        exp_type = exp_type_group.get("exp_typ", "")  # WPAY or WOPAY
        for inv in exp_type_group.get("inv", []):
            if not isinstance(inv, dict):
                continue
            base = {
                "period": period,
                "section": "EXP",
                "gstin": gstin,
                "document_type": "EXP",
                "document_no": inv.get("inum", ""),
                "document_date": inv.get("idt", ""),
                "document_value": _to_float(inv.get("val", 0)),
                "export_type": exp_type,
                "shipping_bill_no": inv.get("sbnum", ""),
                "shipping_bill_date": inv.get("sbdt", ""),
                "port_code": inv.get("sbpcode", ""),
            }
            for itm in inv.get("itms", []):
                det = itm.get("itm_det", itm) if isinstance(itm, dict) else {}
                rows.append({
                    **base,
                    "taxable_value": _to_float(det.get("txval", 0)),
                    "rate": _to_float(det.get("rt", 0)),
                    "igst": _to_float(det.get("iamt", 0)),
                    "cgst": 0.0,
                    "sgst": 0.0,
                    "cess": _to_float(det.get("csamt", 0)),
                })
    return rows


def _flatten_expa(data: dict, period: str, gstin: str) -> List[dict]:
    """Flatten Export Amendments section."""
    rows: List[dict] = []
    for exp_type_group in data.get("expa", []):
        if not isinstance(exp_type_group, dict):
            continue
        exp_type = exp_type_group.get("exp_typ", "")
        for inv in exp_type_group.get("inv", []):
            if not isinstance(inv, dict):
                continue
            base = {
                "period": period,
                "section": "EXPA",
                "gstin": gstin,
                "document_type": "EXP_AMD",
                "document_no": inv.get("inum", ""),
                "document_date": inv.get("idt", ""),
                "document_value": _to_float(inv.get("val", 0)),
                "export_type": exp_type,
                "shipping_bill_no": inv.get("sbnum", ""),
                "shipping_bill_date": inv.get("sbdt", ""),
                "port_code": inv.get("sbpcode", ""),
                "original_invoice_no": inv.get("oinum", ""),
                "original_invoice_date": inv.get("oidt", ""),
            }
            for itm in inv.get("itms", []):
                det = itm.get("itm_det", itm) if isinstance(itm, dict) else {}
                rows.append({
                    **base,
                    "taxable_value": _to_float(det.get("txval", 0)),
                    "rate": _to_float(det.get("rt", 0)),
                    "igst": _to_float(det.get("iamt", 0)),
                    "cgst": 0.0,
                    "sgst": 0.0,
                    "cess": _to_float(det.get("csamt", 0)),
                })
    return rows


def _flatten_at(data: dict, period: str, gstin: str) -> List[dict]:
    """Flatten Advance Received (AT) section."""
    rows: List[dict] = []
    for entry in data.get("at", []):
        if not isinstance(entry, dict):
            continue
        rows.append({
            "period": period,
            "section": "AT",
            "gstin": gstin,
            "document_type": "ADV",
            "place_of_supply": entry.get("pos", ""),
            "supply_type": entry.get("sply_ty", ""),
            "taxable_value": _to_float(entry.get("ad_amt", 0)),
            "rate": _to_float(entry.get("rt", 0)),
            "igst": _to_float(entry.get("iamt", 0)),
            "cgst": _to_float(entry.get("camt", 0)),
            "sgst": _to_float(entry.get("samt", 0)),
            "cess": _to_float(entry.get("csamt", 0)),
        })
    return rows


def _flatten_ata(data: dict, period: str, gstin: str) -> List[dict]:
    """Flatten Advance Amendments (ATA) section."""
    rows: List[dict] = []
    for entry in data.get("ata", []):
        if not isinstance(entry, dict):
            continue
        rows.append({
            "period": period,
            "section": "ATA",
            "gstin": gstin,
            "document_type": "ADV_AMD",
            "place_of_supply": entry.get("pos", ""),
            "supply_type": entry.get("sply_ty", ""),
            "original_place_of_supply": entry.get("opos", ""),
            "original_period": entry.get("omon", "") or entry.get("ofp", ""),
            "taxable_value": _to_float(entry.get("ad_amt", 0)),
            "rate": _to_float(entry.get("rt", 0)),
            "igst": _to_float(entry.get("iamt", 0)),
            "cgst": _to_float(entry.get("camt", 0)),
            "sgst": _to_float(entry.get("samt", 0)),
            "cess": _to_float(entry.get("csamt", 0)),
        })
    return rows


def _flatten_atadj(data: dict, period: str, gstin: str) -> List[dict]:
    """Flatten Advance Adjusted (ATADJ) section."""
    rows: List[dict] = []
    for entry in data.get("atadj", []):
        if not isinstance(entry, dict):
            continue
        rows.append({
            "period": period,
            "section": "ATADJ",
            "gstin": gstin,
            "document_type": "ADV_ADJ",
            "place_of_supply": entry.get("pos", ""),
            "supply_type": entry.get("sply_ty", ""),
            "taxable_value": _to_float(entry.get("ad_amt", 0)),
            "rate": _to_float(entry.get("rt", 0)),
            "igst": _to_float(entry.get("iamt", 0)),
            "cgst": _to_float(entry.get("camt", 0)),
            "sgst": _to_float(entry.get("samt", 0)),
            "cess": _to_float(entry.get("csamt", 0)),
        })
    return rows


def _flatten_atadja(data: dict, period: str, gstin: str) -> List[dict]:
    """Flatten Advance Adjusted Amendments (ATADJA) section."""
    rows: List[dict] = []
    for entry in data.get("atadja", []):
        if not isinstance(entry, dict):
            continue
        rows.append({
            "period": period,
            "section": "ATADJA",
            "gstin": gstin,
            "document_type": "ADV_ADJ_AMD",
            "place_of_supply": entry.get("pos", ""),
            "supply_type": entry.get("sply_ty", ""),
            "original_place_of_supply": entry.get("opos", ""),
            "original_period": entry.get("omon", "") or entry.get("ofp", ""),
            "taxable_value": _to_float(entry.get("ad_amt", 0)),
            "rate": _to_float(entry.get("rt", 0)),
            "igst": _to_float(entry.get("iamt", 0)),
            "cgst": _to_float(entry.get("camt", 0)),
            "sgst": _to_float(entry.get("samt", 0)),
            "cess": _to_float(entry.get("csamt", 0)),
        })
    return rows


def _flatten_nil(data: dict, period: str, gstin: str) -> List[dict]:
    """Flatten Nil Rated/Exempt supplies section."""
    rows: List[dict] = []
    nil_data = data.get("nil", {})
    if not isinstance(nil_data, dict):
        return rows
    
    for inv in nil_data.get("inv", []):
        if not isinstance(inv, dict):
            continue
        supply_type = inv.get("sply_ty", "")
        rows.append({
            "period": period,
            "section": "NIL",
            "gstin": gstin,
            "document_type": "NIL_EXEMPT",
            "supply_type": supply_type,
            "nil_amount": _to_float(inv.get("nil_amt", 0)),
            "exempt_amount": _to_float(inv.get("expt_amt", 0)),
            "nongst_amount": _to_float(inv.get("ngsup_amt", 0)),
            "taxable_value": (
                _to_float(inv.get("nil_amt", 0)) +
                _to_float(inv.get("expt_amt", 0)) +
                _to_float(inv.get("ngsup_amt", 0))
            ),
        })
    return rows


def _flatten_hsn(data: dict, period: str, gstin: str) -> List[dict]:
    """Flatten HSN Summary section."""
    rows: List[dict] = []
    for hsn_type, entry in hsn_entries(data):
        rows.append({
            "period": period,
            "section": "HSN",
            "gstin": gstin,
            "document_type": "HSN",
            "hsn_type": hsn_type,
            "hsn_code": entry.get("hsn_sc", ""),
            "description": entry.get("desc", ""),
            "uqc": entry.get("uqc", ""),
            "quantity": _to_float(entry.get("qty", 0)),
            "taxable_value": _to_float(entry.get("txval", 0)),
            "rate": _to_float(entry.get("rt", 0)),
            "igst": _to_float(entry.get("iamt", 0)),
            "cgst": _to_float(entry.get("camt", 0)),
            "sgst": _to_float(entry.get("samt", 0)),
            "cess": _to_float(entry.get("csamt", 0)),
        })
    return rows


def _flatten_doc_issue(data: dict, period: str, gstin: str) -> List[dict]:
    """Flatten Document Issued Summary section."""
    rows: List[dict] = []
    doc_issue = data.get("doc_issue", {})
    if not isinstance(doc_issue, dict):
        return rows
    
    for doc in doc_issue.get("doc_det", []):
        if not isinstance(doc, dict):
            continue
        for entry in doc.get("docs", []):
            if not isinstance(entry, dict):
                continue
            rows.append({
                "period": period,
                "section": "DOC_ISSUE",
                "gstin": gstin,
                "document_type": "DOC_ISSUE",
                "doc_nature": doc.get("doc_num", ""),
                "from_serial": entry.get("from", ""),
                "to_serial": entry.get("to", ""),
                "total_count": _to_float(entry.get("totnum", 0)),
                "cancelled_count": _to_float(entry.get("cancel", 0)),
                "net_issued": _to_float(entry.get("net_issue", 0)),
            })
    return rows


# ---------------------------------------------------------------------------
# Main flattening functions
# ---------------------------------------------------------------------------

def flatten_gstr1_payload(data: dict, *, period: Optional[str] = None) -> List[dict]:
    """Flatten an already-decoded GSTR-1 payload into canonical rows."""
    gstin = str(data.get("gstin") or "").strip().upper()
    effective_period = str(period or _extract_period_from_fp(data.get("fp", "")) or "")
    rows: List[dict] = []
    for flattener in (
        _flatten_b2b, _flatten_b2ba, _flatten_b2cl, _flatten_b2cla,
        _flatten_b2cs, _flatten_b2csa, _flatten_cdnr, _flatten_cdnra,
        _flatten_cdnur, _flatten_cdnura, _flatten_exp, _flatten_expa,
        _flatten_at, _flatten_ata, _flatten_atadj, _flatten_atadja,
        _flatten_nil, _flatten_hsn, _flatten_doc_issue,
    ):
        rows.extend(flattener(data, effective_period, gstin))
    return rows


def flatten_gstr1(zip_data: bytes) -> List[dict]:
    """Flatten GSTR-1 ZIP to table rows.
    
    Extracts all sections (B2B, B2CS, CDNR, HSN, EXP, AT, NIL, etc.)
    and returns a flat list of row dictionaries.
    
    Args:
        zip_data: ZIP file as bytes
        
    Returns:
        List of flattened row dictionaries with standardized columns
        
    Raises:
        InvalidGSTR1ZipError: If ZIP cannot be parsed
    """
    data, _ = _extract_json_from_zip(zip_data)
    
    return flatten_gstr1_payload(data)


def flatten_gstr1_from_file(filepath: Path) -> List[dict]:
    """Flatten GSTR-1 from a ZIP file path.
    
    Args:
        filepath: Path to GSTR-1 ZIP file
        
    Returns:
        List of flattened row dictionaries
        
    Raises:
        InvalidGSTR1ZipError: If file cannot be read or parsed
    """
    try:
        zip_data = read_source_bytes(filepath)
    except Exception as e:
        raise InvalidGSTR1ZipError(f"Cannot read file: {e}", path=str(filepath)) from e
    
    try:
        return flatten_gstr1(zip_data)
    except InvalidGSTR1ZipError as e:
        e.path = str(filepath)
        raise


def outward_taxable_by_rate_from_rows(
    rows: List[dict],
    *,
    include_exports: bool = False,
    include_sections: Optional[List[str]] = None,
) -> Dict[float, float]:
    """Aggregate outward taxable value by normalized rate from flattened rows."""
    excluded_sections = {"NIL", "HSN", "DOC_ISSUE"}

    if include_sections is not None:
        allowed_sections: set[str] = {
            str(section).strip().upper() for section in include_sections if section is not None
        }
    else:
        allowed_sections = set(_OUTWARD_RATE_SECTIONS_DEFAULT)
        if include_exports:
            allowed_sections.update({"EXP", "EXPA"})

    totals: Dict[float, float] = {}

    for row in rows:
        if not isinstance(row, dict):
            continue

        section = str(row.get("section") or "").strip().upper()
        if not section or section in excluded_sections or section not in allowed_sections:
            continue

        raw_taxable = row.get("taxable_value")
        if raw_taxable is None:
            continue
        if isinstance(raw_taxable, str) and not raw_taxable.strip():
            continue

        rate = _normalize_rate_key(row.get("rate"))
        taxable_value = _to_float(raw_taxable)
        sign = _SECTION_RATE_SIGN.get(section, 1.0)

        totals[rate] = totals.get(rate, 0.0) + (sign * taxable_value)

    return {rate: _round2(value) for rate, value in totals.items()}


def outward_taxable_by_rate(
    zip_data: bytes,
    *,
    include_exports: bool = False,
    include_sections: Optional[List[str]] = None,
) -> Dict[float, float]:
    """Flatten GSTR-1 ZIP and aggregate outward taxable value by normalized rate."""
    rows = flatten_gstr1(zip_data)
    return outward_taxable_by_rate_from_rows(
        rows,
        include_exports=include_exports,
        include_sections=include_sections,
    )


def outward_taxable_by_rate_from_file(
    filepath: Path,
    *,
    include_exports: bool = False,
    include_sections: Optional[List[str]] = None,
) -> Dict[float, float]:
    """Aggregate outward taxable value by normalized rate from GSTR-1 ZIP file path."""
    zip_data = read_source_bytes(filepath)
    return outward_taxable_by_rate(
        zip_data,
        include_exports=include_exports,
        include_sections=include_sections,
    )


# ---------------------------------------------------------------------------
# Legacy compatibility - row totals for reconciliation
# ---------------------------------------------------------------------------

def gstr1_row_totals(gstr1_raw: dict) -> Dict[str, Dict[str, float]]:
    """Compute GSTR-1 row totals for reconciliation with GSTR-3B.
    
    Returns dict mapping supply category to totals dict.
    Categories: osup_det, osup_zero, osup_nil_exmp, osup_nongst
    """
    b2b = sum_fields_recursive(gstr1_raw.get("b2b", []))
    b2cl = sum_fields_recursive(gstr1_raw.get("b2cl", []))
    b2cs = sum_fields_recursive(gstr1_raw.get("b2cs", []))
    at = sum_fields_recursive(gstr1_raw.get("at", []))
    ata = sum_fields_recursive(gstr1_raw.get("ata", []))
    atadj = sum_fields_recursive(gstr1_raw.get("atadj", []))
    atadja = sum_fields_recursive(gstr1_raw.get("atadja", []))
    exp = sum_fields_recursive(gstr1_raw.get("exp", []))
    notes = _gstr1_signed_note_totals(gstr1_raw)
    
    outward = {k: 0.0 for k in FIELDS}
    for f in FIELDS:
        outward[f] = (
            b2b[f]
            + b2cl[f]
            + b2cs[f]
            + at[f]
            + ata[f]
            - atadj[f]
            - atadja[f]
            + notes[f]
        )
    
    nil_exempt, non_gst = _gstr1_nil_breakup(gstr1_raw)
    nil_row = {k: 0.0 for k in FIELDS}
    nil_row["txval"] = nil_exempt
    nongst_row = {k: 0.0 for k in FIELDS}
    nongst_row["txval"] = non_gst
    
    return {
        "osup_det": outward,
        "osup_zero": exp,
        "osup_nil_exmp": nil_row,
        "osup_nongst": nongst_row,
    }


def _gstr1_signed_note_totals(gstr1_raw: dict) -> Dict[str, float]:
    """Compute signed note totals (Credit -ve, Debit +ve)."""
    totals = {k: 0.0 for k in FIELDS}
    notes = _iter_notes(gstr1_raw.get("cdnr", [])) + _iter_notes(gstr1_raw.get("cdnur", []))
    
    for note in notes:
        itms = note.get("itms", note)
        note_totals = sum_fields_recursive(itms)
        sign = _note_type_sign(
            note.get("ntty")
            or note.get("nt_ty")
            or note.get("note_type")
        )
        for f in FIELDS:
            amount = abs(_to_float(note_totals.get(f)))
            totals[f] += (sign * amount)
    
    return totals


def _iter_notes(container: Any) -> List[dict]:
    """Iterate over notes in various structures."""
    out: List[dict] = []
    if isinstance(container, list):
        for item in container:
            if not isinstance(item, dict):
                continue
            nt_list = item.get("nt")
            if isinstance(nt_list, list) and nt_list:
                for note in nt_list:
                    if isinstance(note, dict):
                        out.append(note)
            else:
                out.append(item)
    return out


def _gstr1_nil_breakup(gstr1_raw: dict) -> tuple[float, float]:
    """Extract nil/exempt and non-GST amounts."""
    nil_obj = gstr1_raw.get("nil")
    if not isinstance(nil_obj, dict):
        return (0.0, 0.0)
    inv_rows = nil_obj.get("inv")
    if not isinstance(inv_rows, list):
        return (0.0, 0.0)
    
    nil_exempt = 0.0
    non_gst = 0.0
    for row in inv_rows:
        if not isinstance(row, dict):
            continue
        nil_exempt += _to_float(row.get("expt_amt")) + _to_float(row.get("nil_amt"))
        non_gst += _to_float(row.get("ngsup_amt"))
    return (nil_exempt, non_gst)


# ---------------------------------------------------------------------------
# Export-compatible flatten (returns dict keyed by sheet names)
# ---------------------------------------------------------------------------

def flatten_for_export(data: dict, period: str) -> Dict[str, List[dict]]:
    """Flatten GSTR-1 JSON into row dicts keyed by sheet name.
    
    This function is compatible with export.py's expected format.
    
    Args:
        data: Parsed GSTR-1 JSON dict
        period: Period string (MMYYYY)
        
    Returns:
        Dict with keys 'b2b', 'cdnr', 'hsn' containing lists of row dicts
    """
    rows: Dict[str, List[dict]] = {"b2b": [], "cdnr": [], "hsn": [], "doc_issue": []}
    
    # ---- B2B ----
    for recipient in data.get("b2b", []):
        ctin = recipient.get("ctin", "")
        for inv in recipient.get("inv", []):
            base = {
                "Period": period,
                "Recipient_GSTIN": ctin,
                "Invoice_No": inv.get("inum", ""),
                "Invoice_Date": inv.get("idt", ""),
                "Invoice_Value": inv.get("val", 0),
                "Place_of_Supply": inv.get("pos", ""),
                "Reverse_Charge": inv.get("rchrg", ""),
                "Invoice_Type": inv.get("inv_typ", ""),
            }
            for itm in inv.get("itms", []):
                det = itm.get("itm_det", {})
                row = {
                    **base,
                    "Taxable_Value": det.get("txval", 0),
                    "Rate": det.get("rt", 0),
                    "IGST": det.get("iamt", 0),
                    "CGST": det.get("camt", 0),
                    "SGST": det.get("samt", 0),
                    "Cess": det.get("csamt", 0),
                }
                rows["b2b"].append(row)
    
    # ---- CDNR ----
    for recipient in data.get("cdnr", []):
        ctin = recipient.get("ctin", "")
        for nt in recipient.get("nt", []):
            base = {
                "Period": period,
                "Recipient_GSTIN": ctin,
                "Note_No": nt.get("nt_num", ""),
                "Note_Date": nt.get("nt_dt", ""),
                "Note_Type": nt.get("ntty", ""),
                "Note_Value": nt.get("val", 0),
                "Place_of_Supply": nt.get("pos", ""),
                "Reverse_Charge": nt.get("rchrg", ""),
            }
            for itm in nt.get("itms", []):
                det = itm.get("itm_det", {})
                row = {
                    **base,
                    "Taxable_Value": det.get("txval", 0),
                    "Rate": det.get("rt", 0),
                    "IGST": det.get("iamt", 0),
                    "CGST": det.get("camt", 0),
                    "SGST": det.get("samt", 0),
                    "Cess": det.get("csamt", 0),
                }
                rows["cdnr"].append(row)
    
    # ---- HSN ----
    hsn_data = data.get("hsn", {})
    for entry in hsn_data.get("hsn_b2b", []):
        rows["hsn"].append({
            "Period": period,
            "HSN_Code": entry.get("hsn_sc", ""),
            "Description": entry.get("desc", ""),
            "UQC": entry.get("uqc", ""),
            "Quantity": entry.get("qty", 0),
            "Taxable_Value": entry.get("txval", 0),
            "Rate": entry.get("rt", 0),
            "IGST": entry.get("iamt", 0),
            "CGST": entry.get("camt", 0),
            "SGST": entry.get("samt", 0),
            "Cess": entry.get("csamt", 0),
        })

    # ---- DOC_ISSUE ----
    doc_issue_data = data.get("doc_issue", {})
    if isinstance(doc_issue_data, dict):
        for doc in doc_issue_data.get("doc_det", []):
            if not isinstance(doc, dict):
                continue
            doc_num = doc.get("doc_num", "")
            doc_nature = _DOC_NATURE_LABELS.get(int(doc_num), str(doc_num)) if doc_num != "" else ""
            for entry in doc.get("docs", []):
                if not isinstance(entry, dict):
                    continue
                rows["doc_issue"].append({
                    "Period": period,
                    "Doc_Nature": doc_nature,
                    "From_Serial": entry.get("from", ""),
                    "To_Serial": entry.get("to", ""),
                    "Total_Count": entry.get("totnum", 0),
                    "Cancelled_Count": entry.get("cancel", 0),
                    "Net_Issued": entry.get("net_issue", 0),
                })

    return rows
