"""Shared helpers for cascade matching steps."""

from __future__ import annotations

import re
from typing import Dict, List

from .defaults import (
    STEP_PASS2_EXACT,
    STEP_PASS2_PROBABLE,
    STEP_PASS2_STRONG,
    TIER_EXACT,
    TIER_MISMATCH,
    TIER_PROBABLE,
    TIER_STRONG,
)
from .records import MatchScore, RecoConfig, RecoRow
from .scorer import INVALID_SUPPLIER_GSTIN_CAP, PairDecision, build_pair_decision, decision_with_resolution_state, materialize_pair_decision, score_pair
from .matching_cache import feature_for, stated_value_gap

PairwiseMatch = Dict[str, object]

# Compact retention is the production default. Keep the switch for parity tests.
USE_COMPACT_STAGE_B_CANDIDATES = True

_DISPLAY_RANK = {"Mismatch": 0, "Probable": 1, "Strong": 2, "Exact": 3}
_ROW_ID_DIGITS_RE = re.compile(r"(\d+)$")


def provisional_match_counts(matches, unmatched_anchor, unmatched_satellite, baseline: tuple[int, int, int]) -> str:
    prior_matches, outside_anchor, outside_comparison = baseline
    return (f"Provisional accepted pairings: {prior_matches + len(matches):,}\n"
            f"Remaining anchor rows: {outside_anchor + len(unmatched_anchor):,}\n"
            f"Remaining comparison rows: {outside_comparison + len(unmatched_satellite):,}")


def record_best(best: Dict[str, tuple[float, str]], row_id: str, candidate_id: str, score: float) -> None:
    current = best.get(row_id)
    if current is None or score > current[0]:
        best[row_id] = (score, candidate_id)


def make_match(anchor_row: RecoRow, satellite_dataset_id: str, satellite_row: RecoRow, score: MatchScore, step: str) -> PairwiseMatch:
    return {
        "anchor_row_id": anchor_row.row_id,
        "anchor_row": anchor_row,
        "satellite_dataset_id": satellite_dataset_id,
        "satellite_row_id": satellite_row.row_id,
        "satellite_row": satellite_row,
        "score": score,
        "match_step": step,
        "max_tier": TIER_EXACT,
    }


def score_candidate(
    *,
    anchor_row: RecoRow,
    satellite_row: RecoRow,
    config: RecoConfig,
    satellite_dataset_id: str,
    anchor_best: Dict[str, tuple[float, str]],
    satellite_best: Dict[str, tuple[float, str]],
    compact: bool = False,
) -> PairwiseMatch:
    score = build_pair_decision(anchor_row, satellite_row, config) if compact else score_pair(anchor_row, satellite_row, config)
    candidate_id = f"{satellite_dataset_id}:{satellite_row.row_id}"
    record_best(anchor_best, anchor_row.row_id, candidate_id, score.total)
    record_best(satellite_best, satellite_row.row_id, anchor_row.row_id, score.total)
    return make_match(anchor_row, satellite_dataset_id, satellite_row, score, "")


def consume(
    match: PairwiseMatch,
    matches: List[PairwiseMatch],
    unmatched_anchor: set[str],
    unmatched_satellite: set[str],
    step_counts: Dict[str, int],
    step: str,
) -> None:
    score = match["score"]
    if isinstance(score, PairDecision):
        match["score"] = materialize_pair_decision(score, match["anchor_row"], match["satellite_row"])
    match["match_step"] = step
    matches.append(match)
    unmatched_anchor.discard(str(match["anchor_row_id"]))
    unmatched_satellite.discard(str(match["satellite_row_id"]))
    step_counts[step] = step_counts.get(step, 0) + 1


def override_score(
    score: MatchScore | PairDecision,
    *,
    tier: str,
    reasons: list[str] | None = None,
) -> MatchScore | PairDecision:
    unique_reasons = list(dict.fromkeys([*list(score.tier_cap_reasons), *(reasons or [])]))
    if isinstance(score, PairDecision):
        return decision_with_resolution_state(score, tier=tier, reasons=unique_reasons)
    if "tax_diff_beyond_cutoff" in unique_reasons:
        tier = TIER_MISMATCH
    if INVALID_SUPPLIER_GSTIN_CAP in unique_reasons and tier in {TIER_EXACT, TIER_STRONG}:
        tier = TIER_PROBABLE
    return score.model_copy(
        update={
            "tier": tier,
            "tier_cap_reasons": unique_reasons,
        }
    )


def has_positive_invoice_support(score: MatchScore | PairDecision) -> bool:
    return str(score.invoice_marker_band or "").strip().lower() in {"exact", "strong", "probable"}


