"""Pass 1 stages for the purchase-style stage-based cascade."""

from __future__ import annotations

from collections import defaultdict
from typing import Dict, List

from . import cascade_shared
from .candidate_safety import CANDIDATE_CHECK_INTERVAL, CandidateBudget
from .cascade_shared import (
    PairwiseMatch,
    consume,
    has_positive_invoice_support,
    lane_sort_key,
    override_score,
    pair_sort_key,
    provisional_match_counts,
    score_candidate,
)
from .compact_candidates import CompactCandidate, build_compact_candidate, has_positive_invoice_support as compact_has_positive_invoice_support, store_candidate_list as store_compact_candidate_list, with_max_tier
from .defaults import SIG_IRN_EXACT, STEP_EXACT, STEP_STRONG, TIER_EXACT, TIER_PROBABLE, TIER_STRONG
from .records import RecoConfig, RecoRow
from .supplier_fallback import build_missing_gstin_candidate_lists, store_candidate_list
from .progress import MEMORY_STOP_CANDIDATE_PAIR_LIMIT, RecoMemorySafetyError, RecoProgressReporter



def run_pass_one_stages(
    *,
    anchor_rows: Dict[str, RecoRow],
    satellite_rows: Dict[str, RecoRow],
    config: RecoConfig,
    unmatched_anchor: set[str],
    unmatched_satellite: set[str],
    matches: List[PairwiseMatch],
    step_counts: Dict[str, int],
    satellite_dataset_id: str,
    anchor_best: Dict[str, tuple[float, str]],
    satellite_best: Dict[str, tuple[float, str]],
    progress: RecoProgressReporter | None = None,
) -> tuple[dict[str, list[PairwiseMatch | CompactCandidate]], dict[str, str]]:
    candidate_lists: dict[str, list[PairwiseMatch | CompactCandidate]] = {}
    residual_bands: dict[str, str] = {}
    if progress:
        progress.begin_phase("Pass 1 · Stage A strict matching", "pass1_stage_a")
    _run_stage_a(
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
        progress=progress,
    )
    if progress and progress.enabled:
        progress.finish_phase(extra=provisional_match_counts(matches, unmatched_anchor, unmatched_satellite, progress.match_count_baseline))
    _build_stage_b_candidate_lists(
        anchor_rows=anchor_rows,
        satellite_rows=satellite_rows,
        config=config,
        unmatched_anchor=unmatched_anchor,
        unmatched_satellite=unmatched_satellite,
        satellite_dataset_id=satellite_dataset_id,
        anchor_best=anchor_best,
        satellite_best=satellite_best,
        candidate_lists=candidate_lists,
        residual_bands=residual_bands,
        matches=matches,
        progress=progress,
    )
    if progress:
        progress.begin_phase("Pass 1 · Missing GSTIN matching", "pass1_missing_gstin")
    build_missing_gstin_candidate_lists(
        anchor_rows=anchor_rows,
        satellite_rows=satellite_rows,
        config=config,
        unmatched_anchor=unmatched_anchor,
        unmatched_satellite=unmatched_satellite,
        satellite_dataset_id=satellite_dataset_id,
        anchor_best=anchor_best,
        satellite_best=satellite_best,
        candidate_lists=candidate_lists,
        residual_bands=residual_bands,
        progress=progress,
    )
    if progress:
        progress.finish_phase()
    return candidate_lists, residual_bands


def _run_stage_a(
    *,
    anchor_rows: Dict[str, RecoRow],
    satellite_rows: Dict[str, RecoRow],
    config: RecoConfig,
    unmatched_anchor: set[str],
    unmatched_satellite: set[str],
    matches: List[PairwiseMatch],
    step_counts: Dict[str, int],
    satellite_dataset_id: str,
    anchor_best: Dict[str, tuple[float, str]],
    satellite_best: Dict[str, tuple[float, str]],
    progress: RecoProgressReporter | None = None,
) -> None:
    buckets: dict[tuple[str, str, str], dict[str, list[str]]] = defaultdict(lambda: {"anchor": [], "satellite": []})
    for side, rows, unmatched in (("anchor", anchor_rows, unmatched_anchor), ("satellite", satellite_rows, unmatched_satellite)):
        for row_id in unmatched:
            row = rows[row_id]
            gstin = row.gstin.strip().upper()
            if not gstin:
                continue
            if row.invoice_no_norm:
                buckets[(gstin, "invoice", row.invoice_no_norm)][side].append(row_id)
            elif row.irn:
                buckets[(gstin, "irn", row.irn)][side].append(row_id)

    budget = CandidateBudget("Stage A", progress) if satellite_dataset_id == "gstr2b" else None
    if budget:
        budget.reserve(sum(len(bucket["anchor"]) * len(bucket["satellite"]) for bucket in buckets.values()))
    checked = 0
    for bucket in buckets.values():
        eligible: list[tuple[int, PairwiseMatch, str]] = []
        for anchor_id in bucket["anchor"]:
            if anchor_id not in unmatched_anchor:
                continue
            anchor_row = anchor_rows[anchor_id]
            for satellite_id in bucket["satellite"]:
                if satellite_id not in unmatched_satellite:
                    continue
                satellite_row = satellite_rows[satellite_id]
                match = score_candidate(
                    anchor_row=anchor_row,
                    satellite_row=satellite_row,
                    config=config,
                    satellite_dataset_id=satellite_dataset_id,
                    anchor_best=anchor_best,
                    satellite_best=satellite_best,
                )
                lane = _stage_a_lane(match)
                if lane:
                    lane_rank = 0 if lane == STEP_EXACT else 1
                    eligible.append((lane_rank, match, lane))
                checked += 1
                if budget and checked % CANDIDATE_CHECK_INTERVAL == 0:
                    budget.checkpoint()
        eligible.sort(key=lambda item: lane_sort_key(item[1], item[0]))
        for index, (_, match, lane) in enumerate(eligible, 1):
            if budget and index % CANDIDATE_CHECK_INTERVAL == 0:
                budget.checkpoint()
            if match["anchor_row_id"] not in unmatched_anchor or match["satellite_row_id"] not in unmatched_satellite:
                continue
            match["score"] = override_score(match["score"], tier=TIER_EXACT if lane == STEP_EXACT else TIER_STRONG)
            consume(match, matches, unmatched_anchor, unmatched_satellite, step_counts, lane)


