from __future__ import annotations

from typing import Optional, Tuple

from Application.processing.reco.shared import (
    STATUS_EWB_BELOW_THRESHOLD,
    STATUS_EWB_DISTANCE_EXEMPT,
    STATUS_EWB_GOODS_EXEMPT,
    STATUS_EWB_MATCH,
    STATUS_EWB_MISSING,
    STATUS_EWB_NA,
    STATUS_EWB_STATE_EXEMPT,
    STATUS_EWB_VALUE_MISMATCH,
    STATUS_EWB_VOLUNTARY,
    STATUS_FUZZY,
    STATUS_IN_EINV_ONLY,
    STATUS_IN_EWB_ONLY,
    STATUS_IN_G1_ONLY,
    STATUS_MATCH,
    STATUS_MISMATCH,
    STATUS_MINOR_MISMATCH,
    normalize_gstin,
    fmt_date,
    round2,
    to_text,
)
from Application.processing.reco.gstr1_ewb_einv.ewb_threshold import (
    EWB_STATUS_BELOW_THRESHOLD,
    EWB_STATUS_DISTANCE_EXEMPT,
    EWB_STATUS_GOODS_EXEMPT,
    EWB_STATUS_MATCH,
    EWB_STATUS_MISSING,
    EWB_STATUS_NOT_APPLICABLE,
    EWB_STATUS_STATE_EXEMPT,
    EWB_STATUS_VALUE_MISMATCH,
    EWB_STATUS_VOLUNTARY,
    classify_ewb_presence,
    get_threshold,
)

# Section families
_B2B_SECTIONS = {"B2B", "B2BA"}
_CDN_SECTIONS = {"CDNR", "CDNRA", "CDNUR", "CDNURA"}
_EXP_SECTIONS = {"EXP", "EXPA"}
_HSN_SECTIONS = {"HSN"}
_EWB_CHECK_SECTIONS = _B2B_SECTIONS | _CDN_SECTIONS | _EXP_SECTIONS
_EINV_CHECK_SECTIONS = {"B2B", "B2BA", "CDNR", "CDNRA"}

def _match_key_b2b(row: dict) -> Tuple[str, str]:
    """Match key for B2B/B2BA: (normalised_inv_no, recipient_gstin)."""
    return (
        str(row.get("_inv_norm", "")).strip().upper(),
        normalize_gstin(row.get("recipient_gstin", "")),
    )


def _match_key_cdn(row: dict) -> Tuple[str, str]:
    """Match key for CDNR/CDNRA/CDNUR/CDNURA: (normalised_note_no, recipient_gstin)."""
    # document_no in CDNR holds the note number
    return (
        str(row.get("_inv_norm", "")).strip().upper(),
        normalize_gstin(row.get("recipient_gstin", "")),
    )


def _match_key_exp(row: dict) -> Tuple[str, str]:
    """Match key for EXP/EXPA: (normalised_inv_no, export_type)."""
    return (
        str(row.get("_inv_norm", "")).strip().upper(),
        to_text(row.get("export_type", "")).strip().upper(),
    )


def _match_key_hsn(row: dict) -> Tuple[str, str]:
    """Match key for HSN aggregate: (hsn_code, rate)."""
    return (
        to_text(row.get("hsn_code", "")).strip().upper(),
        str(round2(row.get("rate", 0))),
    )


# ===========================================================================
# SECTION 2: Output row builder
# ===========================================================================

def _empty_side() -> dict:
    """Return a zeroed placeholder for a missing source side."""
    return {
        "recipient_gstin": "",
        "trade_name": "",
        "document_no": "",
        "document_date": "",
        "document_value": None,
        "taxable_value": None,
        "igst": None,
        "cgst": None,
        "sgst": None,
        "cess": None,
        "section": "",
        "irn": "",
        "einv_status": "",
        "autopop_status": "",
        "export_type": "",
        "hsn_code": "",
        "rate": None,
    }


