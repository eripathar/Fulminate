"""Compact unresolved-candidate storage for the v2 cascade experiment."""

from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass, replace
from typing import Callable, Dict, List

from .cascade_shared import PairwiseMatch, consume, display_rank, make_match, override_score, record_best, row_source_order
from .defaults import STEP_PASS2_EXACT, STEP_PASS2_PROBABLE, STEP_PASS2_STRONG, TIER_EXACT, TIER_MISMATCH, TIER_PROBABLE, TIER_STRONG
from .matching_cache import feature_for, stated_value_gap
from .records import RecoConfig, RecoRow
from .scorer import build_pair_decision, score_pair


@dataclass(frozen=True, slots=True)
class CompactCandidate:
    """Resolution-only state for one unresolved anchor-to-satellite pair."""

    satellite_row_id: str
    total: float
    tier: str
    tier_cap_reasons: tuple[str, ...]
    first_pass_band: str
    invoice_marker_band: str
    max_tier: str
    date_gap: int
    taxable_gap: float
    value_gap: float
    satellite_source_order: int


@dataclass(frozen=True, slots=True)
class CompactResolution:
    tier: str
    tier_cap_reasons: tuple[str, ...]
    step: str


def build_compact_candidate(
    *,
    anchor_row: RecoRow,
    satellite_row: RecoRow,
    config: RecoConfig,
    satellite_dataset_id: str,
    anchor_best: Dict[str, tuple[float, str]],
    satellite_best: Dict[str, tuple[float, str]],
) -> CompactCandidate:
    """Score one pair without retaining its temporary decision payload."""
    decision = build_pair_decision(anchor_row, satellite_row, config)
    candidate_id = f"{satellite_dataset_id}:{satellite_row.row_id}"
    record_best(anchor_best, anchor_row.row_id, candidate_id, decision.total)
    record_best(satellite_best, satellite_row.row_id, anchor_row.row_id, decision.total)
    return CompactCandidate(
        satellite_row_id=satellite_row.row_id,
        total=decision.total,
        tier=decision.tier,
        tier_cap_reasons=tuple(decision.tier_cap_reasons),
        first_pass_band=decision.first_pass_band,
        invoice_marker_band=decision.invoice_marker_band,
        max_tier=TIER_EXACT,
        date_gap=_date_gap(anchor_row, satellite_row),
        taxable_gap=_taxable_gap(anchor_row, satellite_row),
        value_gap=stated_value_gap(anchor_row, satellite_row),
        satellite_source_order=_source_order(satellite_row),
    )


def with_max_tier(candidate: CompactCandidate, max_tier: str) -> CompactCandidate:
    return replace(candidate, max_tier=max_tier)


def has_positive_invoice_support(candidate: CompactCandidate) -> bool:
    return candidate.invoice_marker_band.strip().lower() in {"exact", "strong", "probable"}


def pair_sort_key(candidate: CompactCandidate) -> tuple[int, float, int, float, float, int]:
    return (-display_rank(candidate.tier), -candidate.total, candidate.date_gap, candidate.taxable_gap, candidate.value_gap, candidate.satellite_source_order)


def competition_sort_key(anchor_id: str, candidate: CompactCandidate, anchor_rows: Dict[str, RecoRow]) -> tuple[int, float, int, float, float, int]:
    return (-display_rank(candidate.tier), -candidate.total, candidate.date_gap, candidate.taxable_gap, candidate.value_gap, _source_order(anchor_rows[anchor_id]))


def set_residual_band(anchor_id: str, candidates: list[CompactCandidate], residual_bands: dict[str, str]) -> None:
    first = candidates[0]
    if (
        has_positive_invoice_support(first)
        and first.first_pass_band.lower() == "probable"
        and first.tier != TIER_MISMATCH
        and "short_invoice_support_missing" not in first.tier_cap_reasons
    ):
        residual_bands[anchor_id] = "probable"
    else:
        residual_bands[anchor_id] = "mismatch"


def store_candidate_list(
    anchor_id: str,
    candidates: list[CompactCandidate],
    candidate_lists: dict[str, list[CompactCandidate]],
    residual_bands: dict[str, str],
) -> None:
    if not candidates:
        return
    candidates.sort(key=pair_sort_key)
    candidate_lists[anchor_id] = candidates
    set_residual_band(anchor_id, candidates, residual_bands)


def merge_candidate_list(
    anchor_id: str,
    fallback_candidates: list[CompactCandidate],
    candidate_lists: dict[str, list[CompactCandidate]],
    residual_bands: dict[str, str],
) -> None:
    if not fallback_candidates:
        return
    candidate_lists[anchor_id] = [*candidate_lists.get(anchor_id, []), *fallback_candidates]
    set_residual_band(anchor_id, candidate_lists[anchor_id], residual_bands)


def classify_probable(candidate: CompactCandidate) -> CompactResolution | None:
    if not has_positive_invoice_support(candidate) or candidate.tier == TIER_MISMATCH:
        return None
    return CompactResolution(TIER_PROBABLE, candidate.tier_cap_reasons, "pass1_probable")


