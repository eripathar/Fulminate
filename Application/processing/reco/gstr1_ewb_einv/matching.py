from __future__ import annotations

from typing import Dict, List, Optional, Set, Tuple

import pandas as pd

from Application.processing.reco.shared import STATUS_EWB_MATCH, STATUS_EWB_NA, STATUS_MATCH, round2, to_text

from .finders import _find_ewb_for_g1_row, _find_einv_for_g1_row
from .rules import (
    _EINV_CHECK_SECTIONS,
    _EWB_TAXABLE_TOLERANCE,
    _build_reco_row,
    _ewb_threshold_for_row,
    _map_ewb_status,
    _ewb_value_check,
    _einv_reco_status,
    _overall_status,
    _match_key_hsn,
)

def _match_invoice_section(
    g1_rows_for_section: List[dict],
    ewb_df: pd.DataFrame,
    einv_df: pd.DataFrame,
    *,
    unmatched_ewb: Set[int],
    unmatched_einv: Set[int],
    section_family: str,          # "B2B", "CDN", "EXP"
    date_tolerance_days: int,
    taxable_tolerance: float,
    fuzzy_threshold: float,
) -> List[dict]:
    """Match G1 invoice rows against EWB and EInv for a given section family.

    Processes each G1 row:
      1. Find EWB match (cascade)
      2. Determine EWB status via threshold engine
      3. Find EInv match (for applicable sections)
      4. Determine EInv reco status
      5. Build output row

    Returns list of full_reco output rows.
    """
    out_rows: List[dict] = []

    for g1_row in g1_rows_for_section:
        section = to_text(g1_row.get("section", "")).upper()

        # ── EWB match ────────────────────────────────────────────────────────
        ewb_idx, ewb_match_step = _find_ewb_for_g1_row(
            g1_row, ewb_df,
            unmatched_ewb=unmatched_ewb,
            date_tolerance_days=date_tolerance_days,
            taxable_tolerance=taxable_tolerance,
            fuzzy_threshold=fuzzy_threshold,
        )
        ewb_row = dict(ewb_df.loc[ewb_idx]) if ewb_idx is not None else None

        # ── EWB threshold decision ────────────────────────────────────────────
        ewb_found = ewb_row is not None
        ewb_status_raw, threshold_label, threshold_value = _ewb_threshold_for_row(
            g1_row, ewb_found=ewb_found
        )
        ewb_status = _map_ewb_status(ewb_status_raw)

        # If EWB found, override status with value comparison
        if ewb_found and ewb_status == STATUS_EWB_MATCH:
            ewb_status = _ewb_value_check(g1_row, ewb_row)

        # ── EInv match (only for applicable sections) ─────────────────────────
        einv_idx: Optional[int] = None
        einv_row: Optional[dict] = None
        einv_status_reco = ""
        einv_notes = ""

        if section in _EINV_CHECK_SECTIONS and not einv_df.empty:
            einv_idx = _find_einv_for_g1_row(
                g1_row, einv_df,
                unmatched_einv=unmatched_einv,
            )
            if einv_idx is not None:
                einv_row = dict(einv_df.loc[einv_idx])
                einv_status_reco, einv_notes = _einv_reco_status(g1_row, einv_row)
            else:
                einv_status_reco = "einv_not_found"
                einv_notes = ""
        elif section not in _EINV_CHECK_SECTIONS:
            einv_status_reco = "einv_na"

        # ── Overall status ────────────────────────────────────────────────────
        overall = _overall_status(ewb_status, einv_status_reco, section)

        # ── Notes assembly ────────────────────────────────────────────────────
        notes_parts: List[str] = []
        if ewb_match_step and "fuzzy" in ewb_match_step:
            notes_parts.append(f"EWB: fuzzy matched ({ewb_match_step})")
        if ewb_match_step in ("3_date_tol",):
            notes_parts.append("EWB: date within tolerance")
        if ewb_match_step in ("4_suffix_inv",):
            notes_parts.append("EWB: inv no matched by suffix")
        if einv_notes:
            notes_parts.append(f"EInv: {einv_notes}")
        notes = "; ".join(notes_parts)

        out_rows.append(_build_reco_row(
            g1=g1_row,
            ewb=ewb_row,
            einv=einv_row,
            ewb_status=ewb_status,
            einv_status_reco=einv_status_reco,
            overall_status=overall,
            match_step=ewb_match_step,
            ewb_threshold_label=threshold_label,
            ewb_threshold_value=threshold_value,
            notes=notes,
        ))

    return out_rows