def short_invoice_support_missing(score: MatchScore | PairDecision) -> bool:
    return "short_invoice_support_missing" in list(score.tier_cap_reasons or [])


def apply_later_pass_threshold(match: PairwiseMatch, config: RecoConfig) -> MatchScore | None:
    score = match["score"]
    target_tier = TIER_MISMATCH
    target_step = ""
    if score.total >= config.exact_score:
        target_tier = TIER_EXACT
        target_step = STEP_PASS2_EXACT
    elif score.total >= config.strong_score:
        target_tier = TIER_STRONG
        target_step = STEP_PASS2_STRONG
    elif score.total >= config.probable_score:
        target_tier = TIER_PROBABLE
        target_step = STEP_PASS2_PROBABLE
    else:
        return None

    capped_tier = target_tier
    score_tier = str(score.tier or target_tier).strip() or target_tier
    if display_rank(score_tier) < display_rank(capped_tier):
        capped_tier = score_tier
    match_cap = str(match.get("max_tier") or TIER_EXACT).strip() or TIER_EXACT
    if display_rank(match_cap) < display_rank(capped_tier):
        capped_tier = match_cap
    if capped_tier == TIER_MISMATCH:
        return None
    if short_invoice_support_missing(score) and capped_tier != TIER_PROBABLE:
        return None
    match["second_pass_step"] = _step_for_tier(capped_tier, fallback=target_step)
    return override_score(score, tier=capped_tier)


def display_rank(display_tier: str) -> int:
    return _DISPLAY_RANK.get(str(display_tier or "").strip(), 0)


def _step_for_tier(tier: str, *, fallback: str = "") -> str:
    normalized = str(tier or "").strip()
    if normalized == TIER_EXACT:
        return STEP_PASS2_EXACT
    if normalized == TIER_STRONG:
        return STEP_PASS2_STRONG
    if normalized == TIER_PROBABLE:
        return STEP_PASS2_PROBABLE
    return fallback


def pair_sort_key(match: PairwiseMatch) -> tuple[int, float, int, float, float, int]:
    anchor_row = match["anchor_row"]
    satellite_row = match["satellite_row"]
    return (
        -display_rank(match["score"].tier),
        -float(match["score"].total),
        _date_gap(anchor_row, satellite_row),
        _taxable_gap(anchor_row, satellite_row),
        stated_value_gap(anchor_row, satellite_row),
        _source_order(satellite_row),
    )


def competition_sort_key(match: PairwiseMatch) -> tuple[int, float, int, float, float, int]:
    anchor_row = match["anchor_row"]
    satellite_row = match["satellite_row"]
    return (
        -display_rank(match["score"].tier),
        -float(match["score"].total),
        _date_gap(anchor_row, satellite_row),
        _taxable_gap(anchor_row, satellite_row),
        stated_value_gap(anchor_row, satellite_row),
        _source_order(anchor_row),
    )


def lane_sort_key(match: PairwiseMatch, lane_rank: int) -> tuple[int, float, int, float, float, int, int]:
    anchor_row = match["anchor_row"]
    satellite_row = match["satellite_row"]
    return (
        lane_rank,
        -float(match["score"].total),
        _date_gap(anchor_row, satellite_row),
        _taxable_gap(anchor_row, satellite_row),
        stated_value_gap(anchor_row, satellite_row),
        _source_order(anchor_row),
        _source_order(satellite_row),
    )


def row_source_order(row_id: object) -> int:
    match = _ROW_ID_DIGITS_RE.search(str(row_id or "").strip())
    if not match:
        return 10**9
    try:
        return int(match.group(1))
    except Exception:
        return 10**9


def _source_order(row: RecoRow) -> int:
    feature = feature_for(row)
    return feature.source_order_key if feature else row_source_order(row.row_id)


def _date_gap(anchor_row: RecoRow, satellite_row: RecoRow) -> int:
    if anchor_row.invoice_date is None or satellite_row.invoice_date is None:
        return 10**6
    return abs((anchor_row.invoice_date - satellite_row.invoice_date).days)


def _taxable_gap(anchor_row: RecoRow, satellite_row: RecoRow) -> float:
    return abs(float(anchor_row.taxable_value) - float(satellite_row.taxable_value))


__all__ = [
    "PairwiseMatch",
    "USE_COMPACT_STAGE_B_CANDIDATES",
    "apply_later_pass_threshold",
    "competition_sort_key",
    "consume",
    "display_rank",
    "has_positive_invoice_support",
    "lane_sort_key",
    "make_match",
    "override_score",
    "pair_sort_key",
    "record_best",
    "row_source_order",
    "score_candidate",
]