def _build_reco_row(
    *,
    g1: Optional[dict],
    ewb: Optional[dict],
    einv: Optional[dict],
    ewb_status: str,
    einv_status_reco: str,
    overall_status: str,
    match_step: str,
    ewb_threshold_label: str,
    ewb_threshold_value: int,
    notes: str,
) -> dict:
    """Build a single full_reco output row from matched/unmatched sources.

    Prefixes: G1, EWB, EInv on each column.
    Difference columns: G1 value − EWB value (taxable only; IGST/CGST/SGST
      deferred to future when EWB provides full tax split).
    """
    g  = g1   or _empty_side()
    w  = ewb  or _empty_side()
    e  = einv or _empty_side()

    # ── G1 columns ────────────────────────────────────────────────────────────
    g1_section      = to_text(g.get("section", "")).upper()
    g1_gstin        = normalize_gstin(g.get("recipient_gstin", ""))
    g1_name         = to_text(g.get("trade_name", ""))
    g1_inv_no       = to_text(g.get("document_no", ""))
    g1_inv_dt       = fmt_date(g.get("document_date"))
    g1_inv_val      = round2(g.get("document_value")) if g.get("document_value") is not None else None
    g1_taxable      = round2(g.get("taxable_value")) if g.get("taxable_value") is not None else None
    g1_igst         = round2(g.get("igst", 0))
    g1_cgst         = round2(g.get("cgst", 0))
    g1_sgst         = round2(g.get("sgst", 0))
    g1_cess         = round2(g.get("cess", 0))
    g1_rate         = round2(g.get("rate", 0))
    g1_hsn          = to_text(g.get("hsn_code", ""))
    g1_pos          = to_text(g.get("place_of_supply", ""))
    g1_reverse_chg  = to_text(g.get("reverse_charge", ""))

    # ── EWB columns ───────────────────────────────────────────────────────────
    ewb_inv_no      = to_text(w.get("document_no", ""))
    ewb_inv_dt      = fmt_date(w.get("document_date"))
    ewb_inv_val     = round2(w.get("document_value")) if w.get("document_value") is not None else None
    ewb_taxable     = round2(w.get("taxable_value")) if w.get("taxable_value") is not None else None
    ewb_cess        = round2(w.get("cess", 0)) if ewb else None
    ewb_rate        = round2(w.get("rate", 0)) if ewb else None
    ewb_applicable_pct = to_text(w.get("applicable_tax_rate_pct", ""))

    # ── EInv columns ─────────────────────────────────────────────────────────
    einv_inv_no     = to_text(e.get("document_no", ""))
    einv_inv_dt     = fmt_date(e.get("document_date"))
    einv_inv_val    = round2(e.get("document_value")) if e.get("document_value") is not None else None
    einv_taxable    = round2(e.get("taxable_value")) if e.get("taxable_value") is not None else None
    einv_igst       = round2(e.get("igst", 0)) if einv else None
    einv_cgst       = round2(e.get("cgst", 0)) if einv else None
    einv_sgst       = round2(e.get("sgst", 0)) if einv else None
    einv_cess       = round2(e.get("cess", 0)) if einv else None
    einv_irn        = to_text(e.get("irn", ""))
    einv_irn_dt     = fmt_date(e.get("irn_date")) if einv else ""
    einv_portal_status = to_text(e.get("einv_status", ""))
    einv_autopop    = to_text(e.get("autopop_status", ""))

    # ── Difference columns (G1 − EWB, taxable only) ──────────────────────────
    # IGST/CGST/SGST diff deferred: EWB B2B has no tax-type split.
    # TODO (future): When full EWB API provides tax split, compute
    #   diff_igst = g1_igst − ewb_igst, etc.
    diff_taxable = (
        round2(g1_taxable - ewb_taxable)
        if g1_taxable is not None and ewb_taxable is not None
        else None
    )
    diff_cess = (
        round2(g1_cess - ewb_cess)
        if ewb_cess is not None
        else None
    )

    return {
        # ── Section / identifiers ──────────────────────────────────────────
        "Section":              g1_section or to_text(w.get("section", "")).upper() or to_text(e.get("section", "")).upper(),
        # ── G1 side ────────────────────────────────────────────────────────
        "G1 GSTIN":             g1_gstin,
        "G1 Name":              g1_name,
        "G1 Inv No":            g1_inv_no,
        "G1 Inv Dt":            g1_inv_dt,
        "G1 Inv Val":           g1_inv_val,
        "G1 Taxable":           g1_taxable,
        "G1 IGST":              g1_igst,
        "G1 CGST":              g1_cgst,
        "G1 SGST":              g1_sgst,
        "G1 Cess":              g1_cess,
        "G1 Rate":              g1_rate,
        "G1 HSN":               g1_hsn,
        "G1 POS":               g1_pos,
        "G1 RC":                g1_reverse_chg,
        # ── EWB side ───────────────────────────────────────────────────────
        "EWB Inv No":           ewb_inv_no,
        "EWB Inv Dt":           ewb_inv_dt,
        "EWB Inv Val":          ewb_inv_val,
        "EWB Taxable":          ewb_taxable,
        "EWB Cess":             ewb_cess,
        "EWB Rate":             ewb_rate,
        "EWB Appl %":           ewb_applicable_pct,
        # ── E-Invoice side ─────────────────────────────────────────────────
        "EInv Inv No":          einv_inv_no,
        "EInv Inv Dt":          einv_inv_dt,
        "EInv Inv Val":         einv_inv_val,
        "EInv Taxable":         einv_taxable,
        "EInv IGST":            einv_igst,
        "EInv CGST":            einv_cgst,
        "EInv SGST":            einv_sgst,
        "EInv Cess":            einv_cess,
        "EInv IRN":             einv_irn,
        "EInv IRN Dt":          einv_irn_dt,
        "EInv Status":          einv_portal_status,
        "EInv Autopop":         einv_autopop,
        # ── Difference columns ─────────────────────────────────────────────
        "Diff Taxable":         diff_taxable,
        "Diff Cess":            diff_cess,
        # TODO (future): "Diff IGST", "Diff CGST", "Diff SGST" when EWB provides tax split
        # ── EWB threshold info ─────────────────────────────────────────────
        "EWB Threshold":        ewb_threshold_label,
        "EWB Threshold Value":  ewb_threshold_value if ewb_threshold_value > 0 else "",
        # ── Status columns ─────────────────────────────────────────────────
        "EWB Status":           ewb_status,
        "EInv Reco Status":     einv_status_reco,
        "Match Step":           match_step,
        "Status":               overall_status,
        "Notes":                notes,
    }