def _match_hsn_section(
    g1_hsn_rows: List[dict],
    ewb_hsn_rows: List[dict],
    einv_hsn_rows: List[dict],
) -> List[dict]:
    """Match HSN aggregate rows across G1, EWB, EInv by (hsn_code, rate).

    HSN is aggregate — no invoice-level matching. All three sources
    have HSN summaries; compare taxable_value totals per HSN+Rate bucket.
    """
    out_rows: List[dict] = []

    # Build lookup dicts: (hsn_code, rate) → row
    def _build_hsn_map(rows: List[dict]) -> Dict[Tuple[str, str], dict]:
        m: Dict[Tuple[str, str], dict] = {}
        for r in rows:
            key = _match_key_hsn(r)
            if key in m:
                # Aggregate duplicate HSN+Rate combos (sum amounts)
                existing = m[key]
                for col in ("taxable_value", "igst", "cgst", "sgst", "cess", "quantity"):
                    existing[col] = round2(existing.get(col, 0) + r.get(col, 0))
            else:
                m[key] = dict(r)
        return m

    g1_map   = _build_hsn_map(g1_hsn_rows)
    ewb_map  = _build_hsn_map(ewb_hsn_rows)
    einv_map = _build_hsn_map(einv_hsn_rows)

    all_keys = set(g1_map) | set(ewb_map) | set(einv_map)

    for key in sorted(all_keys):
        hsn_code, rate_str = key
        g1_h   = g1_map.get(key)
        ewb_h  = ewb_map.get(key)
        einv_h = einv_map.get(key)

        g1_taxable   = round2(g1_h.get("taxable_value", 0))   if g1_h   else None
        ewb_taxable  = round2(ewb_h.get("taxable_value", 0))  if ewb_h  else None
        einv_taxable = round2(einv_h.get("taxable_value", 0)) if einv_h else None

        # Difference G1 − EWB (taxable)
        diff_g1_ewb  = round2(g1_taxable - ewb_taxable) if g1_taxable is not None and ewb_taxable is not None else None
        diff_g1_einv = round2(g1_taxable - einv_taxable) if g1_taxable is not None and einv_taxable is not None else None

        # Status: match if within tolerance, mismatch otherwise
        def _hsn_status(a: Optional[float], b: Optional[float]) -> str:
            if a is None or b is None:
                return "one_side_only"
            if abs(a - b) <= _EWB_TAXABLE_TOLERANCE:
                return "match"
            return "mismatch"

        out_rows.append({
            "HSN Code":         hsn_code,
            "Rate":             rate_str,
            "G1 Taxable":       g1_taxable,
            "G1 IGST":          round2(g1_h.get("igst", 0))   if g1_h   else None,
            "G1 CGST":          round2(g1_h.get("cgst", 0))   if g1_h   else None,
            "G1 SGST":          round2(g1_h.get("sgst", 0))   if g1_h   else None,
            "G1 Cess":          round2(g1_h.get("cess", 0))   if g1_h   else None,
            "EWB Taxable":      ewb_taxable,
            "EWB IGST":         round2(ewb_h.get("igst", 0))  if ewb_h  else None,
            "EWB CGST":         round2(ewb_h.get("cgst", 0))  if ewb_h  else None,
            "EWB SGST":         round2(ewb_h.get("sgst", 0))  if ewb_h  else None,
            "EWB Cess":         round2(ewb_h.get("cess", 0))  if ewb_h  else None,
            "EInv Taxable":     einv_taxable,
            "EInv IGST":        round2(einv_h.get("igst", 0)) if einv_h else None,
            "EInv CGST":        round2(einv_h.get("cgst", 0)) if einv_h else None,
            "EInv SGST":        round2(einv_h.get("sgst", 0)) if einv_h else None,
            "EInv Cess":        round2(einv_h.get("cess", 0)) if einv_h else None,
            "Diff G1-EWB":      diff_g1_ewb,
            "Diff G1-EInv":     diff_g1_einv,
            "G1 vs EWB Status": _hsn_status(g1_taxable, ewb_taxable),
            "G1 vs EInv Status":_hsn_status(g1_taxable, einv_taxable),
        })

    return out_rows