def _build_stage_b_candidate_lists(
    *,
    anchor_rows: Dict[str, RecoRow],
    satellite_rows: Dict[str, RecoRow],
    config: RecoConfig,
    unmatched_anchor: set[str],
    unmatched_satellite: set[str],
    satellite_dataset_id: str,
    anchor_best: Dict[str, tuple[float, str]],
    satellite_best: Dict[str, tuple[float, str]],
    candidate_lists: dict[str, list[PairwiseMatch | CompactCandidate]],
    residual_bands: dict[str, str],
    matches: List[PairwiseMatch],
    progress: RecoProgressReporter | None = None,
) -> None:
    allow_no_invoice_support = satellite_dataset_id == "gstr2b"
    satellites_by_gstin: dict[str, list[str]] = defaultdict(list)
    for satellite_id in unmatched_satellite:
        satellite_row = satellite_rows[satellite_id]
        gstin = satellite_row.gstin.strip().upper()
        if not gstin:
            continue
        satellites_by_gstin[gstin].append(satellite_id)

    estimated_pairs = sum(
        len(satellites_by_gstin.get(anchor_rows[anchor_id].gstin.strip().upper(), ()))
        for anchor_id in unmatched_anchor
        if anchor_rows[anchor_id].gstin.strip()
    )
    limit = config.stage_b_pair_limit
    if limit is not None and estimated_pairs > limit:
        if progress:
            progress.stage_b_preflight_rejected(estimated_pairs=estimated_pairs, limit=limit)
        raise RecoMemorySafetyError(
            f"Stage B estimate of {estimated_pairs:,} candidate pairs exceeds the safe run limit of {limit:,}.",
            reason=MEMORY_STOP_CANDIDATE_PAIR_LIMIT,
        )

    progress = progress if progress is not None else RecoProgressReporter(None)
    if estimated_pairs:
        progress.ensure_not_cancelled()
        progress.ensure_memory_reserve()

    if not progress.enabled:
        pairs_since_check = 0
        for anchor_id in list(unmatched_anchor):
            anchor_row = anchor_rows[anchor_id]
            gstin = anchor_row.gstin.strip().upper()
            if not gstin:
                continue
            candidates: list[PairwiseMatch | CompactCandidate] = []
            for satellite_id in satellites_by_gstin.get(gstin, []):
                if satellite_id not in unmatched_satellite:
                    continue
                candidates.append(_score_stage_b_candidate(
                    anchor_row=anchor_row, satellite_row=satellite_rows[satellite_id], config=config,
                    satellite_dataset_id=satellite_dataset_id, anchor_best=anchor_best,
                    satellite_best=satellite_best, allow_no_invoice_support=allow_no_invoice_support,
                ))
                pairs_since_check += 1
                if pairs_since_check >= CANDIDATE_CHECK_INTERVAL:
                    progress.ensure_not_cancelled()
                    progress.ensure_memory_reserve()
                    pairs_since_check = 0
            _store_stage_b_candidates(anchor_id, candidates, candidate_lists, residual_bands)
        return

    anchors_by_gstin: dict[str, list[str]] = {}
    for anchor_id in anchor_rows:
        if anchor_id not in unmatched_anchor:
            continue
        anchor_row = anchor_rows[anchor_id]
        gstin = anchor_row.gstin.strip().upper()
        if not gstin:
            continue
        anchors_by_gstin.setdefault(gstin, []).append(anchor_id)
    ordered_satellites_by_gstin: dict[str, list[str]] = defaultdict(list)
    for satellite_id in satellite_rows:
        if satellite_id not in unmatched_satellite:
            continue
        gstin = satellite_rows[satellite_id].gstin.strip().upper()
        if gstin:
            ordered_satellites_by_gstin[gstin].append(satellite_id)
    groups = [(gstin, anchor_ids, ordered_satellites_by_gstin[gstin]) for gstin, anchor_ids in anchors_by_gstin.items() if ordered_satellites_by_gstin.get(gstin)]
    all_pair_total = sum(len(anchor_ids) * len(satellite_ids) for _, anchor_ids, satellite_ids in groups)
    progress.start_stage_b(
        group_total=len(groups), all_pair_total=all_pair_total,
        confirmed_matches=progress.match_count_baseline[0] + len(matches),
    )
    completed_pairs = 0
    pairs_since_check = 0
    for group_index, (_, anchor_ids, satellite_ids) in enumerate(groups, start=1):
        group_pairs = len(anchor_ids) * len(satellite_ids)
        progress.stage_b_group_started(
            group_index=group_index,
            anchor_rows=len(anchor_ids),
            satellite_rows=len(satellite_ids),
            group_pairs=group_pairs,
            all_pairs=completed_pairs,
        )
        for anchor_id in anchor_ids:
            anchor_row = anchor_rows[anchor_id]
            candidates: list[PairwiseMatch | CompactCandidate] = []
            for satellite_id in satellite_ids:
                if satellite_id not in unmatched_satellite:
                    continue
                match = _score_stage_b_candidate(
                    anchor_row=anchor_row, satellite_row=satellite_rows[satellite_id], config=config,
                    satellite_dataset_id=satellite_dataset_id, anchor_best=anchor_best,
                    satellite_best=satellite_best, allow_no_invoice_support=allow_no_invoice_support,
                )
                progress.stage_b_pair_scored()
                pairs_since_check += 1
                candidates.append(match)
                if pairs_since_check >= CANDIDATE_CHECK_INTERVAL:
                    progress.ensure_not_cancelled()
                    progress.ensure_memory_reserve()
                    progress.maybe_emit_stage_b()
                    pairs_since_check = 0
            _store_stage_b_candidates(anchor_id, candidates, candidate_lists, residual_bands)
            progress.stage_b_anchor_prepared()
        progress.stage_b_group_completed()
        completed_pairs += group_pairs
    progress.finish_stage_b()