def classify_later_pass(candidate: CompactCandidate, config: RecoConfig) -> CompactResolution | None:
    target_tier = TIER_MISMATCH
    target_step = ""
    if candidate.total >= config.exact_score:
        target_tier, target_step = TIER_EXACT, STEP_PASS2_EXACT
    elif candidate.total >= config.strong_score:
        target_tier, target_step = TIER_STRONG, STEP_PASS2_STRONG
    elif candidate.total >= config.probable_score:
        target_tier, target_step = TIER_PROBABLE, STEP_PASS2_PROBABLE
    else:
        return None

    effective_tier = target_tier
    if display_rank(candidate.tier) < display_rank(effective_tier):
        effective_tier = candidate.tier
    if display_rank(candidate.max_tier) < display_rank(effective_tier):
        effective_tier = candidate.max_tier
    if effective_tier == TIER_MISMATCH:
        return None
    if "short_invoice_support_missing" in candidate.tier_cap_reasons and effective_tier != TIER_PROBABLE:
        return None
    return CompactResolution(effective_tier, candidate.tier_cap_reasons, _step_for_tier(effective_tier, target_step))


def resolve_candidate_lists(
    *,
    anchor_ids: set[str],
    candidate_lists: dict[str, list[CompactCandidate]],
    anchor_rows: Dict[str, RecoRow],
    satellite_rows: Dict[str, RecoRow],
    satellite_dataset_id: str,
    config: RecoConfig,
    unmatched_anchor: set[str],
    unmatched_satellite: set[str],
    matches: List[PairwiseMatch],
    step_counts: Dict[str, int],
    classify: Callable[[CompactCandidate], CompactResolution | None],
    second_pass_matches: List[PairwiseMatch] | None = None,
) -> None:
    """Use the legacy proposal, competition, and advancement sequence."""
    indexes = {anchor_id: 0 for anchor_id in anchor_ids if anchor_id in candidate_lists}
    pending = {anchor_id for anchor_id in indexes if anchor_id in unmatched_anchor}
    while pending:
        choices: dict[str, CompactCandidate] = {}
        advanced = False
        for anchor_id in list(pending):
            candidate = _next_available_candidate(anchor_id, indexes, candidate_lists, unmatched_satellite)
            if candidate is None:
                pending.discard(anchor_id)
                candidate_lists.pop(anchor_id, None)
                continue
            choices[anchor_id] = candidate
        if not choices:
            break

        by_satellite: dict[str, list[tuple[str, CompactCandidate]]] = defaultdict(list)
        for anchor_id, candidate in choices.items():
            by_satellite[candidate.satellite_row_id].append((anchor_id, candidate))
        winners: list[tuple[str, CompactCandidate]] = []
        for group in by_satellite.values():
            group.sort(key=lambda item: competition_sort_key(item[0], item[1], anchor_rows))
            winners.append(group[0])
            for loser_anchor_id, _ in group[1:]:
                indexes[loser_anchor_id] += 1
                advanced = True
        winners.sort(key=lambda item: competition_sort_key(item[0], item[1], anchor_rows))

        accepted_any = False
        for anchor_id, winner in winners:
            if anchor_id not in pending or winner.satellite_row_id not in unmatched_satellite:
                continue
            resolution = classify(winner)
            if resolution is None:
                indexes[anchor_id] += 1
                advanced = True
                continue
            match = materialize_match(
                anchor_id=anchor_id,
                candidate=winner,
                resolution=resolution,
                anchor_rows=anchor_rows,
                satellite_rows=satellite_rows,
                satellite_dataset_id=satellite_dataset_id,
                config=config,
            )
            if second_pass_matches is not None:
                match["second_pass_step"] = resolution.step
            consume(match, matches, unmatched_anchor, unmatched_satellite, step_counts, resolution.step)
            if second_pass_matches is not None:
                second_pass_matches.append(match)
            pending.discard(anchor_id)
            candidate_lists.pop(anchor_id, None)
            accepted_any = True
        if not accepted_any and not advanced:
            break


def materialize_match(
    *,
    anchor_id: str,
    candidate: CompactCandidate,
    resolution: CompactResolution,
    anchor_rows: Dict[str, RecoRow],
    satellite_rows: Dict[str, RecoRow],
    satellite_dataset_id: str,
    config: RecoConfig,
) -> PairwiseMatch:
    anchor_row = anchor_rows[anchor_id]
    satellite_row = satellite_rows[candidate.satellite_row_id]
    raw_score = score_pair(anchor_row, satellite_row, config)
    final_score = override_score(raw_score, tier=resolution.tier, reasons=list(resolution.tier_cap_reasons))
    match = make_match(anchor_row, satellite_dataset_id, satellite_row, final_score, "")
    match["max_tier"] = candidate.max_tier
    return match


def _next_available_candidate(
    anchor_id: str,
    indexes: dict[str, int],
    candidate_lists: dict[str, list[CompactCandidate]],
    unmatched_satellite: set[str],
) -> CompactCandidate | None:
    candidates = candidate_lists.get(anchor_id, [])
    while indexes[anchor_id] < len(candidates):
        candidate = candidates[indexes[anchor_id]]
        if candidate.satellite_row_id in unmatched_satellite:
            return candidate
        indexes[anchor_id] += 1
    return None


def _step_for_tier(tier: str, fallback: str) -> str:
    if tier == TIER_EXACT:
        return STEP_PASS2_EXACT
    if tier == TIER_STRONG:
        return STEP_PASS2_STRONG
    if tier == TIER_PROBABLE:
        return STEP_PASS2_PROBABLE
    return fallback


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
    "CompactCandidate",
    "build_compact_candidate",
    "classify_later_pass",
    "classify_probable",
    "has_positive_invoice_support",
    "materialize_match",
    "merge_candidate_list",
    "pair_sort_key",
    "resolve_candidate_lists",
    "store_candidate_list",
    "with_max_tier",
]
