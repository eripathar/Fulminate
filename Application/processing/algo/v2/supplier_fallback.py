"""Missing-GSTIN supplier fallback candidate discovery for the v2 cascade."""

from __future__ import annotations

from collections import defaultdict
from typing import Dict

from . import cascade_shared
from .candidate_safety import CANDIDATE_CHECK_INTERVAL, CandidateBudget
from .cascade_shared import PairwiseMatch, has_positive_invoice_support, pair_sort_key, score_candidate
from .compact_candidates import CompactCandidate, build_compact_candidate, has_positive_invoice_support as compact_has_positive_invoice_support, merge_candidate_list as merge_compact_candidate_list, pair_sort_key as compact_pair_sort_key, with_max_tier
from .defaults import TIER_PROBABLE
from .records import RecoConfig, RecoRow
from .scoring_signals import name_ratio
from .progress import RecoProgressReporter


ALLOW_LEGACY_GLOBAL_MISSING_IDENTITY_FALLBACK = True


def build_missing_gstin_candidate_lists(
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
    progress: RecoProgressReporter | None = None,
) -> None:
    """Add only candidate relationships that actually require GSTIN fallback."""
    threshold = config.supplier_bucket_threshold
    budget = CandidateBudget("Missing GSTIN matching", progress) if satellite_dataset_id == "gstr2b" else None
    if threshold is None:
        if progress:
            progress.start_missing_identity(routes=1)
        _build_legacy_blank_gstin_candidate_lists(
            anchor_rows=anchor_rows, satellite_rows=satellite_rows, config=config,
            unmatched_anchor=unmatched_anchor, unmatched_satellite=unmatched_satellite,
            satellite_dataset_id=satellite_dataset_id, anchor_best=anchor_best,
            satellite_best=satellite_best, candidate_lists=candidate_lists,
            residual_bands=residual_bands, progress=progress, budget=budget,
        )
        if progress:
            progress.finish_missing_identity()
        return

    if progress:
        progress.start_missing_identity(routes=3 if ALLOW_LEGACY_GLOBAL_MISSING_IDENTITY_FALLBACK else 2)
    # Route 1: blank anchors can consider any named satellite.  Route 2: a
    # populated anchor can only use a blank satellite.  This is deliberately
    # disjoint and avoids any supplier fuzzy work for all-populated runs.
    blank_anchor_buckets = _supplier_buckets(anchor_rows, unmatched_anchor, blank_gstin=True)
    all_satellite_buckets = _supplier_buckets(satellite_rows, unmatched_satellite, blank_gstin=None)
    populated_anchor_buckets = _supplier_buckets(anchor_rows, unmatched_anchor, blank_gstin=False)
    blank_satellite_buckets = _supplier_buckets(satellite_rows, unmatched_satellite, blank_gstin=True)

    _add_ranked_supplier_candidates(
        anchor_buckets=blank_anchor_buckets,
        satellite_buckets=all_satellite_buckets,
        anchor_rows=anchor_rows,
        satellite_rows=satellite_rows,
        config=config,
        satellite_dataset_id=satellite_dataset_id,
        anchor_best=anchor_best,
        satellite_best=satellite_best,
        candidate_lists=candidate_lists,
        residual_bands=residual_bands, progress=progress, route_index=1, budget=budget,
    )
    _add_ranked_supplier_candidates(
        anchor_buckets=populated_anchor_buckets,
        satellite_buckets=blank_satellite_buckets,
        anchor_rows=anchor_rows,
        satellite_rows=satellite_rows,
        config=config,
        satellite_dataset_id=satellite_dataset_id,
        anchor_best=anchor_best,
        satellite_best=satellite_best,
        candidate_lists=candidate_lists,
        residual_bands=residual_bands, progress=progress, route_index=2, budget=budget,
    )

    # FUTURE MISSING-IDENTITY EXTENSION POINT:
    # - Insert agent-assisted candidate selection here.
    # - Insert manual UI review / confirmation here.
    # The current global fallback is intentionally retained until a reviewed
    # replacement exists.
    if ALLOW_LEGACY_GLOBAL_MISSING_IDENTITY_FALLBACK:
        _build_legacy_blank_gstin_candidate_lists(
            anchor_rows=anchor_rows, satellite_rows=satellite_rows, config=config,
            unmatched_anchor=unmatched_anchor, unmatched_satellite=unmatched_satellite,
            satellite_dataset_id=satellite_dataset_id, anchor_best=anchor_best,
            satellite_best=satellite_best, candidate_lists=candidate_lists,
            residual_bands=residual_bands, only_blank_supplier=True, progress=progress, budget=budget,
        )
    if progress:
        progress.finish_missing_identity()