_EWB_TAXABLE_TOLERANCE: float = 1.0   # Rs. 1 tolerance — tighter than 2B reco (Rs. 5)
_EWB_AMOUNT_TOLERANCE: float = 0.05   # Rs. 0.05 for cess

# Fuzzy threshold for EWB invoice matching — kept same as 2B reco
_FUZZY_THRESHOLD: float = 0.90

# Date tolerance for EWB date matching (EWB date should match G1 invoice date)
_DATE_TOLERANCE_DAYS: int = 0   # Strict by default; EWB date = invoice date
def _ewb_threshold_for_row(
    g1_row: dict,
    ewb_found: bool,
) -> Tuple[str, str, int]:
    """Run threshold engine for a G1 row and return (ewb_status, threshold_label, threshold_value).

    ewb_status is one of the EWB_STATUS_* constants from ewb_threshold.py,
    which the caller maps to reco_utils STATUS_EWB_* for the output row.

    Also applies:
    - Section-level EWB N/A (B2CS, AT, NIL etc.)  → EWB_STATUS_NOT_APPLICABLE
    - HSN goods exemption check using G1 HSN code
    """
    # Section-level N/A check
    if not g1_row.get("_ewb_applicable", True):
        return EWB_STATUS_NOT_APPLICABLE, "EWB N/A (section)", 0

    invoice_value = round2(g1_row.get("document_value", 0))
    supplier_gstin = normalize_gstin(g1_row.get("gstin", ""))
    pos = to_text(g1_row.get("place_of_supply", ""))
    hsn = to_text(g1_row.get("hsn_code", ""))

    threshold = get_threshold(
        supplier_gstin=supplier_gstin,
        pos=pos,
        invoice_value=invoice_value,
        hsn=hsn,
    )

    ewb_status_raw = classify_ewb_presence(
        threshold_result=threshold,
        invoice_value=invoice_value,
        ewb_exists=ewb_found,
    )

    return ewb_status_raw, threshold.threshold_label, threshold.threshold_applied


