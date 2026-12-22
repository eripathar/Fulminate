"""Deterministic display-tier caps derived from structured trace buckets."""

from __future__ import annotations

from .defaults import (
    SIG_DATE_ABSENT,
    SIG_DATE_MISMATCH,
    SIG_DATE_PROBABLE,
    SIG_DATE_STRONG,
    SIG_DATE_SOFT_MISMATCH,
    SIG_DATE_WITHIN_TOL,
    SIG_GSTIN_ABSENT,
    SIG_GSTIN_MISMATCH,
    SIG_INV_FUZZY,
    SIG_INV_FUZZY_BELOW,
    SIG_INV_NO_MATCH,
    SIG_INV_VALUE_MISMATCH,
    SIG_INV_VALUE_PROBABLE,
    SIG_INV_VALUE_STRONG,
    SIG_INV_SUFFIX,
    SIG_NAME_ABSENT,
    SIG_NAME_LOW_SIM_BELOW,
    SIG_SUPPLY_TYPE_MISMATCH,
    SIG_TAX_EXACT,
    SIG_TAX_MISMATCH,
    SIG_TAX_PROBABLE,
    SIG_TAX_STRONG,
    SIG_TAX_MOSTLY_MATCH,
    SIG_TAX_PARTIAL_MATCH,
    SIG_VAL_PROBABLE,
    SIG_VAL_STRONG,
    SIG_VAL_MISMATCH,
)
from .records import TraceBuckets


def cap_amount_tier(tier: str, *bands: str) -> tuple[str, list[str]]:
    """Limit a decision using already-classified, configured bands."""
    ranks = {"mismatch": 0, "probable": 1, "strong": 2, "exact": 3}
    supplied = [ranks[band.lower()] for band in bands if band.lower() in ranks]
    if not supplied:
        return tier, []
    cap = min(supplied)
    if ranks.get(tier.lower(), 0) <= cap:
        return tier, []
    return ("Mismatch", "Probable", "Strong", "Exact")[cap], [f"amount_band_{('mismatch', 'probable', 'strong', 'exact')[cap]}"]

DISPLAY_TIER_EXACT = "Exact"
DISPLAY_TIER_STRONG = "Strong"
DISPLAY_TIER_PROBABLE = "Probable"
DISPLAY_TIER_MISMATCH = "Mismatch"

_DISPLAY_TIER_RANK = {
    DISPLAY_TIER_MISMATCH: 0,
    DISPLAY_TIER_PROBABLE: 1,
    DISPLAY_TIER_STRONG: 2,
    DISPLAY_TIER_EXACT: 3,
}

_HARD_BEYOND_TOLERANCE_CODES = {
    SIG_GSTIN_ABSENT,
    SIG_GSTIN_MISMATCH,
    SIG_INV_NO_MATCH,
    SIG_INV_VALUE_MISMATCH,
    SIG_VAL_MISMATCH,
    SIG_SUPPLY_TYPE_MISMATCH,
    SIG_TAX_MISMATCH,
    SIG_DATE_MISMATCH,
    SIG_NAME_LOW_SIM_BELOW,
}

_NON_BLOCKING_BEYOND_TOLERANCE_CODES = {
    SIG_DATE_ABSENT,
    SIG_INV_FUZZY_BELOW,
    SIG_NAME_ABSENT,
}


def derive_display_tier(tier: str, trace_buckets: TraceBuckets) -> tuple[str, list[str]]:
    display_tier = str(tier or "").strip() or DISPLAY_TIER_MISMATCH
    reasons: list[str] = []

    beyond_codes = {token.code for token in trace_buckets.beyond_tolerance}
    hard_beyond_codes = {
        code for code in beyond_codes
        if code in _HARD_BEYOND_TOLERANCE_CODES or code not in _NON_BLOCKING_BEYOND_TOLERANCE_CODES
    }

    if hard_beyond_codes:
        display_tier = _cap_display_tier(display_tier, DISPLAY_TIER_MISMATCH)
        reasons.append("beyond_tolerance")
        if SIG_DATE_MISMATCH in hard_beyond_codes:
            reasons.append("date_beyond_tolerance")

    for token in trace_buckets.within_tolerance:
        if token.code == SIG_TAX_PARTIAL_MATCH:
            display_tier = _cap_display_tier(display_tier, DISPLAY_TIER_PROBABLE)
            reasons.append("tax_2_of_4")
        elif token.code == SIG_TAX_MOSTLY_MATCH:
            display_tier = _cap_display_tier(display_tier, DISPLAY_TIER_STRONG)
            reasons.append("tax_3_of_4")
        elif token.code == SIG_INV_FUZZY:
            display_tier = _cap_display_tier(display_tier, DISPLAY_TIER_PROBABLE)
            reasons.append("invoice_fuzzy")
        elif token.code == SIG_INV_SUFFIX:
            display_tier = _cap_display_tier(display_tier, DISPLAY_TIER_STRONG)
            reasons.append("invoice_suffix")
        elif token.code in {SIG_INV_VALUE_STRONG, SIG_VAL_STRONG, SIG_TAX_STRONG, SIG_DATE_STRONG, SIG_TAX_MOSTLY_MATCH}:
            display_tier = _cap_display_tier(display_tier, DISPLAY_TIER_STRONG)
            reasons.append("amount_within_strong_tolerance")
        elif token.code in {SIG_INV_VALUE_PROBABLE, SIG_VAL_PROBABLE, SIG_TAX_PROBABLE, SIG_DATE_PROBABLE, SIG_TAX_PARTIAL_MATCH}:
            display_tier = _cap_display_tier(display_tier, DISPLAY_TIER_PROBABLE)
            reasons.append("amount_within_probable_tolerance")
        elif token.code in {SIG_DATE_WITHIN_TOL, SIG_DATE_SOFT_MISMATCH}:
            display_tier = _cap_display_tier(display_tier, DISPLAY_TIER_PROBABLE)
            reasons.append("date_within_tolerance")

    for token in trace_buckets.beyond_tolerance:
        if token.code == SIG_INV_FUZZY_BELOW:
            display_tier = _cap_display_tier(display_tier, DISPLAY_TIER_PROBABLE)
            reasons.append("no_invoice_support")

    return display_tier, _unique_ordered(reasons)


def _cap_display_tier(current: str, cap: str) -> str:
    if _DISPLAY_TIER_RANK[current] <= _DISPLAY_TIER_RANK[cap]:
        return current
    return cap


def _unique_ordered(values: list[str]) -> list[str]:
    seen: set[str] = set()
    result: list[str] = []
    for value in values:
        if value in seen:
            continue
        seen.add(value)
        result.append(value)
    return result