def store_candidate_list(anchor_id: str, candidates: list[PairwiseMatch], candidate_lists: dict[str, list[PairwiseMatch]], residual_bands: dict[str, str]) -> None:
    if not candidates:
        return
    candidates.sort(key=pair_sort_key)
    candidate_lists[anchor_id] = candidates
    _set_residual_band(anchor_id, candidates, residual_bands)


def _supplier_buckets(rows: Dict[str, RecoRow], unmatched_ids: set[str], *, blank_gstin: bool | None) -> dict[str, list[str]]:
    buckets: dict[str, list[str]] = defaultdict(list)
    for row_id, row in rows.items():
        if row_id not in unmatched_ids:
            continue
        has_gstin = bool(row.gstin.strip())
        if blank_gstin is not None and has_gstin == blank_gstin:
            continue
        key = _supplier_bucket_key(row)
        if key:
            buckets[key].append(row_id)
    return buckets


def _supplier_bucket_key(row: RecoRow) -> str:
    return str(row.supplier_name or "").upper().strip()


def _add_ranked_supplier_candidates(
    *,
    anchor_buckets: dict[str, list[str]], satellite_buckets: dict[str, list[str]],
    anchor_rows: Dict[str, RecoRow], satellite_rows: Dict[str, RecoRow], config: RecoConfig,
    satellite_dataset_id: str, anchor_best: Dict[str, tuple[float, str]],
    satellite_best: Dict[str, tuple[float, str]], candidate_lists: dict[str, list[PairwiseMatch | CompactCandidate]],
    residual_bands: dict[str, str], progress: RecoProgressReporter | None = None, route_index: int = 0,
    budget: CandidateBudget | None = None,
) -> None:
    allow_no_invoice_support = satellite_dataset_id == "gstr2b"
    if progress:
        upper_bound = sum(map(len, anchor_buckets.values())) * sum(map(len, satellite_buckets.values()))
        progress.missing_identity_route_started(index=route_index, route="supplier buckets (upper bound)", estimated_pairs=upper_bound)
    if budget:
        name_budget = CandidateBudget("Missing GSTIN supplier names", progress)
        name_budget.reserve(len(anchor_buckets) * len(satellite_buckets))
    checked = 0
    name_checks = 0
    for anchor_name, anchor_ids in anchor_buckets.items():
        eligible = []
        for satellite_name in satellite_buckets:
            ratio = name_ratio(anchor_name, satellite_name)
            if ratio >= config.supplier_bucket_threshold:
                eligible.append((ratio, satellite_name))
            name_checks += 1
            if budget and name_checks % CANDIDATE_CHECK_INTERVAL == 0:
                name_budget.checkpoint()
        if budget:
            budget.reserve(len(anchor_ids) * sum(len(satellite_buckets[name]) for _, name in eligible))
        eligible.sort(key=lambda item: -item[0])
        ranked: dict[str, list[tuple[int, PairwiseMatch | CompactCandidate]]] = defaultdict(list)
        rank = -1
        previous_ratio: float | None = None
        for ratio, satellite_name in eligible:
            if previous_ratio is None or ratio != previous_ratio:
                rank += 1
                previous_ratio = ratio
            # FUTURE SUPPLIER-RESOLUTION EXTENSION POINT: equally ranked
            # buckets remain eligible and use the existing invoice scorer.
            for anchor_id in anchor_ids:
                for satellite_id in satellite_buckets[satellite_name]:
                    match = _score_missing_candidate(
                        anchor_row=anchor_rows[anchor_id], satellite_row=satellite_rows[satellite_id], config=config,
                        satellite_dataset_id=satellite_dataset_id, anchor_best=anchor_best,
                        satellite_best=satellite_best, allow_no_invoice_support=allow_no_invoice_support,
                    )
                    if allow_no_invoice_support and not anchor_rows[anchor_id].gstin.strip() and satellite_rows[satellite_id].gstin.strip():
                        match = _with_missing_gstin_max_tier(match)
                    ranked[anchor_id].append((rank, match))
                    checked += 1
                    if progress:
                        progress.missing_identity_pair_scored()
                    if checked % CANDIDATE_CHECK_INTERVAL == 0:
                        _check_missing_identity_safety(progress, budget)
        for anchor_id, candidates in ranked.items():
            candidates.sort(key=lambda item: (item[0], _candidate_pair_sort_key(item[1])))
            _merge_candidate_list(anchor_id, [match for _, match in candidates], candidate_lists, residual_bands)


