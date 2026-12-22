"""Stage-based matching flow for one anchor-to-satellite reconciliation pass."""

from __future__ import annotations

from collections import defaultdict
from typing import Dict, List

from . import cascade_shared
from .candidate_safety import CANDIDATE_CHECK_INTERVAL, CandidateBudget
from .cascade_pass_one import run_pass_one_stages
from .cascade_shared import (
    PairwiseMatch,
    apply_later_pass_threshold,
    competition_sort_key,
    consume,
    has_positive_invoice_support,
    override_score,
    pair_sort_key,
    provisional_match_counts,
    score_candidate,
)
from .compact_candidates import classify_later_pass, classify_probable, resolve_candidate_lists as resolve_compact_candidate_lists
from .defaults import STEP_PASS3_RERANKED, STEP_PROBABLE, TIER_PROBABLE
from .defaults import TIER_MISMATCH
from .records import RecoConfig, RecoRow
from .progress import RecoProgressReporter


def run_cascade(
    anchor_dataset_id: str,
    anchor_rows: Dict[str, RecoRow],
    satellite_dataset_id: str,
    satellite_rows: Dict[str, RecoRow],
    config: RecoConfig,
    pre_consumed_anchor: set[str] | None = None,
    pre_consumed_satellite: set[str] | None = None,
    progress_callback=None,
    progress: RecoProgressReporter | None = None,
) -> dict[str, object]:
    reporter = progress or (RecoProgressReporter(progress_callback) if progress_callback else None)
    unmatched_anchor = set(anchor_rows) - set(pre_consumed_anchor or set())
    unmatched_satellite = set(satellite_rows) - set(pre_consumed_satellite or set())
    matches: List[PairwiseMatch] = []
    second_pass_matches: List[PairwiseMatch] = []
    step_counts: Dict[str, int] = {}
    anchor_best: Dict[str, tuple[float, str]] = {}
    satellite_best: Dict[str, tuple[float, str]] = {}
    candidate_lists, residual_bands = run_pass_one_stages(
        anchor_rows=anchor_rows,
        satellite_rows=satellite_rows,
        config=config,
        unmatched_anchor=unmatched_anchor,
        unmatched_satellite=unmatched_satellite,
        matches=matches,
        step_counts=step_counts,
        satellite_dataset_id=satellite_dataset_id,
        anchor_best=anchor_best,
        satellite_best=satellite_best,
        progress=reporter,
    )

    if reporter:
        reporter.begin_phase("Pass 1 · Conflict resolution", "pass1_conflict_resolution")
    if not config.second_pass_use_probable:
        probable_anchor_ids = {anchor_id for anchor_id, band in residual_bands.items() if band == "probable"}
        if cascade_shared.USE_COMPACT_STAGE_B_CANDIDATES:
            resolve_compact_candidate_lists(
                anchor_ids=probable_anchor_ids, candidate_lists=candidate_lists,
                anchor_rows=anchor_rows, satellite_rows=satellite_rows,
                satellite_dataset_id=satellite_dataset_id, config=config,
                unmatched_anchor=unmatched_anchor, unmatched_satellite=unmatched_satellite,
                matches=matches, step_counts=step_counts, classify=classify_probable,
            )
        else:
            _consume_probable_pass_one(
                probable_anchor_ids=probable_anchor_ids,
                candidate_lists=candidate_lists,
                unmatched_anchor=unmatched_anchor,
                unmatched_satellite=unmatched_satellite,
                matches=matches,
                step_counts=step_counts,
            )
    if reporter and reporter.enabled:
        reporter.finish_phase(extra=provisional_match_counts(matches, unmatched_anchor, unmatched_satellite, reporter.match_count_baseline))

    pass2_anchor_ids: set[str] = set()
    if config.second_pass_use_probable:
        pass2_anchor_ids.update(anchor_id for anchor_id, band in residual_bands.items() if band == "probable")
    if config.second_pass_use_mismatch:
        pass2_anchor_ids.update(anchor_id for anchor_id, band in residual_bands.items() if band == "mismatch")
    if reporter:
        reporter.begin_phase("Pass 2", "pass2")
    if cascade_shared.USE_COMPACT_STAGE_B_CANDIDATES:
        resolve_compact_candidate_lists(
            anchor_ids=pass2_anchor_ids, candidate_lists=candidate_lists,
            anchor_rows=anchor_rows, satellite_rows=satellite_rows,
            satellite_dataset_id=satellite_dataset_id, config=config,
            unmatched_anchor=unmatched_anchor, unmatched_satellite=unmatched_satellite,
            matches=matches, step_counts=step_counts,
            classify=lambda candidate: classify_later_pass(candidate, config),
            second_pass_matches=second_pass_matches,
        )
        candidate_lists.clear()
    else:
        _consume_second_pass(
            anchor_ids=pass2_anchor_ids,
            candidate_lists=candidate_lists,
            unmatched_anchor=unmatched_anchor,
            unmatched_satellite=unmatched_satellite,
            matches=matches,
            step_counts=step_counts,
            config=config,
            second_pass_matches=second_pass_matches,
        )
    if reporter and reporter.enabled:
        reporter.finish_phase(extra=provisional_match_counts(matches, unmatched_anchor, unmatched_satellite, reporter.match_count_baseline))

    if reporter:
        reporter.begin_phase("Pass 3", "pass3")
    reranked = _rerank_second_pass_matches(
        second_pass_matches=second_pass_matches,
        anchor_rows=anchor_rows,
        satellite_rows=satellite_rows,
        config=config,
        unmatched_satellite=unmatched_satellite,
        anchor_best=anchor_best,
        satellite_best=satellite_best,
        satellite_dataset_id=satellite_dataset_id,
        progress=reporter,
    )
    if reporter and reporter.enabled:
        counts = provisional_match_counts(matches, unmatched_anchor, unmatched_satellite, reporter.match_count_baseline)
        reporter.finish_phase(extra=f"Reranked: {reranked}\n{counts}")
    return {
        "anchor_dataset_id": anchor_dataset_id,
        "satellite_dataset_id": satellite_dataset_id,
        "matches": matches,
        "unmatched_anchor": unmatched_anchor,
        "unmatched_satellite": unmatched_satellite,
        "best_anchor": anchor_best,
        "best_satellite": satellite_best,
        "step_counts": step_counts,
        "two_pass_reranked": reranked,
    }


