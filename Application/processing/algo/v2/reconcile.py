"""Top-level request validation and orchestration for the v2 reco engine."""

from __future__ import annotations

from collections import defaultdict
from typing import Dict, Iterable
from uuid import uuid4

from pydantic import ValidationError

from .cascade import run_cascade
from .progress import RecoProgressReporter
from .defaults import ROLE_ANCHOR, TIER_EXACT, TIER_MISMATCH, TIER_PROBABLE, TIER_STRONG
from .records import (
    DatasetCounts,
    DatasetMatchDetail,
    InputContractError,
    MatchedPair,
    OrphanCluster,
    RecoConfig,
    RecoCounts,
    RecoDataset,
    RecoMeta,
    RecoRow,
    ReconcileRequest,
    ReconcileResult,
    TraceBuckets,
    UnmatchedRow,
)
from .matching_cache import install_run_feature_cache, reset_run_feature_cache
from .scorer import score_pair


def _validate_request(request: ReconcileRequest) -> None:
    if len(request.datasets) < 2:
        raise InputContractError("reconcile() requires at least two datasets")
    dataset_ids = [dataset.dataset_id for dataset in request.datasets]
    if len(dataset_ids) != len(set(dataset_ids)):
        raise InputContractError("dataset_id values must be unique within one run")
    anchor_roles = [dataset.dataset_id for dataset in request.datasets if dataset.role == ROLE_ANCHOR]
    if len(anchor_roles) > 1:
        raise InputContractError("Only one dataset may have role='anchor'")
    for dataset in request.datasets:
        if not dataset.rows:
            raise InputContractError(f"Dataset '{dataset.dataset_id}' has no rows")
        row_ids = [row.row_id for row in dataset.rows]
        if len(row_ids) != len(set(row_ids)):
            raise InputContractError(f"Dataset '{dataset.dataset_id}' contains duplicate row_id values")
    if request.config.anchor_dataset_id and request.config.anchor_dataset_id not in dataset_ids:
        raise InputContractError(f"Unknown anchor_dataset_id: {request.config.anchor_dataset_id}")


def _select_anchor(datasets: list[RecoDataset], config: RecoConfig) -> tuple[RecoDataset, bool]:
    if config.anchor_dataset_id:
        return next(dataset for dataset in datasets if dataset.dataset_id == config.anchor_dataset_id), False
    explicit = [dataset for dataset in datasets if dataset.role == ROLE_ANCHOR]
    if explicit:
        return explicit[0], False
    anchor = max(datasets, key=lambda dataset: (len(dataset.rows), -datasets.index(dataset)))
    return anchor, True


def _aggregate_pairs(pairwise: Iterable[dict[str, object]], dataset_ids: list[str], anchor_dataset_id: str) -> list[MatchedPair]:
    aggregated: Dict[str, MatchedPair] = {}
    tier_rank = {TIER_EXACT: 3, TIER_STRONG: 2, TIER_PROBABLE: 1, TIER_MISMATCH: 0}
    for item in pairwise:
        score = item["score"]
        satellite_dataset_id = item["satellite_dataset_id"]
        anchor_row_id = item["anchor_row_id"]
        pair = aggregated.get(anchor_row_id)
        if pair is None:
            pair = MatchedPair(
                pair_id=str(uuid4()),
                anchor_dataset_id=anchor_dataset_id,
                anchor_row_id=anchor_row_id,
                anchor_row=item["anchor_row"],
                presence_flags={dataset_id: dataset_id == anchor_dataset_id for dataset_id in dataset_ids},
                score=score.total,
                tier=score.tier,
                tier_cap_reasons=list(score.tier_cap_reasons),
                match_step=item["match_step"],
                trace_buckets=TraceBuckets(),
                match_trace="",
                match_trace_text="",
            )
            aggregated[anchor_row_id] = pair
        pair.satellite_rows[satellite_dataset_id] = item["satellite_row_id"]
        pair.satellite_row_payloads[satellite_dataset_id] = item["satellite_row"]
        pair.presence_flags[satellite_dataset_id] = True
        pair.dataset_matches[satellite_dataset_id] = DatasetMatchDetail(
            dataset_id=satellite_dataset_id,
            row_id=item["satellite_row_id"],
            row=item["satellite_row"],
            score=score.total,
            tier=score.tier,
            tier_cap_reasons=list(score.tier_cap_reasons),
            match_step=item["match_step"],
            trace_buckets=score.trace_buckets,
            match_trace=score.match_trace,
            match_trace_text=score.match_trace_text,
            signals=score.signals,
            first_pass_band=score.first_pass_band,
            invoice_marker_band=score.invoice_marker_band,
            invoice_match_basis=score.invoice_match_basis,
            inv_value_marker_band=score.inv_value_marker_band,
            taxable_marker_band=score.taxable_marker_band,
            tax_marker_band=score.tax_marker_band,
            date_marker_band=score.date_marker_band,
        )
        if score.total > pair.score:
            pair.score = score.total
        if tier_rank.get(score.tier, 0) > tier_rank.get(pair.tier, 0):
            pair.tier = score.tier
        pair.tier_cap_reasons.extend(score.tier_cap_reasons)
        pair.trace_buckets.exact.extend(score.trace_buckets.exact)
        pair.trace_buckets.within_tolerance.extend(score.trace_buckets.within_tolerance)
        pair.trace_buckets.beyond_tolerance.extend(score.trace_buckets.beyond_tolerance)
        traces = [f"{dataset}:{detail.match_trace}" for dataset, detail in sorted(pair.dataset_matches.items())]
        texts = [f"{dataset}: {detail.match_trace_text}" for dataset, detail in sorted(pair.dataset_matches.items())]
        steps = sorted({detail.match_step for detail in pair.dataset_matches.values()})
        pair.match_step = ",".join(steps)
        pair.tier_cap_reasons = list(dict.fromkeys(pair.tier_cap_reasons))
        pair.match_trace = " || ".join(traces)
        pair.match_trace_text = " || ".join(texts)
    return list(aggregated.values())