def _build_legacy_blank_gstin_candidate_lists(
    *, anchor_rows: Dict[str, RecoRow], satellite_rows: Dict[str, RecoRow], config: RecoConfig,
    unmatched_anchor: set[str], unmatched_satellite: set[str], satellite_dataset_id: str,
    anchor_best: Dict[str, tuple[float, str]], satellite_best: Dict[str, tuple[float, str]],
    candidate_lists: dict[str, list[PairwiseMatch | CompactCandidate]], residual_bands: dict[str, str], only_blank_supplier: bool = False,
    progress: RecoProgressReporter | None = None,
    budget: CandidateBudget | None = None,
) -> None:
    allow_no_invoice_support = satellite_dataset_id == "gstr2b"
    eligible_anchors = [
        anchor_id for anchor_id in unmatched_anchor
        if not anchor_rows[anchor_id].gstin.strip()
        and (not only_blank_supplier or not _supplier_bucket_key(anchor_rows[anchor_id]))
    ]
    candidate_total = len(eligible_anchors) * len(unmatched_satellite)
    if progress:
        progress.missing_identity_route_started(index=3 if only_blank_supplier else 1, route="global fallback",
                                                estimated_pairs=candidate_total)
    if budget:
        budget.reserve(candidate_total)
    checked = 0
    for anchor_id in eligible_anchors:
        anchor_row = anchor_rows[anchor_id]
        candidates: list[PairwiseMatch | CompactCandidate] = []
        for satellite_id in unmatched_satellite:
            satellite_row = satellite_rows[satellite_id]
            match = _score_missing_candidate(
                anchor_row=anchor_row, satellite_row=satellite_row, config=config,
                satellite_dataset_id=satellite_dataset_id, anchor_best=anchor_best,
                satellite_best=satellite_best, allow_no_invoice_support=allow_no_invoice_support,
            )
            if allow_no_invoice_support and satellite_row.gstin.strip():
                match = _with_missing_gstin_max_tier(match)
            candidates.append(match)
            checked += 1
            if progress:
                progress.missing_identity_pair_scored()
            if checked % CANDIDATE_CHECK_INTERVAL == 0:
                _check_missing_identity_safety(progress, budget)
        _merge_candidate_list(anchor_id, candidates, candidate_lists, residual_bands)


def _check_missing_identity_safety(progress: RecoProgressReporter | None, budget: CandidateBudget | None) -> None:
    if budget:
        budget.checkpoint()
    elif progress:
        progress.ensure_not_cancelled()
        progress.ensure_memory_reserve()
    if progress:
        progress.maybe_emit_missing_identity()


def _score_missing_candidate(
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
    _apply_missing_gstin_tier_cap(match, satellite_row, allow_no_invoice_support=allow_no_invoice_support)
    return match


def _with_missing_gstin_max_tier(candidate: PairwiseMatch | CompactCandidate) -> PairwiseMatch | CompactCandidate:
    if isinstance(candidate, CompactCandidate):
        return with_max_tier(candidate, TIER_PROBABLE)
    candidate["max_tier"] = TIER_PROBABLE
    return candidate


def _candidate_pair_sort_key(candidate: PairwiseMatch | CompactCandidate) -> tuple[float, int, float, int]:
    return compact_pair_sort_key(candidate) if isinstance(candidate, CompactCandidate) else pair_sort_key(candidate)


def _apply_missing_gstin_tier_cap(match: PairwiseMatch, satellite_row: RecoRow, *, allow_no_invoice_support: bool) -> None:
    if not has_positive_invoice_support(match["score"]):
        match["max_tier"] = TIER_PROBABLE if allow_no_invoice_support else "Mismatch"


def _merge_candidate_list(anchor_id: str, fallback_candidates: list[PairwiseMatch | CompactCandidate], candidate_lists: dict[str, list[PairwiseMatch | CompactCandidate]], residual_bands: dict[str, str]) -> None:
    if not fallback_candidates:
        return
    if cascade_shared.USE_COMPACT_STAGE_B_CANDIDATES:
        merge_compact_candidate_list(anchor_id, fallback_candidates, candidate_lists, residual_bands)  # type: ignore[arg-type]
        return
    candidate_lists[anchor_id] = [*candidate_lists.get(anchor_id, []), *fallback_candidates]
    _set_residual_band(anchor_id, candidate_lists[anchor_id], residual_bands)  # type: ignore[arg-type]


def _set_residual_band(anchor_id: str, candidates: list[PairwiseMatch], residual_bands: dict[str, str]) -> None:
    score = candidates[0]["score"]
    if has_positive_invoice_support(score) and str(score.first_pass_band or "").lower() == "probable" and score.tier != "Mismatch" and "short_invoice_support_missing" not in score.tier_cap_reasons:
        residual_bands[anchor_id] = "probable"
    else:
        residual_bands[anchor_id] = "mismatch"