def _consume_probable_pass_one(
    *,
    probable_anchor_ids: set[str],
    candidate_lists: dict[str, list[PairwiseMatch]],
    unmatched_anchor: set[str],
    unmatched_satellite: set[str],
    matches: List[PairwiseMatch],
    step_counts: Dict[str, int],
) -> None:
    def _classifier(match: PairwiseMatch):
        score = match["score"]
        if not has_positive_invoice_support(score) or score.tier == TIER_MISMATCH:
            return None
        return override_score(score, tier=TIER_PROBABLE)

    _resolve_candidate_lists(
        anchor_ids=probable_anchor_ids,
        candidate_lists=candidate_lists,
        unmatched_anchor=unmatched_anchor,
        unmatched_satellite=unmatched_satellite,
        matches=matches,
        step_counts=step_counts,
        classify=_classifier,
        fixed_step=STEP_PROBABLE,
    )


def _consume_second_pass(
    *,
    anchor_ids: set[str],
    candidate_lists: dict[str, list[PairwiseMatch]],
    unmatched_anchor: set[str],
    unmatched_satellite: set[str],
    matches: List[PairwiseMatch],
    step_counts: Dict[str, int],
    config: RecoConfig,
    second_pass_matches: List[PairwiseMatch],
) -> None:
    def _classifier(match: PairwiseMatch):
        return apply_later_pass_threshold(match, config)

    _resolve_candidate_lists(
        anchor_ids=anchor_ids,
        candidate_lists=candidate_lists,
        unmatched_anchor=unmatched_anchor,
        unmatched_satellite=unmatched_satellite,
        matches=matches,
        step_counts=step_counts,
        classify=_classifier,
        second_pass_matches=second_pass_matches,
    )