def _run_orphan_clustering(anchor_dataset_id: str, datasets: list[RecoDataset], unmatched: dict[str, list[UnmatchedRow]], config: RecoConfig) -> list[OrphanCluster]:
    groups: Dict[str, list[tuple[str, RecoRow]]] = defaultdict(list)
    for dataset in datasets:
        if dataset.dataset_id == anchor_dataset_id:
            continue
        for item in unmatched.get(dataset.dataset_id, []):
            if item.row.invoice_no_norm:
                groups[item.row.invoice_no_norm].append((dataset.dataset_id, item.row))
    clusters: list[OrphanCluster] = []
    for invoice_no_norm, members in groups.items():
        if len({dataset_id for dataset_id, _ in members}) < 2:
            continue
        best_pair = None
        for idx, (left_dataset, left_row) in enumerate(members):
            for right_dataset, right_row in members[idx + 1 :]:
                if left_dataset == right_dataset:
                    continue
                score = score_pair(left_row, right_row, config)
                if score.total >= config.strong_score and (best_pair is None or score.total > best_pair[0].total):
                    best_pair = (score, left_dataset, left_row, right_dataset, right_row)
        if best_pair is None:
            continue
        score, _, _, _, _ = best_pair
        clusters.append(
            OrphanCluster(
                cluster_id=str(uuid4()),
                invoice_no_norm=invoice_no_norm,
                members={dataset_id: row.row_id for dataset_id, row in members},
                member_rows={dataset_id: row for dataset_id, row in members},
                best_pair_score=score.total,
                trace_buckets=score.trace_buckets,
                match_trace=score.match_trace,
                match_trace_text=score.match_trace_text,
                note=f"{'+'.join(sorted({dataset_id for dataset_id, _ in members}))} agree, absent from {anchor_dataset_id}",
            )
        )
    return clusters


def _build_counts(datasets: list[RecoDataset], matched_pairs: list[MatchedPair], unmatched: dict[str, list[UnmatchedRow]], orphan_count: int) -> RecoCounts:
    by_tier = {
        TIER_EXACT: 0,
        TIER_STRONG: 0,
        TIER_PROBABLE: 0,
        TIER_MISMATCH: sum(len(rows) for rows in unmatched.values()),
    }
    by_step: Dict[str, int] = {}
    matched_ids: Dict[str, set[str]] = {dataset.dataset_id: set() for dataset in datasets}
    for pair in matched_pairs:
        by_tier[pair.tier] = by_tier.get(pair.tier, 0) + 1
        matched_ids[pair.anchor_dataset_id].add(pair.anchor_row_id)
        for dataset_id, detail in pair.dataset_matches.items():
            matched_ids[dataset_id].add(detail.row_id)
            by_step[detail.match_step] = by_step.get(detail.match_step, 0) + 1
    by_dataset = {
        dataset.dataset_id: DatasetCounts(
            total=len(dataset.rows),
            matched=len(matched_ids[dataset.dataset_id]),
            unmatched=len(unmatched.get(dataset.dataset_id, [])),
        )
        for dataset in datasets
    }
    return RecoCounts(by_tier=by_tier, by_step=by_step, by_dataset=by_dataset, orphan_clustered=orphan_count)


