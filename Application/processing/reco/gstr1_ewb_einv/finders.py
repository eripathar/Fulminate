from __future__ import annotations

from datetime import date
from typing import Optional, Set, Tuple

import pandas as pd

from Application.processing.reco.shared import (
    best_candidate_index,
    build_fuzzy_key,
    dates_within_tolerance,
    filter_candidates_by_date,
    filter_candidates_by_invoice,
    fuzzy_ratio,
    invoice_matches,
    normalize_gstin,
    normalize_invoice_no_step2,
    round2,
    to_text,
)

from .rules import (
    _EWB_AMOUNT_TOLERANCE,
    _B2B_SECTIONS,
    _CDN_SECTIONS,
    _EXP_SECTIONS,
    _match_key_b2b,
    _match_key_cdn,
    _match_key_exp,
    _EWB_TAXABLE_TOLERANCE,
    _FUZZY_THRESHOLD,
    _DATE_TOLERANCE_DAYS,
)

def _find_ewb_for_g1_row(
    g1_row: dict,
    ewb_df: pd.DataFrame,
    *,
    unmatched_ewb: Set[int],
    consume: bool = True,
    date_tolerance_days: int = _DATE_TOLERANCE_DAYS,
    taxable_tolerance: float = _EWB_TAXABLE_TOLERANCE,
    fuzzy_threshold: float = _FUZZY_THRESHOLD,
) -> Tuple[Optional[int], str]:
    """Find the best-matching EWB row for a G1 row using cascade matching.

    Returns (ewb_index, match_step_name) or (None, "") if not found.

    Cascade steps (greedy — same pattern as gstr2bpurchasereco):
      Step 1: exact inv_no + exact GSTIN + exact date + taxable within tolerance
      Step 2: norm_inv  + exact GSTIN + exact date + taxable tolerance
      Step 3: norm_inv  + exact GSTIN + date tolerance + taxable tolerance
      Step 4: suffix_inv + exact GSTIN + date tolerance + taxable tolerance
      Step 5: fuzzy(inv+gstin) + exact date + exact amounts (last resort)

    consume: if True, removes matched EWB index from unmatched_ewb set.
    """
    if ewb_df.empty or not unmatched_ewb:
        return None, ""

    work = ewb_df.loc[list(unmatched_ewb)]
    g1_inv_basic = to_text(g1_row.get("document_no", "")).strip()
    g1_inv_norm  = to_text(g1_row.get("_inv_norm", "")).strip().upper()
    g1_gstin     = normalize_gstin(g1_row.get("recipient_gstin", ""))
    g1_date      = g1_row.get("document_date")
    g1_taxable   = round2(g1_row.get("taxable_value", 0))
    g1_cess      = round2(g1_row.get("cess", 0))

    def _amounts_ok(ewb_row: pd.Series) -> bool:
        """Check taxable (within tolerance) and cess (within tolerance)."""
        t = round2(ewb_row.get("taxable_value", 0))
        c = round2(ewb_row.get("cess", 0))
        return (
            abs(t - g1_taxable) <= taxable_tolerance
            and abs(c - g1_cess) <= _EWB_AMOUNT_TOLERANCE
        )

    def _try_match(
        cand: pd.DataFrame,
        step: str,
        *,
        check_amounts: bool = True,
    ) -> Tuple[Optional[int], str]:
        if cand.empty:
            return None, ""
        if check_amounts:
            cand = cand[cand.apply(_amounts_ok, axis=1)]
        if cand.empty:
            return None, ""
        # For EWB matching: prefer_gstin=True — same GSTIN is a strong signal
        idx = best_candidate_index(
            g1_row,
            cand,
            prefer_gstin=True,
            gstin_col="recipient_gstin",
            date_col="document_date",
            taxable_col="taxable_value",
            row_id_col="_row_id",
        )
        if idx is None:
            return None, ""
        return idx, step

    # ── Step 1: Exact invoice number (basic, no normalisation) ───────────────
    cand = filter_candidates_by_date(work, g1_date, date_col="document_date", tolerance_days=0)
    cand = filter_candidates_by_invoice(cand, g1_inv_basic, normalize_inv=False,
                                         invoice_col="document_no", norm_col="_inv_norm")
    cand = cand[cand["recipient_gstin"].astype(str).str.upper() == g1_gstin]
    idx, step = _try_match(cand, "1_exact")
    if idx is not None:
        if consume:
            unmatched_ewb.discard(idx)
        return idx, step

    # ── Step 2: Normalised invoice number + exact date ───────────────────────
    cand = filter_candidates_by_date(work, g1_date, date_col="document_date", tolerance_days=0)
    cand = filter_candidates_by_invoice(cand, g1_inv_norm, normalize_inv=True,
                                         invoice_col="document_no", norm_col="_inv_norm")
    cand = cand[cand["recipient_gstin"].astype(str).str.upper() == g1_gstin]
    idx, step = _try_match(cand, "2_norm_inv")
    if idx is not None:
        if consume:
            unmatched_ewb.discard(idx)
        return idx, step

    # ── Step 3: Normalised invoice + date tolerance ───────────────────────────
    if date_tolerance_days > 0:
        cand = filter_candidates_by_date(work, g1_date, date_col="document_date",
                                          tolerance_days=date_tolerance_days)
        cand = filter_candidates_by_invoice(cand, g1_inv_norm, normalize_inv=True,
                                             invoice_col="document_no", norm_col="_inv_norm")
        cand = cand[cand["recipient_gstin"].astype(str).str.upper() == g1_gstin]
        idx, step = _try_match(cand, "3_date_tol")
        if idx is not None:
            if consume:
                unmatched_ewb.discard(idx)
            return idx, step

    # ── Step 4: Suffix match (handles prefix-stripped invoice numbers) ────────
    cand = filter_candidates_by_date(work, g1_date, date_col="document_date",
                                      tolerance_days=date_tolerance_days)
    cand = filter_candidates_by_invoice(cand, g1_inv_norm, normalize_inv=True,
                                         invoice_col="document_no", norm_col="_inv_norm",
                                         allow_suffix_match=True)
    cand = cand[cand["recipient_gstin"].astype(str).str.upper() == g1_gstin]
    idx, step = _try_match(cand, "4_suffix_inv")
    if idx is not None:
        if consume:
            unmatched_ewb.discard(idx)
        return idx, step

    # ── Step 5: Fuzzy (last resort — same date + exact amounts, fuzzy on key) ──
    cand = filter_candidates_by_date(work, g1_date, date_col="document_date",
                                      tolerance_days=date_tolerance_days)
    if not cand.empty:
        # Exact amounts required for fuzzy step (same as gstr2bpurchasereco)
        cand = cand[cand.apply(_amounts_ok, axis=1)]

    if not cand.empty:
        g1_key = build_fuzzy_key(
            g1_row,
            gstin_col="recipient_gstin",
            inv_norm_col="_inv_norm",
            date_col="document_date",
            taxable_col="taxable_value",
            igst_col="igst", cgst_col="cgst", sgst_col="sgst", cess_col="cess",
        )
        best_score = -1.0
        best_idx: Optional[int] = None
        for idx_c, ewb_c in cand.iterrows():
            ewb_key = build_fuzzy_key(
                dict(ewb_c),
                gstin_col="recipient_gstin",
                inv_norm_col="_inv_norm",
                date_col="document_date",
                taxable_col="taxable_value",
                igst_col="igst", cgst_col="cgst", sgst_col="sgst", cess_col="cess",
            )
            score = fuzzy_ratio(g1_key, ewb_key)
            if score > best_score:
                best_score = score
                try:
                    best_idx = int(idx_c)
                except Exception:
                    best_idx = int(str(idx_c))

        if best_idx is not None and best_score >= fuzzy_threshold:
            if consume:
                unmatched_ewb.discard(best_idx)
            return best_idx, f"5_fuzzy({best_score:.2f})"

    return None, ""