def _map_ewb_status(ewb_status_raw: str) -> str:
    """Map ewb_threshold EWB_STATUS_* → reco_utils STATUS_EWB_* constants.

    Both modules define the same string values (by design) so this is
    largely an identity mapping — but kept explicit for safety.
    """
    return {
        EWB_STATUS_MATCH:            STATUS_EWB_MATCH,
        EWB_STATUS_VALUE_MISMATCH:   STATUS_EWB_VALUE_MISMATCH,
        EWB_STATUS_MISSING:          STATUS_EWB_MISSING,
        EWB_STATUS_BELOW_THRESHOLD:  STATUS_EWB_BELOW_THRESHOLD,
        EWB_STATUS_VOLUNTARY:        STATUS_EWB_VOLUNTARY,
        EWB_STATUS_GOODS_EXEMPT:     STATUS_EWB_GOODS_EXEMPT,
        EWB_STATUS_STATE_EXEMPT:     STATUS_EWB_STATE_EXEMPT,
        EWB_STATUS_DISTANCE_EXEMPT:  STATUS_EWB_DISTANCE_EXEMPT,
        EWB_STATUS_NOT_APPLICABLE:   STATUS_EWB_NA,
    }.get(ewb_status_raw, ewb_status_raw)


def _ewb_value_check(g1_row: dict, ewb_row: dict) -> str:
    """Compare G1 vs EWB taxable values and return EWB match status.

    Returns STATUS_EWB_MATCH or STATUS_EWB_VALUE_MISMATCH.
    """
    g1_taxable  = round2(g1_row.get("taxable_value", 0))
    ewb_taxable = round2(ewb_row.get("taxable_value", 0))
    if abs(g1_taxable - ewb_taxable) <= _EWB_TAXABLE_TOLERANCE:
        return STATUS_EWB_MATCH
    return STATUS_EWB_VALUE_MISMATCH


# ===========================================================================
# SECTION 6: E-Invoice status determination for a matched EInv row
# ===========================================================================

def _einv_reco_status(g1_row: dict, einv_row: dict) -> Tuple[str, str]:
    """Determine E-Invoice reco status and notes for a matched pair.

    Returns (status_string, notes_string).
    """
    if not einv_row.get("_irn_valid", True):
        return "einv_cancelled", "IRN cancelled on portal"

    # Taxable value comparison
    g1_taxable   = round2(g1_row.get("taxable_value", 0))
    einv_taxable = round2(einv_row.get("taxable_value", 0))
    taxable_diff = abs(g1_taxable - einv_taxable)

    if taxable_diff > _EWB_TAXABLE_TOLERANCE:
        return "einv_value_mismatch", f"Taxable diff: {taxable_diff:.2f}"

    autopop = einv_row.get("_autopop_ok", False)
    if not autopop:
        autopop_raw = to_text(einv_row.get("autopop_status", "")).strip()
        return "einv_matched_autopop_pending", f"Autopop status: {autopop_raw or 'not populated'}"

    return "einv_matched", ""


# ===========================================================================
# SECTION 7: Overall status derivation
# ===========================================================================

def _overall_status(ewb_status: str, einv_status_reco: str, section: str) -> str:
    """Derive the top-level Status column value from EWB + EInv statuses.

    Priority:
      1. If EWB is missing/mismatch — that's the primary issue
      2. If EInv is mismatched/cancelled — secondary issue
      3. If both matched — STATUS_MATCH
    """
    # EWB issues take priority (EWB is mandatory compliance)
    if ewb_status == STATUS_EWB_MISSING:
        return STATUS_EWB_MISSING
    if ewb_status == STATUS_EWB_VALUE_MISMATCH:
        return STATUS_EWB_VALUE_MISMATCH

    # EInv issues (only for sections where EInv applies)
    if section in _EINV_CHECK_SECTIONS:
        if einv_status_reco == "einv_cancelled":
            return STATUS_MISMATCH
        if einv_status_reco == "einv_value_mismatch":
            return STATUS_MINOR_MISMATCH

    # All good / not applicable
    if ewb_status in (STATUS_EWB_MATCH, STATUS_EWB_VOLUNTARY,
                       STATUS_EWB_BELOW_THRESHOLD, STATUS_EWB_GOODS_EXEMPT,
                       STATUS_EWB_STATE_EXEMPT, STATUS_EWB_DISTANCE_EXEMPT,
                       STATUS_EWB_NA):
        return STATUS_MATCH

    # Fall back to EWB status as-is
    return ewb_status
