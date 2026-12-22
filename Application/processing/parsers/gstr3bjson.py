"""
GSTR-3B JSON Parser

Parses GSTR-3B JSON files and extracts supply details, ITC data, and tax totals.
Extracts metadata (GSTIN, period) from file content.
Includes structural validation.

Usage:
    from Application.processing.parsers import flatten_gstr3b, extract_gstr3b_metadata
    
    # From dict
    summary = flatten_gstr3b(json_data)
    
    # From file
    summary = flatten_gstr3b_from_file(Path("path/to/gstr3b.json"))
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from decimal import Decimal, ROUND_HALF_UP
from pathlib import Path
from typing import Dict, List, Optional, Any

from .exceptions import InvalidGSTR3BJsonError, PeriodExtractionError
from .gstr3b_filing_status import derive_gstr3b_filing_status


# ---------------------------------------------------------------------------
# Constants
# ---------------------------------------------------------------------------

FIELDS = ("txval", "iamt", "camt", "samt", "csamt")

# GSTR-3B supply detail sections
SUPPLY_SECTIONS = (
    "osup_det",      # Outward taxable supplies
    "osup_zero",     # Zero rated supplies
    "osup_nil_exmp", # Nil/exempt supplies
    "isup_rev",      # Inward supplies with reverse charge
    "osup_nongst",   # Non-GST outward supplies
)


# ---------------------------------------------------------------------------
# Dataclasses
# ---------------------------------------------------------------------------

@dataclass
class GSTR3BMetadata:
    """Metadata extracted from GSTR-3B JSON."""
    gstin: str
    period: str  # MMYYYY format
    return_period: str = ""  # Original rtnprd/fp value
    status: str = ""  # Filing status if available
    arn: str = ""  # ARN if filed
    filing_status: str = "DRAFT"  # Derived from tax-payment evidence


@dataclass
class GSTR3BSummary:
    """Flattened GSTR-3B summary data."""
    period: str
    gstin: str = ""
    
    # Outward taxable supplies (3.1a)
    outward_taxable_txval: float = 0.0
    outward_taxable_igst: float = 0.0
    outward_taxable_cgst: float = 0.0
    outward_taxable_sgst: float = 0.0
    outward_taxable_cess: float = 0.0
    
    # Zero rated supplies (3.1b)
    zero_rated_txval: float = 0.0
    zero_rated_igst: float = 0.0
    
    # Nil/exempt supplies (3.1c)
    nil_exempt_txval: float = 0.0
    
    # Inward reverse charge (3.1d)
    inward_revcharge_txval: float = 0.0
    inward_revcharge_igst: float = 0.0
    inward_revcharge_cgst: float = 0.0
    inward_revcharge_sgst: float = 0.0
    
    # Non-GST outward (3.1e)
    nongst_txval: float = 0.0
    
    # ITC Net (4A)
    itc_net_igst: float = 0.0
    itc_net_cgst: float = 0.0
    itc_net_sgst: float = 0.0
    itc_net_cess: float = 0.0
    
    # Tax paid totals
    total_tax_payable: float = 0.0
    total_paid_cash: float = 0.0
    total_paid_itc: float = 0.0


@dataclass
class GSTR3BInputs:
    """Inputs extracted for refund/other calculations."""
    exports_outward: float = 0.0
    exempt_nil_outward: float = 0.0
    itc_net_igst: float = 0.0
    itc_net_cgst: float = 0.0
    itc_net_sgst: float = 0.0
    rcm_itc_igst: float = 0.0
    rcm_itc_cgst: float = 0.0
    rcm_itc_sgst: float = 0.0


@dataclass
class GSTR3BValidationResult:
    """Validation result for GSTR-3B data."""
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


def _extract_period_from_rtnprd(rtnprd: str) -> Optional[str]:
    """Extract period MMYYYY from 'rtnprd' or 'fp' field."""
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


# ---------------------------------------------------------------------------
# JSON loading
# ---------------------------------------------------------------------------

def _load_json(filepath: Path) -> dict:
    from Application.processing.source_files.read_files import load_source_json
    return load_source_json(filepath)


# ---------------------------------------------------------------------------
# Metadata extraction
# ---------------------------------------------------------------------------

def extract_metadata(json_data: dict) -> GSTR3BMetadata:
    """Extract GSTIN, period, and other metadata from GSTR-3B JSON.
    
    Args:
        json_data: Parsed GSTR-3B JSON dict
        
    Returns:
        GSTR3BMetadata with extracted values
        
    Raises:
        InvalidGSTR3BJsonError: If required fields missing
        PeriodExtractionError: If period cannot be extracted
    """
    # Check multiple locations for summary data
    summary = json_data.get("summary", {}).get("data", {})
    if not summary:
        summary = json_data.get("data", {})
    
    gstin = str(
        summary.get("gstin") or 
        json_data.get("gstin") or 
        json_data.get("summary", {}).get("gstin") or
        ""
    ).strip().upper()
    
    if not gstin:
        raise InvalidGSTR3BJsonError("GSTIN not found in JSON")
    
    # Try multiple fields for return period
    rtnprd = (
        summary.get("rtnprd") or 
        summary.get("fp") or 
        json_data.get("rtnprd") or 
        json_data.get("fp") or
        json_data.get("summary", {}).get("rtnprd") or
        ""
    )
    period = _extract_period_from_rtnprd(rtnprd)
    if not period:
        raise PeriodExtractionError(f"Cannot extract period from rtnprd='{rtnprd}'")
    
    return GSTR3BMetadata(
        gstin=gstin,
        period=period,
        return_period=rtnprd,
        status=str(summary.get("status") or ""),
        arn=str(summary.get("arn") or ""),
        filing_status=derive_gstr3b_filing_status(json_data),
    )


def extract_metadata_from_file(filepath: Path) -> GSTR3BMetadata:
    """Extract metadata from a GSTR-3B JSON file path."""
    json_data = _load_json(filepath)
    return extract_metadata(json_data)


# ---------------------------------------------------------------------------
# Supply details extraction
# ---------------------------------------------------------------------------

def extract_supply_totals(json_data: dict) -> Dict[str, Dict[str, float]]:
    """Extract supply details totals from GSTR-3B JSON.
    
    Args:
        json_data: Parsed GSTR-3B JSON dict
        
    Returns:
        Dict mapping section key to dict of field:value
    """
    summary = json_data.get("summary", {}).get("data", {})
    sup_details = summary.get("sup_details", {})
    
    out: Dict[str, Dict[str, float]] = {}
    for key in SUPPLY_SECTIONS:
        row = sup_details.get(key) or {}
        out[key] = {fld: _to_float(row.get(fld)) for fld in FIELDS}
    return out


def extract_supply_totals_from_file(filepath: Path) -> Dict[str, Dict[str, float]]:
    """Extract supply totals from a GSTR-3B JSON file path."""
    return extract_supply_totals(_load_json(filepath))


# ---------------------------------------------------------------------------
# ITC extraction
# ---------------------------------------------------------------------------

def extract_itc_net(json_data: dict) -> Dict[str, float]:
    """Extract Net ITC (Table 4A) from GSTR-3B JSON.
    
    Args:
        json_data: Parsed GSTR-3B JSON dict
        
    Returns:
        Dict with keys: iamt, camt, samt, csamt
    """
    summary = json_data.get("summary", {}).get("data", {})
    itc_elg = summary.get("itc_elg", {})
    itc_net = itc_elg.get("itc_net", {})
    
    return {
        "iamt": _to_float(itc_net.get("iamt")),
        "camt": _to_float(itc_net.get("camt")),
        "samt": _to_float(itc_net.get("samt")),
        "csamt": _to_float(itc_net.get("csamt")),
    }


def extract_itc_net_from_file(filepath: Path) -> Dict[str, float]:
    """Extract Net ITC from a GSTR-3B JSON file path."""
    return extract_itc_net(_load_json(filepath))


def extract_itc_available(json_data: dict) -> List[Dict[str, Any]]:
    """Extract ITC Available breakdown (Table 4A) from GSTR-3B JSON.
    
    Args:
        json_data: Parsed GSTR-3B JSON dict
        
    Returns:
        List of ITC category entries with type and amounts
    """
    summary = json_data.get("summary", {}).get("data", {})
    itc_elg = summary.get("itc_elg", {})
    itc_avl = itc_elg.get("itc_avl", [])
    
    if not isinstance(itc_avl, list):
        return []
    
    result = []
    for entry in itc_avl:
        if not isinstance(entry, dict):
            continue
        result.append({
            "type": str(entry.get("ty") or ""),
            "iamt": _to_float(entry.get("iamt")),
            "camt": _to_float(entry.get("camt")),
            "samt": _to_float(entry.get("samt")),
            "csamt": _to_float(entry.get("csamt")),
        })
    return result


def extract_itc_available_from_file(filepath: Path) -> List[Dict[str, Any]]:
    """Extract ITC Available breakdown from a GSTR-3B JSON file path."""
    return extract_itc_available(_load_json(filepath))


# ---------------------------------------------------------------------------
# Tax paid extraction
# ---------------------------------------------------------------------------

def extract_tax_paid(json_data: dict) -> Dict[str, float]:
    """Extract tax paid totals from GSTR-3B JSON.
    
    Args:
        json_data: Parsed GSTR-3B JSON dict
        
    Returns:
        Dict with keys: tt_pay, tt_csh_pd, tt_itc_pd
    """
    summary = json_data.get("summary", {}).get("data", {})
    tt_val = summary.get("tt_val", {})
    
    return {
        "tt_pay": _to_float(tt_val.get("tt_pay")),
        "tt_csh_pd": _to_float(tt_val.get("tt_csh_pd")),
        "tt_itc_pd": _to_float(tt_val.get("tt_itc_pd")),
    }


def extract_tax_paid_from_file(filepath: Path) -> Dict[str, float]:
    """Extract tax paid totals from a GSTR-3B JSON file path."""
    return extract_tax_paid(_load_json(filepath))


# ---------------------------------------------------------------------------
# Refund inputs extraction
# ---------------------------------------------------------------------------

def extract_refund_inputs(json_data: dict) -> GSTR3BInputs:
    """Extract inputs needed for refund calculations.
    
    Extracts:
    - Exports outward taxable value (osup_zero)
    - Nil/exempt outward value (osup_nil_exmp)  
    - Net ITC amounts
    - RCM ITC amounts (from ISRC type in itc_avl)
    
    Args:
        json_data: Parsed GSTR-3B JSON dict
        
    Returns:
        GSTR3BInputs with extracted values
    """
    summary = json_data.get("summary", {}).get("data", {})
    sup = summary.get("sup_details", {})
    itc = summary.get("itc_elg", {})
    
    osup_zero = sup.get("osup_zero", {})
    onil = sup.get("osup_nil_exmp", {})
    itc_net = itc.get("itc_net", {})
    
    # Find RCM ITC from itc_avl
    rcm = {"iamt": 0.0, "camt": 0.0, "samt": 0.0}
    for entry in itc.get("itc_avl", []) or []:
        if str(entry.get("ty") or "").strip().upper() == "ISRC":
            rcm = {
                "iamt": _to_float(entry.get("iamt")),
                "camt": _to_float(entry.get("camt")),
                "samt": _to_float(entry.get("samt")),
            }
            break
    
    itc_net_igst = _to_float(itc_net.get("iamt"))
    itc_net_cgst = _to_float(itc_net.get("camt"))
    itc_net_sgst = _to_float(itc_net.get("samt"))
    
    # Non-RCM ITC = itc_net - ISRC
    non_rcm_igst = itc_net_igst - _to_float(rcm.get("iamt"))
    non_rcm_cgst = itc_net_cgst - _to_float(rcm.get("camt"))
    non_rcm_sgst = itc_net_sgst - _to_float(rcm.get("samt"))
    
    return GSTR3BInputs(
        exports_outward=_to_float(osup_zero.get("txval")),
        exempt_nil_outward=_to_float(onil.get("txval")),
        itc_net_igst=non_rcm_igst,
        itc_net_cgst=non_rcm_cgst,
        itc_net_sgst=non_rcm_sgst,
        rcm_itc_igst=_to_float(rcm.get("iamt")),
        rcm_itc_cgst=_to_float(rcm.get("camt")),
        rcm_itc_sgst=_to_float(rcm.get("samt")),
    )


def extract_refund_inputs_from_file(filepath: Path) -> GSTR3BInputs:
    """Extract refund inputs from a GSTR-3B JSON file path."""
    return extract_refund_inputs(_load_json(filepath))


# ---------------------------------------------------------------------------
# Validation
# ---------------------------------------------------------------------------

def validate_structure(json_data: dict) -> List[str]:
    """Validate GSTR-3B JSON structure and return list of errors.
    
    Returns:
        List of error messages (empty if valid)
    """
    errors: List[str] = []
    
    summary = json_data.get("summary")
    if not isinstance(summary, dict):
        errors.append("Missing or invalid 'summary' object")
        return errors
    
    data = summary.get("data")
    if not isinstance(data, dict):
        errors.append("Missing or invalid 'summary.data' object")
        return errors
    
    # Check required fields
    if not data.get("gstin") and not json_data.get("gstin"):
        errors.append("Missing required field: gstin")
    
    if not data.get("rtnprd") and not data.get("fp") and not json_data.get("rtnprd"):
        errors.append("Missing required field: rtnprd/fp (return period)")
    
    # Validate gstin format
    gstin = str(data.get("gstin") or json_data.get("gstin") or "").upper()
    if gstin and not re.match(r"^[0-9]{2}[A-Z]{5}[0-9]{4}[A-Z][A-Z0-9][Z][A-Z0-9]$", gstin):
        errors.append(f"Invalid GSTIN format: {gstin}")
    
    # Check sup_details structure
    sup_details = data.get("sup_details")
    if sup_details is not None and not isinstance(sup_details, dict):
        errors.append("'sup_details' should be a dict")
    
    # Check itc_elg structure
    itc_elg = data.get("itc_elg")
    if itc_elg is not None and not isinstance(itc_elg, dict):
        errors.append("'itc_elg' should be a dict")
    
    return errors


def validate_totals(json_data: dict) -> GSTR3BValidationResult:
    """Validate GSTR-3B totals and return comprehensive validation result."""
    try:
        metadata = extract_metadata(json_data)
    except Exception as e:
        return GSTR3BValidationResult(
            period="",
            is_valid=False,
            errors=[str(e)],
        )
    
    errors = validate_structure(json_data)
    section_totals = extract_supply_totals(json_data)
    
    return GSTR3BValidationResult(
        period=metadata.period,
        is_valid=len(errors) == 0,
        errors=errors,
        section_totals=section_totals,
    )


# ---------------------------------------------------------------------------
# Main flattening functions
# ---------------------------------------------------------------------------

def flatten_gstr3b(json_data: dict) -> Dict[str, List[dict]]:
    """Flatten GSTR-3B JSON to summary row.
    
    Args:
        json_data: Parsed GSTR-3B JSON dict
        
    Returns:
        Dict with 'summary' key containing list with single summary row
        
    Raises:
        InvalidGSTR3BJsonError: If JSON cannot be parsed
    """
    rows: Dict[str, List[dict]] = {"summary": []}
    
    summary = json_data.get("summary", {}).get("data", {})
    sup = summary.get("sup_details", {})
    itc = summary.get("itc_elg", {})
    tt = summary.get("tt_val", {})
    
    # Extract period
    rtnprd = summary.get("rtnprd") or summary.get("fp") or json_data.get("rtnprd") or ""
    period = _extract_period_from_rtnprd(rtnprd) or ""
    
    osup = sup.get("osup_det", {})
    ozero = sup.get("osup_zero", {})
    onil = sup.get("osup_nil_exmp", {})
    irev = sup.get("isup_rev", {})
    ongst = sup.get("osup_nongst", {})
    itc_net = itc.get("itc_net", {})
    
    rows["summary"].append({
        "Period": period,
        "Outward_Taxable_TxVal": _to_float(osup.get("txval")),
        "Outward_Taxable_IGST": _to_float(osup.get("iamt")),
        "Outward_Taxable_CGST": _to_float(osup.get("camt")),
        "Outward_Taxable_SGST": _to_float(osup.get("samt")),
        "Outward_Taxable_Cess": _to_float(osup.get("csamt")),
        "Zero_Rated_TxVal": _to_float(ozero.get("txval")),
        "Nil_Exempt_TxVal": _to_float(onil.get("txval")),
        "Inward_RevCharge_TxVal": _to_float(irev.get("txval")),
        "Inward_RevCharge_IGST": _to_float(irev.get("iamt")),
        "Inward_RevCharge_CGST": _to_float(irev.get("camt")),
        "Inward_RevCharge_SGST": _to_float(irev.get("samt")),
        "NonGST_TxVal": _to_float(ongst.get("txval")),
        "ITC_Net_IGST": _to_float(itc_net.get("iamt")),
        "ITC_Net_CGST": _to_float(itc_net.get("camt")),
        "ITC_Net_SGST": _to_float(itc_net.get("samt")),
        "ITC_Net_Cess": _to_float(itc_net.get("csamt")),
        "Total_Tax_Payable": _to_float(tt.get("tt_pay")),
        "Total_Paid_Cash": _to_float(tt.get("tt_csh_pd")),
        "Total_Paid_ITC": _to_float(tt.get("tt_itc_pd")),
    })
    return rows


def flatten_gstr3b_from_file(filepath: Path) -> Dict[str, List[dict]]:
    """Flatten GSTR-3B from a JSON file path.
    
    Args:
        filepath: Path to GSTR-3B JSON file
        
    Returns:
        Dict with 'summary' key containing list with single summary row
        
    Raises:
        InvalidGSTR3BJsonError: If file cannot be read or parsed
    """
    json_data = _load_json(filepath)
    return flatten_gstr3b(json_data)


def gstr3b_row_totals(json_data: dict) -> Dict[str, Dict[str, float]]:
    """Extract section-wise totals for GSTR-1/3B reconciliation.
    
    Args:
        json_data: Parsed GSTR-3B JSON dict
        
    Returns:
        Dict mapping section key to totals dict with keys: txval, iamt, camt, samt, csamt
    """
    return extract_supply_totals(json_data)


def gstr3b_row_totals_from_file(filepath: Path) -> Dict[str, Dict[str, float]]:
    """Extract section-wise totals from a GSTR-3B JSON file path."""
    return gstr3b_row_totals(_load_json(filepath))


def to_summary_dataclass(json_data: dict) -> GSTR3BSummary:
    """Convert GSTR-3B JSON to GSTR3BSummary dataclass.
    
    Args:
        json_data: Parsed GSTR-3B JSON dict
        
    Returns:
        GSTR3BSummary with extracted values
    """
    summary = json_data.get("summary", {}).get("data", {})
    sup = summary.get("sup_details", {})
    itc = summary.get("itc_elg", {})
    tt = summary.get("tt_val", {})
    
    # Extract period and gstin
    rtnprd = summary.get("rtnprd") or summary.get("fp") or json_data.get("rtnprd") or ""
    period = _extract_period_from_rtnprd(rtnprd) or ""
    gstin = str(summary.get("gstin") or json_data.get("gstin") or "").strip().upper()
    
    osup = sup.get("osup_det", {})
    ozero = sup.get("osup_zero", {})
    onil = sup.get("osup_nil_exmp", {})
    irev = sup.get("isup_rev", {})
    ongst = sup.get("osup_nongst", {})
    itc_net = itc.get("itc_net", {})
    
    return GSTR3BSummary(
        period=period,
        gstin=gstin,
        outward_taxable_txval=_to_float(osup.get("txval")),
        outward_taxable_igst=_to_float(osup.get("iamt")),
        outward_taxable_cgst=_to_float(osup.get("camt")),
        outward_taxable_sgst=_to_float(osup.get("samt")),
        outward_taxable_cess=_to_float(osup.get("csamt")),
        zero_rated_txval=_to_float(ozero.get("txval")),
        zero_rated_igst=_to_float(ozero.get("iamt")),
        nil_exempt_txval=_to_float(onil.get("txval")),
        inward_revcharge_txval=_to_float(irev.get("txval")),
        inward_revcharge_igst=_to_float(irev.get("iamt")),
        inward_revcharge_cgst=_to_float(irev.get("camt")),
        inward_revcharge_sgst=_to_float(irev.get("samt")),
        nongst_txval=_to_float(ongst.get("txval")),
        itc_net_igst=_to_float(itc_net.get("iamt")),
        itc_net_cgst=_to_float(itc_net.get("camt")),
        itc_net_sgst=_to_float(itc_net.get("samt")),
        itc_net_cess=_to_float(itc_net.get("csamt")),
        total_tax_payable=_to_float(tt.get("tt_pay")),
        total_paid_cash=_to_float(tt.get("tt_csh_pd")),
        total_paid_itc=_to_float(tt.get("tt_itc_pd")),
    )


def to_summary_dataclass_from_file(filepath: Path) -> GSTR3BSummary:
    """Convert GSTR-3B JSON file to GSTR3BSummary dataclass."""
    return to_summary_dataclass(_load_json(filepath))


# ---------------------------------------------------------------------------
# Export-compatible flatten (accepts period parameter)
# ---------------------------------------------------------------------------

def flatten_for_export(data: dict, period: str) -> Dict[str, List[dict]]:
    """Flatten GSTR-3B JSON into a single summary row.
    
    This function is compatible with export.py's expected format.
    Uses the provided period instead of extracting from JSON.
    
    Args:
        data: Parsed GSTR-3B JSON dict
        period: Period string (MMYYYY)
        
    Returns:
        Dict with 'summary' key containing list with single summary row
    """
    rows: Dict[str, List[dict]] = {"summary": []}
    
    summary = data.get("summary", {}).get("data", {})
    sup = summary.get("sup_details", {})
    itc = summary.get("itc_elg", {})
    tt = summary.get("tt_val", {})
    
    osup = sup.get("osup_det", {})
    ozero = sup.get("osup_zero", {})
    onil = sup.get("osup_nil_exmp", {})
    irev = sup.get("isup_rev", {})
    ongst = sup.get("osup_nongst", {})
    itc_net = itc.get("itc_net", {})
    
    rows["summary"].append({
        "Period": period,
        "Outward_Taxable_TxVal": osup.get("txval", 0),
        "Outward_Taxable_IGST": osup.get("iamt", 0),
        "Outward_Taxable_CGST": osup.get("camt", 0),
        "Outward_Taxable_SGST": osup.get("samt", 0),
        "Outward_Taxable_Cess": osup.get("csamt", 0),
        "Zero_Rated_TxVal": ozero.get("txval", 0),
        "Nil_Exempt_TxVal": onil.get("txval", 0),
        "Inward_RevCharge_TxVal": irev.get("txval", 0),
        "Inward_RevCharge_IGST": irev.get("iamt", 0),
        "Inward_RevCharge_CGST": irev.get("camt", 0),
        "Inward_RevCharge_SGST": irev.get("samt", 0),
        "NonGST_TxVal": ongst.get("txval", 0),
        "ITC_Net_IGST": itc_net.get("iamt", 0),
        "ITC_Net_CGST": itc_net.get("camt", 0),
        "ITC_Net_SGST": itc_net.get("samt", 0),
        "ITC_Net_Cess": itc_net.get("csamt", 0),
        "Total_Tax_Payable": tt.get("tt_pay", 0),
        "Total_Paid_Cash": tt.get("tt_csh_pd", 0),
        "Total_Paid_ITC": tt.get("tt_itc_pd", 0),
    })
    return rows