# ===========================================================================
# SECTION 4: E-Invoice matching (single-step exact, then norm)
# ===========================================================================

def _find_einv_for_g1_row(
    g1_row: dict,
    einv_df: pd.DataFrame,
    *,
    unmatched_einv: Set[int],
    consume: bool = True,
) -> Optional[int]:
    """Find matching E-Invoice row for a G1 row (exact → normalised).

    Match key: inv_no + recipient_gstin.
    No date tolerance — IRN date should equal invoice date.
    E-Invoice amounts may include IGST/CGST/SGST; compare taxable_value.

    Returns einv index or None.
    """
    if einv_df.empty or not unmatched_einv:
        return None

    work = einv_df.loc[list(unmatched_einv)]
    g1_inv_basic = to_text(g1_row.get("document_no", "")).strip()
    g1_inv_norm  = to_text(g1_row.get("_inv_norm", "")).strip().upper()
    g1_gstin     = normalize_gstin(g1_row.get("recipient_gstin", ""))
    g1_date      = g1_row.get("document_date")

    # GSTIN filter first (narrows candidates fast)
    cand = work[work["recipient_gstin"].astype(str).str.upper() == g1_gstin]

    # Step 1: exact invoice number
    c1 = filter_candidates_by_invoice(cand, g1_inv_basic, normalize_inv=False,
                                       invoice_col="document_no", norm_col="_inv_norm")
    if not c1.empty:
        # Prefer same date
        c1_dt = filter_candidates_by_date(c1, g1_date, date_col="document_date", tolerance_days=0)
        pool = c1_dt if not c1_dt.empty else c1
        idx = best_candidate_index(
            g1_row, pool,
            prefer_gstin=True, gstin_col="recipient_gstin",
            date_col="document_date", taxable_col="taxable_value", row_id_col="_row_id",
        )
        if idx is not None:
            if consume:
                unmatched_einv.discard(idx)
            return idx

    # Step 2: normalised invoice number
    c2 = filter_candidates_by_invoice(cand, g1_inv_norm, normalize_inv=True,
                                       invoice_col="document_no", norm_col="_inv_norm")
    if not c2.empty:
        c2_dt = filter_candidates_by_date(c2, g1_date, date_col="document_date", tolerance_days=0)
        pool = c2_dt if not c2_dt.empty else c2
        idx = best_candidate_index(
            g1_row, pool,
            prefer_gstin=True, gstin_col="recipient_gstin",
            date_col="document_date", taxable_col="taxable_value", row_id_col="_row_id",
        )
        if idx is not None:
            if consume:
                unmatched_einv.discard(idx)
            return idx

    return None