def _resolve_candidate_lists(
    *,
    anchor_ids: set[str],
    candidate_lists: dict[str, list[PairwiseMatch]],
    unmatched_anchor: set[str],
    unmatched_satellite: set[str],
    matches: List[PairwiseMatch],
    step_counts: Dict[str, int],
    classify,
    fixed_step: str | None = None,
    second_pass_matches: List[PairwiseMatch] | None = None,
) -> None:
    indexes = {anchor_id: 0 for anchor_id in anchor_ids if anchor_id in candidate_lists}
    pending = {anchor_id for anchor_id in indexes if anchor_id in unmatched_anchor}
    while pending:
        choices: dict[str, PairwiseMatch] = {}
        advanced = False
        for anchor_id in list(pending):
            candidate = _next_available_candidate(anchor_id, indexes, candidate_lists, unmatched_satellite)
            if candidate is None:
                pending.discard(anchor_id)
                continue
            choices[anchor_id] = candidate
        if not choices:
            break
        by_satellite: dict[str, list[PairwiseMatch]] = defaultdict(list)
        for match in choices.values():
            by_satellite[str(match["satellite_row_id"])].append(match)
        winners: list[PairwiseMatch] = []
        for group in by_satellite.values():
            group.sort(key=competition_sort_key)
            winners.append(group[0])
            for loser in group[1:]:
                indexes[str(loser["anchor_row_id"])] += 1
                advanced = True
        winners.sort(key=competition_sort_key)
        accepted_any = False
        for winner in winners:
            anchor_id = str(winner["anchor_row_id"])
            if anchor_id not in pending or winner["satellite_row_id"] not in unmatched_satellite:
                continue
            upgraded = classify(winner)
            if upgraded is None:
                indexes[anchor_id] += 1
                advanced = True
                continue
            winner["score"] = upgraded
            step = fixed_step or str(winner.get("second_pass_step") or "")
            consume(winner, matches, unmatched_anchor, unmatched_satellite, step_counts, step)
            if second_pass_matches is not None:
                second_pass_matches.append(winner)
            pending.discard(anchor_id)
            accepted_any = True
        if not accepted_any and not advanced:
            break


def _next_available_candidate(
    anchor_id: str,
    indexes: dict[str, int],
    candidate_lists: dict[str, list[PairwiseMatch]],
    unmatched_satellite: set[str],
) -> PairwiseMatch | None:
    candidates = candidate_lists.get(anchor_id, [])
    while indexes[anchor_id] < len(candidates):
        candidate = candidates[indexes[anchor_id]]
        if candidate["satellite_row_id"] in unmatched_satellite:
            return candidate
        indexes[anchor_id] += 1
    return None


def _rerank_second_pass_matches(
    *,
    second_pass_matches: List[PairwiseMatch],
    anchor_rows: Dict[str, RecoRow],
    satellite_rows: Dict[str, RecoRow],
    config: RecoConfig,
    unmatched_satellite: set[str],
    anchor_best: Dict[str, tuple[float, str]],
    satellite_best: Dict[str, tuple[float, str]],
    satellite_dataset_id: str,
    progress: RecoProgressReporter | None = None,
) -> int:
    if not config.enable_two_pass:
        return 0
    budget = CandidateBudget("Pass 3 reranking", progress) if satellite_dataset_id == "gstr2b" else None
    if budget and second_pass_matches and unmatched_satellite:
        budget.checkpoint()
    reranked = 0
    checked = 0
    for match in second_pass_matches:
        anchor_row = anchor_rows[str(match["anchor_row_id"])]
        best_replacement: PairwiseMatch | None = None
        for satellite_id in unmatched_satellite:
            checked += 1
            if budget and checked % CANDIDATE_CHECK_INTERVAL == 0:
                budget.checkpoint()
            satellite_row = satellite_rows[satellite_id]
            if anchor_row.gstin.strip() and satellite_row.gstin.strip() and anchor_row.gstin.strip().upper() != satellite_row.gstin.strip().upper():
                continue
            if budget:
                budget.reserve(1)
            candidate = score_candidate(
                anchor_row=anchor_row,
                satellite_row=satellite_row,
                config=config,
                satellite_dataset_id=satellite_dataset_id,
                anchor_best=anchor_best,
                satellite_best=satellite_best,
            )
            if anchor_row.gstin.strip() == "" and satellite_row.gstin.strip():
                candidate["max_tier"] = TIER_PROBABLE
            upgraded = apply_later_pass_threshold(candidate, config)
            if upgraded is None:
                continue
            candidate["score"] = upgraded
            if pair_sort_key(candidate) >= pair_sort_key(match):
                continue
            if best_replacement is None or pair_sort_key(candidate) < pair_sort_key(best_replacement):
                best_replacement = candidate
        if best_replacement is None:
            continue
        unmatched_satellite.add(str(match["satellite_row_id"]))
        unmatched_satellite.discard(str(best_replacement["satellite_row_id"]))
        match["satellite_row_id"] = best_replacement["satellite_row_id"]
        match["satellite_row"] = best_replacement["satellite_row"]
        match["score"] = best_replacement["score"]
        match["match_step"] = STEP_PASS3_RERANKED
        reranked += 1
    return reranked
