"""Shared reconciliation helpers — used by all reco modules.

Common normalization and matching helpers for reconciliation workflows.

Import:
  from Application.processing.reco.shared import (
      round2, to_text, is_empty,
      normalize_gstin, normalize_invoice_no_basic, normalize_invoice_no_step2,
      parse_any_date, dates_within_tolerance,
      invoice_matches, filter_candidates_by_date, filter_candidates_by_invoice,
      best_candidate_index, fuzzy_ratio, build_fuzzy_key,
      amounts_key, exact_amounts_match,
      TriangularRecoResult,
      STATUS_MATCH, STATUS_MINOR_MISMATCH, STATUS_MISMATCH, STATUS_FUZZY,
      STATUS_IN_G1_ONLY, STATUS_IN_EWB_ONLY, STATUS_IN_EINV_ONLY,
      STATUS_EWB_BELOW_THRESHOLD, STATUS_EWB_VOLUNTARY,
      STATUS_EWB_GOODS_EXEMPT, STATUS_EWB_STATE_EXEMPT,
      STATUS_EWB_MISSING, STATUS_EWB_NA,
      STATUS_DISPLAY, STATUS_ORDER,
  )

# TODO (wiring): Update any remaining legacy reco scripts to import this
#   module from Application.processing.reco.shared without changing logic.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import date, datetime
from decimal import Decimal, ROUND_HALF_UP
from difflib import SequenceMatcher
from pathlib import Path
from typing import Dict, List, Optional, Sequence, Tuple

import pandas as pd


# ===========================================================================
# SECTION 1: Status constants
# ===========================================================================

# ── Shared / generic statuses (same as gstr2bpurchasereco) ──────────────────
STATUS_MATCH          = "match"
STATUS_MINOR_MISMATCH = "minor_mismatch"
STATUS_MISMATCH       = "mismatch"
STATUS_FUZZY          = "fuzzy_match"

# ── GSTR-1 reco — "one side only" statuses ──────────────────────────────────
STATUS_IN_G1_ONLY   = "in_g1_only"     # Present in GSTR-1, absent in both EWB & EInv
STATUS_IN_EWB_ONLY  = "in_ewb_only"    # Present in EWB, absent in GSTR-1 & EInv
STATUS_IN_EINV_ONLY = "in_einv_only"   # Present in E-Invoice, absent in GSTR-1 & EWB

# ── EWB-specific statuses ────────────────────────────────────────────────────
STATUS_EWB_MATCH           = "ewb_match"           # G1 ↔ EWB matched (exact/normal)
STATUS_EWB_VALUE_MISMATCH  = "ewb_value_mismatch"  # Matched by key but amounts differ
STATUS_EWB_MISSING         = "ewb_missing"         # G1 present, no EWB found, above threshold
STATUS_EWB_BELOW_THRESHOLD = "ewb_below_threshold" # G1 present, no EWB, value below threshold — OK by design
STATUS_EWB_VOLUNTARY       = "ewb_voluntary"       # EWB generated even though value is below threshold — show in output
STATUS_EWB_GOODS_EXEMPT    = "ewb_goods_exempt"    # EWB not required — exempt goods (Rule 138(14))
STATUS_EWB_STATE_EXEMPT    = "ewb_state_exempt"    # EWB not required — state has NIL threshold (e.g. Kerala, J&K)
STATUS_EWB_DISTANCE_EXEMPT = "ewb_distance_exempt" # EWB not required — distance < 1 km (future use)
STATUS_EWB_NA              = "ewb_na"              # EWB not applicable for this section (e.g. B2CS, AT)

# ── Human-readable display labels ───────────────────────────────────────────
STATUS_DISPLAY: Dict[str, str] = {
    STATUS_MATCH:              "Match",
    STATUS_MINOR_MISMATCH:     "Minor Mismatch",
    STATUS_MISMATCH:           "Mismatch",
    STATUS_FUZZY:              "Fuzzy Match",
    STATUS_IN_G1_ONLY:         "In GSTR-1 Only",
    STATUS_IN_EWB_ONLY:        "In EWB Only",
    STATUS_IN_EINV_ONLY:       "In E-Invoice Only",
    STATUS_EWB_MATCH:          "EWB Matched",
    STATUS_EWB_VALUE_MISMATCH: "EWB Value Mismatch",
    STATUS_EWB_MISSING:        "EWB Missing",
    STATUS_EWB_BELOW_THRESHOLD:"EWB Not Required (Below Threshold)",
    STATUS_EWB_VOLUNTARY:      "EWB Voluntary (Below Threshold)",
    STATUS_EWB_GOODS_EXEMPT:   "EWB Not Required (Exempt Goods)",
    STATUS_EWB_STATE_EXEMPT:   "EWB Not Required (State Exempt)",
    STATUS_EWB_DISTANCE_EXEMPT:"EWB Not Required (Short Distance)",
    STATUS_EWB_NA:             "EWB N/A",
}

# Priority order for Summary sheet grouping (lower index = higher priority)
STATUS_ORDER: List[str] = [
    STATUS_MATCH,
    STATUS_EWB_MATCH,
    STATUS_FUZZY,
    STATUS_MINOR_MISMATCH,
    STATUS_MISMATCH,
    STATUS_EWB_VALUE_MISMATCH,
    STATUS_EWB_MISSING,
    STATUS_EWB_BELOW_THRESHOLD,
    STATUS_EWB_VOLUNTARY,
    STATUS_EWB_GOODS_EXEMPT,
    STATUS_EWB_STATE_EXEMPT,
    STATUS_EWB_DISTANCE_EXEMPT,
    STATUS_EWB_NA,
    STATUS_IN_G1_ONLY,
    STATUS_IN_EWB_ONLY,
    STATUS_IN_EINV_ONLY,
]


# ===========================================================================
# SECTION 2: Result dataclass
# ===========================================================================

@dataclass(frozen=True)
class TriangularRecoResult:
    """Return value from the GSTR-1 × EWB × E-Invoice reco engine."""
    out_path: Path                      # Path to the generated Excel workbook
    g1_rows: int                        # Total GSTR-1 rows processed
    ewb_rows: int                       # Total EWB rows processed
    einv_rows: int                      # Total E-Invoice rows processed
    matched_rows: int                   # Rows matched across all 3 sources
    g1_only_rows: int                   # In GSTR-1 but absent from EWB & EInv
    ewb_only_rows: int                  # In EWB but absent from GSTR-1 & EInv
    einv_only_rows: int                 # In EInv but absent from GSTR-1 & EWB
    ewb_below_threshold: int            # Rows correctly without EWB (below threshold)
    ewb_voluntary: int                  # Rows with EWB generated below threshold
    ewb_missing: int                    # Rows where EWB is expected but absent
    counts_by_status: Dict[str, int]    # Status → row count for Summary sheet


# ===========================================================================
# SECTION 3: Scalar helpers
# Shared checks and conversions for individual field values.
# ===========================================================================

def is_empty(value: object) -> bool:
    """Return True if value is None, NaN, or pd.NA."""
    if value is None:
        return True
    try:
        return bool(pd.isna(value))  # type: ignore[arg-type]
    except Exception:
        return False


def to_text(value: object) -> str:
    """Convert value to string; return '' for None/NaN (prevents literal 'nan')."""
    if is_empty(value):
        return ""
    return str(value)


def round2(value: object) -> float:
    """Round to 2 decimal places using ROUND_HALF_UP. Returns 0.0 for empty."""
    if is_empty(value):
        return 0.0
    try:
        d = Decimal(str(value).strip() if value is not None else "0")
    except Exception:
        return 0.0
    if d.is_nan():
        return 0.0
    return float(d.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP))


# ===========================================================================
# SECTION 4: GSTIN and invoice normalisation
# ===========================================================================

def normalize_gstin(gstin: object) -> str:
    """Uppercase and strip GSTIN. Returns '' for empty."""
    return to_text(gstin).strip().upper()


def normalize_invoice_no_basic(inv: object) -> str:
    """Step 1 normalisation: strip only. No character removal."""
    return to_text(inv).strip()


def normalize_invoice_no_step2(inv: object, *, strip_leading_zeros: bool = False) -> str:
    """Step 2 normalisation: uppercase, remove '-' and '/', optionally strip leading zeros."""
    s = to_text(inv).strip().upper()
    s = s.replace("-", "").replace("/", "")
    if strip_leading_zeros and s:
        s = s.lstrip("0") or "0"
    return s


# ===========================================================================
# SECTION 5: Date helpers
# ===========================================================================

# Date formats tried in order — dayfirst formats first (GST portal uses DD-MM-YYYY)
_DATE_FORMATS = (
    "%d-%m-%Y", "%d/%m/%Y", "%Y-%m-%d", "%Y/%m/%d",
    "%d-%m-%y", "%d/%m/%y",
    "%d-%b-%Y", "%d-%b-%y", "%d/%b/%Y", "%d/%b/%y",
)


def parse_any_date(value: object) -> Optional[date]:
    """Parse a date from any common string format or native date/datetime.

    Returns None on failure — callers must handle None explicitly.
    Tries strptime formats first (fast), then pd.to_datetime as fallback.
    """
    if value is None:
        return None
    if isinstance(value, date) and not isinstance(value, datetime):
        return value
    if isinstance(value, datetime):
        return value.date()

    s = str(value).strip()
    if not s:
        return None

    for fmt in _DATE_FORMATS:
        try:
            return datetime.strptime(s, fmt).date()
        except Exception:
            pass

    # Fallback: pandas is more lenient
    try:
        dt = pd.to_datetime(s, errors="coerce", dayfirst=True)
        if pd.isna(dt):
            return None
        return dt.date()
    except Exception:
        return None


def dates_within_tolerance(d1: object, d2: object, *, tolerance_days: int = 0) -> bool:
    """Return True if both values are dates and differ by at most tolerance_days."""
    if not (isinstance(d1, date) and isinstance(d2, date)):
        return False
    return abs((d1 - d2).days) <= max(0, int(tolerance_days or 0))


# ===========================================================================
# SECTION 6: Invoice matching helpers
# ===========================================================================

def invoice_matches(
    inv1: object,
    inv2: object,
    *,
    allow_suffix_match: bool = False,
    min_suffix_len: int = 5,
) -> bool:
    """Return True if inv1 and inv2 are the same invoice number.

    allow_suffix_match: also match if the shorter string is a suffix of the longer.
    This handles cases like portal storing '0/2024-25/001' vs books storing '001'.
    min_suffix_len: minimum characters in the shorter string before suffix match applies.
    """
    s1 = to_text(inv1).strip().upper()
    s2 = to_text(inv2).strip().upper()
    if not s1 or not s2:
        return False
    if s1 == s2:
        return True
    if not allow_suffix_match:
        return False
    shorter = s1 if len(s1) <= len(s2) else s2
    longer  = s2 if len(s2) >= len(s1) else s1
    if len(shorter) < max(1, int(min_suffix_len or 0)):
        return False
    return longer.endswith(shorter)


def filter_candidates_by_date(
    cand: pd.DataFrame,
    doc_date: object,
    *,
    date_col: str = "document_date",
    tolerance_days: int = 0,
) -> pd.DataFrame:
    """Filter candidate DataFrame to rows whose date matches doc_date within tolerance.

    date_col: column name in cand that holds the date (already parsed to date objects).
    Returns empty DataFrame if doc_date is not a date instance.
    """
    if not isinstance(doc_date, date):
        return cand.iloc[0:0]
    if max(0, int(tolerance_days or 0)) == 0:
        return cand[cand[date_col] == doc_date]
    return cand[
        cand[date_col].apply(
            lambda d: dates_within_tolerance(d, doc_date, tolerance_days=tolerance_days)
        )
    ]


def filter_candidates_by_invoice(
    cand: pd.DataFrame,
    inv_key: str,
    *,
    normalize_inv: bool,
    invoice_col: str = "document_no",
    norm_col: str = "_inv_norm",
    allow_suffix_match: bool = False,
) -> pd.DataFrame:
    """Filter candidate DataFrame to rows whose invoice number matches inv_key.

    normalize_inv: if True, compare against norm_col (pre-normalized); else invoice_col.
    allow_suffix_match: passed through to invoice_matches().
    """
    if not inv_key:
        return cand.iloc[0:0]
    if not normalize_inv:
        return cand[cand[invoice_col].astype(str).str.strip() == inv_key]
    if not allow_suffix_match:
        return cand[cand[norm_col].astype(str).str.strip() == inv_key]
    # Suffix match — must apply row-by-row
    col_values = cand[norm_col]
    if isinstance(col_values, pd.DataFrame):
        col_values = col_values.iloc[:, 0]
    mask = col_values.apply(lambda v: invoice_matches(v, inv_key, allow_suffix_match=True))
    return cand.loc[mask]


# ===========================================================================
# SECTION 7: Amounts helpers
# ===========================================================================

def amounts_key(
    row: dict,
    *,
    taxable_col: str = "taxable_value",
    igst_col: str = "igst",
    cgst_col: str = "cgst",
    sgst_col: str = "sgst",
    cess_col: str = "cess",
) -> Tuple[float, float, float, float, float]:
    """Extract (taxable, igst, cgst, sgst, cess) as rounded floats from a row dict."""
    return (
        round2(row.get(taxable_col, 0)),
        round2(row.get(igst_col, 0)),
        round2(row.get(cgst_col, 0)),
        round2(row.get(sgst_col, 0)),
        round2(row.get(cess_col, 0)),
    )


def exact_amounts_match(
    taxable_a: float,
    taxable_b: float,
    *,
    taxable_tol: float = 0.0,
    igst_a: float = 0.0, igst_b: float = 0.0,
    cgst_a: float = 0.0, cgst_b: float = 0.0,
    sgst_a: float = 0.0, sgst_b: float = 0.0,
    cess_a: float = 0.0, cess_b: float = 0.0,
    amount_tol: float = 0.05,
) -> bool:
    """Return True if all amount pairs are within their respective tolerances."""
    if abs(taxable_a - taxable_b) > max(0.0, float(taxable_tol or 0.0)):
        return False
    tol = max(0.0, float(amount_tol or 0.0))
    return all(
        abs(a - b) <= tol
        for a, b in (
            (igst_a, igst_b),
            (cgst_a, cgst_b),
            (sgst_a, sgst_b),
            (cess_a, cess_b),
        )
    )


# ===========================================================================
# SECTION 8: Candidate selection (best match among multiple hits)
# ===========================================================================

def best_candidate_index(
    source_row: dict,
    candidates: pd.DataFrame,
    *,
    prefer_gstin: bool = True,
    gstin_col: str = "recipient_gstin",
    date_col: str = "document_date",
    taxable_col: str = "taxable_value",
    row_id_col: str = "_row_id",
) -> Optional[int]:
    """Pick the best-matching candidate index from a filtered candidates DataFrame.

    Tie-break priority:
      1. Same GSTIN as source row (if prefer_gstin=True)
      2. Same date as source row
      3. Closest taxable value
      4. Lowest row_id (earliest row — stable sort)

    Returns None if candidates is empty.
    """
    if candidates.empty:
        return None

    src_gstin   = normalize_gstin(source_row.get(gstin_col, ""))
    src_date    = source_row.get(date_col)
    src_taxable = round2(source_row.get(taxable_col, 0))

    def _score(row: pd.Series) -> Tuple[int, int, float, int]:
        same_gstin   = 1 if normalize_gstin(row.get(gstin_col, "")) == src_gstin else 0
        same_date    = 1 if row.get(date_col) == src_date else 0
        taxable_diff = abs(round2(row.get(taxable_col, 0)) - src_taxable)
        rid          = int(row.get(row_id_col) or 0)
        return (
            same_gstin if prefer_gstin else 0,
            same_date,
            -taxable_diff,   # higher is better → negate diff
            -rid,            # lower row_id preferred → negate
        )

    best_idx: Optional[int] = None
    best_score: Optional[Tuple] = None

    for idx, row in candidates.iterrows():
        score = _score(row)
        if best_score is None or score > best_score:
            best_score = score
            try:
                best_idx = int(idx)
            except Exception:
                best_idx = int(str(idx))

    return best_idx


# ===========================================================================
# SECTION 9: Fuzzy matching
# ===========================================================================

def fuzzy_ratio(a: str, b: str) -> float:
    """Return SequenceMatcher similarity ratio in [0.0, 1.0]."""
    return float(SequenceMatcher(None, a, b).ratio())


def build_fuzzy_key(
    row: dict,
    *,
    gstin_col: str = "recipient_gstin",
    inv_norm_col: str = "_inv_norm",
    date_col: str = "document_date",
    taxable_col: str = "taxable_value",
    igst_col: str = "igst",
    cgst_col: str = "cgst",
    sgst_col: str = "sgst",
    cess_col: str = "cess",
) -> str:
    """Build a canonical pipe-delimited key string for fuzzy comparison.

    Format: GSTIN|INV_NORM|DATE_ISO|TAXABLE|IGST|CGST|SGST|CESS
    Used in the fuzzy matching step — amounts must be exact; fuzzy applies only
    to the GSTIN+invoice portion.
    """
    gstin   = normalize_gstin(row.get(gstin_col, ""))
    inv     = to_text(row.get(inv_norm_col, "")).strip().upper()
    dt      = row.get(date_col)
    dt_txt  = dt.isoformat() if isinstance(dt, date) else ""
    taxable, igst, cgst, sgst, cess = amounts_key(
        row,
        taxable_col=taxable_col,
        igst_col=igst_col,
        cgst_col=cgst_col,
        sgst_col=sgst_col,
        cess_col=cess_col,
    )
    return f"{gstin}|{inv}|{dt_txt}|{taxable:.2f}|{igst:.2f}|{cgst:.2f}|{sgst:.2f}|{cess:.2f}"


# ===========================================================================
# SECTION 10: Misc validation helpers
# ===========================================================================

def ensure_required_columns(
    df: pd.DataFrame,
    required: Sequence[str],
    *,
    label: str = "DataFrame",
) -> None:
    """Raise ValueError listing any missing required columns. Strips column whitespace."""
    cols = [str(c).strip() for c in df.columns]
    df.columns = pd.Index(cols)
    missing = [c for c in required if c not in df.columns]
    if missing:
        raise ValueError(f"{label}: Missing required columns: {', '.join(missing)}")


def fmt_date(d: object) -> str:
    """Format a date as DD-MM-YYYY string; returns '' for non-date values."""
    return d.strftime("%d-%m-%Y") if isinstance(d, date) else ""


def fmt_currency(value: object) -> str:
    """Format a float as Indian currency string with 2 decimal places."""
    try:
        return f"{round2(value):,.2f}"
    except Exception:
        return ""