def reconcile(request: ReconcileRequest | dict, *, progress_callback=None, stop_callback=None, match_count_baseline=(0, 0, 0)) -> ReconcileResult:
    try:
        request = request if isinstance(request, ReconcileRequest) else ReconcileRequest.model_validate(request)
    except ValidationError as exc:
        raise InputContractError(str(exc)) from exc
    _validate_request(request)
    datasets = request.datasets
    feature_cache_token = install_run_feature_cache(datasets)
    try:
        return _reconcile_with_feature_cache(request, progress_callback=progress_callback, stop_callback=stop_callback, match_count_baseline=match_count_baseline)
    finally:
        reset_run_feature_cache(feature_cache_token)


def _reconcile_with_feature_cache(request: ReconcileRequest, *, progress_callback=None, stop_callback=None, match_count_baseline=(0, 0, 0)) -> ReconcileResult:
    datasets = request.datasets
    config = request.config
    anchor_dataset, anchor_was_auto = _select_anchor(datasets, config)
    row_maps = {dataset.dataset_id: {row.row_id: row for row in dataset.rows} for dataset in datasets}
    pairwise_matches: list[dict[str, object]] = []
    anchor_best: Dict[str, tuple[float, str]] = {}
    satellite_best: Dict[str, Dict[str, tuple[float, str]]] = defaultdict(dict)
    total_reranked = 0
    reporter = RecoProgressReporter(progress_callback, stop_callback=stop_callback, match_count_baseline=match_count_baseline)
    for dataset in datasets:
        if dataset.dataset_id == anchor_dataset.dataset_id:
            continue
        outcome = run_cascade(
            anchor_dataset.dataset_id,
            row_maps[anchor_dataset.dataset_id],
            dataset.dataset_id,
            row_maps[dataset.dataset_id],
            config,
            progress=reporter,
        )
        pairwise_matches.extend(outcome["matches"])
        total_reranked += outcome["two_pass_reranked"]
        for row_id, best in outcome["best_anchor"].items():
            if row_id not in anchor_best or best[0] > anchor_best[row_id][0]:
                anchor_best[row_id] = best
        for row_id, best in outcome["best_satellite"].items():
            current = satellite_best[dataset.dataset_id].get(row_id)
            if current is None or best[0] > current[0]:
                satellite_best[dataset.dataset_id][row_id] = best
    if reporter:
        reporter.begin_phase("Building reconciliation results", "build_reconciliation_results")
    dataset_ids = [dataset.dataset_id for dataset in datasets]
    matched_pairs = _aggregate_pairs(pairwise_matches, dataset_ids, anchor_dataset.dataset_id)
    matched_anchor_ids = {pair.anchor_row_id for pair in matched_pairs}
    matched_satellite_ids: Dict[str, set[str]] = defaultdict(set)
    for pair in matched_pairs:
        for dataset_id, row_id in pair.satellite_rows.items():
            matched_satellite_ids[dataset_id].add(row_id)
    unmatched: dict[str, list[UnmatchedRow]] = {}
    for dataset in datasets:
        rows: list[UnmatchedRow] = []
        for row in dataset.rows:
            if dataset.dataset_id == anchor_dataset.dataset_id and row.row_id in matched_anchor_ids:
                continue
            if dataset.dataset_id != anchor_dataset.dataset_id and row.row_id in matched_satellite_ids[dataset.dataset_id]:
                continue
            if dataset.dataset_id == anchor_dataset.dataset_id:
                best = anchor_best.get(row.row_id, (0.0, ""))
            else:
                best = satellite_best[dataset.dataset_id].get(row.row_id, (0.0, ""))
            rows.append(UnmatchedRow(dataset_id=dataset.dataset_id, row_id=row.row_id, row=row, best_score=best[0], best_candidate_id=best[1]))
        unmatched[dataset.dataset_id] = rows
    orphan_clusters = _run_orphan_clustering(anchor_dataset.dataset_id, datasets, unmatched, config) if config.enable_orphan_clustering else []
    counts = _build_counts(datasets, matched_pairs, unmatched, len(orphan_clusters))
    meta = RecoMeta(
        run_id=str(uuid4()),
        anchor_dataset_id=anchor_dataset.dataset_id,
        anchor_was_autoselected=anchor_was_auto,
        datasets_in_run=dataset_ids,
        config_snapshot=config,
        two_pass_enabled=config.enable_two_pass,
        two_pass_reranked=total_reranked,
        orphan_clustering_ran=config.enable_orphan_clustering,
    )
    result = ReconcileResult(matched_pairs=matched_pairs, unmatched=unmatched, orphan_clusters=orphan_clusters, meta=meta, counts=counts)
    if reporter:
        reporter.finish_phase()
    return result