def _score_stage_b_candidate(
    *,
    anchor_row: RecoRow,
    satellite_row: RecoRow,
    config: RecoConfig,
    satellite_dataset_id: str,
    anchor_best: Dict[str, tuple[float, str]],
    satellite_best: Dict[str, tuple[float, str]],
    allow_no_invoice_support: bool,
) -> PairwiseMatch | CompactCandidate:
    if cascade_shared.USE_COMPACT_STAGE_B_CANDIDATES:
        candidate = build_compact_candidate(
            anchor_row=anchor_row, satellite_row=satellite_row, config=config,
            satellite_dataset_id=satellite_dataset_id, anchor_best=anchor_best,
            satellite_best=satellite_best,
        )
        if not compact_has_positive_invoice_support(candidate):
            return with_max_tier(candidate, TIER_PROBABLE if allow_no_invoice_support else "Mismatch")
        return candidate
    match = score_candidate(
        anchor_row=anchor_row, satellite_row=satellite_row, config=config,
        satellite_dataset_id=satellite_dataset_id, anchor_best=anchor_best,
        satellite_best=satellite_best, compact=True,
    )
    if not has_positive_invoice_support(match["score"]):
        match["max_tier"] = TIER_PROBABLE if allow_no_invoice_support else "Mismatch"
    return match


def _store_stage_b_candidates(
    anchor_id: str,
    candidates: list[PairwiseMatch | CompactCandidate],
    candidate_lists: dict[str, list[PairwiseMatch | CompactCandidate]],
    residual_bands: dict[str, str],
) -> None:
    if cascade_shared.USE_COMPACT_STAGE_B_CANDIDATES:
        store_compact_candidate_list(anchor_id, list(candidates), candidate_lists, residual_bands)  # type: ignore[arg-type]
        return
    store_candidate_list(anchor_id, list(candidates), candidate_lists, residual_bands)  # type: ignore[arg-type]


def _stage_a_lane(match: PairwiseMatch) -> str:
    score = match["score"]
    if score.tier == "Mismatch":
        return ""
    basis = str(score.invoice_match_basis or "").strip().lower()
    exact_markers = [
        str(score.inv_value_marker_band or "").strip().lower(),
        str(score.taxable_marker_band or "").strip().lower(),
        str(score.tax_marker_band or "").strip().lower(),
        str(score.date_marker_band or "").strip().lower(),
    ]
    strong_markers = set(exact_markers)
    exact_identity = basis in {"raw", "normalized"} or (
        basis == "missing_identifier" and any(signal.name == SIG_IRN_EXACT for signal in score.signals)
    )
    if exact_identity and all(marker == "exact" for marker in exact_markers):
        return STEP_EXACT
    if basis.startswith("cleanup") and strong_markers.issubset({"exact", "strong"}):
        return STEP_STRONG
    return ""
