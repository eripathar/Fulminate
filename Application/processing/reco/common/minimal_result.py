"""Build an algo-v2-compatible result for deterministic sparse-register matches."""

from __future__ import annotations

from typing import Callable
from uuid import uuid4

import pandas as pd

from Application.processing.algo.v2.candidate_safety import CandidateBudget
from Application.processing.algo.v2.prologue import RECO_ROW_ID_COLUMN
from Application.processing.algo.v2.records import (
    DatasetCounts,
    DatasetMatchDetail,
    MatchedPair,
    RecoConfig,
    RecoCounts,
    RecoDataset,
    RecoMeta,
    ReconcileResult,
    TraceBuckets,
    UnmatchedRow,
)

from .minimal_register import minimal_candidate_pairs


def build_minimal_reconcile_result(
    *,
    books_df: pd.DataFrame,
    portal_df: pd.DataFrame,
    books_dataset: RecoDataset,
    portal_dataset: RecoDataset,
    review_state: dict[str, object],
    progress_callback: Callable[[str], None] | None = None,
    candidate_budget: CandidateBudget | None = None,
) -> tuple[ReconcileResult, list[dict[str, object]]]:
    books_rows = _indexed_engine_rows(books_df, books_dataset)
    portal_rows = _indexed_engine_rows(portal_df, portal_dataset)
    matches, ambiguous = minimal_candidate_pairs(
        books_df.loc[list(books_rows)], portal_df.loc[list(portal_rows)], review_state,
        progress_callback=progress_callback, candidate_budget=candidate_budget,
    )
    matched_books: set[int] = set()
    matched_portal: set[int] = set()
    pairs: list[MatchedPair] = []
    by_tier: dict[str, int] = {}
    for books_index, portal_index, tier in matches:
        books_row = books_rows[books_index]
        portal_row = portal_rows[portal_index]
        matched_books.add(books_index)
        matched_portal.add(portal_index)
        score = 100.0 if tier == "Exact" else 90.0
        detail = DatasetMatchDetail(
            dataset_id=portal_dataset.dataset_id,
            row_id=portal_row.row_id,
            row=portal_row,
            score=score,
            tier=tier,
            match_step="minimal_indicators",
            trace_buckets=TraceBuckets(),
            match_trace="Minimal register indicators",
            match_trace_text="Matched using the available date and monetary indicators.",
        )
        pairs.append(MatchedPair(
            pair_id=f"minimal:{books_row.row_id}:{portal_row.row_id}",
            anchor_dataset_id=books_dataset.dataset_id,
            anchor_row_id=books_row.row_id,
            anchor_row=books_row,
            satellite_rows={portal_dataset.dataset_id: portal_row.row_id},
            satellite_row_payloads={portal_dataset.dataset_id: portal_row},
            presence_flags={portal_dataset.dataset_id: True},
            dataset_matches={portal_dataset.dataset_id: detail},
            score=score,
            tier=tier,
            match_step="minimal_indicators",
            trace_buckets=TraceBuckets(),
            match_trace="Minimal register indicators",
            match_trace_text="Matched using the available date and monetary indicators.",
        ))
        by_tier[tier] = by_tier.get(tier, 0) + 1

    unmatched_books = [
        UnmatchedRow(dataset_id=books_dataset.dataset_id, row_id=row.row_id, row=row)
        for index, row in books_rows.items()
        if index not in matched_books
    ]
    unmatched_portal = [
        UnmatchedRow(dataset_id=portal_dataset.dataset_id, row_id=row.row_id, row=row)
        for index, row in portal_rows.items()
        if index not in matched_portal
    ]
    config = RecoConfig(anchor_dataset_id=books_dataset.dataset_id)
    result = ReconcileResult(
        matched_pairs=pairs,
        unmatched={
            books_dataset.dataset_id: unmatched_books,
            portal_dataset.dataset_id: unmatched_portal,
        },
        meta=RecoMeta(
            run_id=f"minimal-{uuid4().hex}",
            anchor_dataset_id=books_dataset.dataset_id,
            anchor_was_autoselected=False,
            datasets_in_run=[books_dataset.dataset_id, portal_dataset.dataset_id],
            config_snapshot=config,
        ),
        counts=RecoCounts(
            by_tier=by_tier,
            by_step={"minimal_indicators": len(pairs)},
            by_dataset={
                books_dataset.dataset_id: DatasetCounts(
                    total=len(books_rows),
                    matched=len(matched_books),
                    unmatched=len(unmatched_books),
                ),
                portal_dataset.dataset_id: DatasetCounts(
                    total=len(portal_rows),
                    matched=len(matched_portal),
                    unmatched=len(unmatched_portal),
                ),
            },
        ),
    )
    return result, ambiguous


def _indexed_engine_rows(frame: pd.DataFrame, dataset: RecoDataset) -> dict:
    by_id = {row.row_id: row for row in dataset.rows}
    return {index: by_id[row_id] for index, row_id in frame[RECO_ROW_ID_COLUMN].items() if row_id in by_id}


def build_reversed_minimal_reconcile_result(
    *,
    sparse_df: pd.DataFrame,
    anchor_df: pd.DataFrame,
    sparse_dataset: RecoDataset,
    anchor_dataset: RecoDataset,
    review_state: dict[str, object],
    progress_callback: Callable[[str], None] | None = None,
) -> tuple[ReconcileResult, list[dict[str, object]]]:
    matches, ambiguous = minimal_candidate_pairs(sparse_df, anchor_df, review_state, progress_callback=progress_callback)
    sparse_rows = {index: row for index, row in enumerate(sparse_dataset.rows)}
    anchor_rows = {index: row for index, row in enumerate(anchor_dataset.rows)}
    matched_sparse: set[int] = set()
    matched_anchor: set[int] = set()
    pairs: list[MatchedPair] = []
    by_tier: dict[str, int] = {}
    for sparse_index, anchor_index, tier in matches:
        sparse_row = sparse_rows[sparse_index]
        anchor_row = anchor_rows[anchor_index]
        matched_sparse.add(sparse_index)
        matched_anchor.add(anchor_index)
        score = 100.0 if tier == "Exact" else 90.0
        detail = DatasetMatchDetail(
            dataset_id=sparse_dataset.dataset_id,
            row_id=sparse_row.row_id,
            row=sparse_row,
            score=score,
            tier=tier,
            match_step="minimal_indicators",
            trace_buckets=TraceBuckets(),
            match_trace="Minimal register indicators",
            match_trace_text="Matched using the available date and monetary indicators.",
        )
        pairs.append(MatchedPair(
            pair_id=f"minimal:{anchor_row.row_id}:{sparse_row.row_id}",
            anchor_dataset_id=anchor_dataset.dataset_id,
            anchor_row_id=anchor_row.row_id,
            anchor_row=anchor_row,
            satellite_rows={sparse_dataset.dataset_id: sparse_row.row_id},
            satellite_row_payloads={sparse_dataset.dataset_id: sparse_row},
            presence_flags={sparse_dataset.dataset_id: True},
            dataset_matches={sparse_dataset.dataset_id: detail},
            score=score,
            tier=tier,
            match_step="minimal_indicators",
            trace_buckets=TraceBuckets(),
            match_trace="Minimal register indicators",
            match_trace_text="Matched using the available date and monetary indicators.",
        ))
        by_tier[tier] = by_tier.get(tier, 0) + 1
    unmatched_anchor = [
        UnmatchedRow(dataset_id=anchor_dataset.dataset_id, row_id=row.row_id, row=row)
        for index, row in anchor_rows.items() if index not in matched_anchor
    ]
    unmatched_sparse = [
        UnmatchedRow(dataset_id=sparse_dataset.dataset_id, row_id=row.row_id, row=row)
        for index, row in sparse_rows.items() if index not in matched_sparse
    ]
    config = RecoConfig(anchor_dataset_id=anchor_dataset.dataset_id)
    return ReconcileResult(
        matched_pairs=pairs,
        unmatched={anchor_dataset.dataset_id: unmatched_anchor, sparse_dataset.dataset_id: unmatched_sparse},
        meta=RecoMeta(
            run_id=f"minimal-{uuid4().hex}",
            anchor_dataset_id=anchor_dataset.dataset_id,
            anchor_was_autoselected=False,
            datasets_in_run=[anchor_dataset.dataset_id, sparse_dataset.dataset_id],
            config_snapshot=config,
        ),
        counts=RecoCounts(
            by_tier=by_tier,
            by_step={"minimal_indicators": len(pairs)},
            by_dataset={
                anchor_dataset.dataset_id: DatasetCounts(total=len(anchor_rows), matched=len(matched_anchor), unmatched=len(unmatched_anchor)),
                sparse_dataset.dataset_id: DatasetCounts(total=len(sparse_rows), matched=len(matched_sparse), unmatched=len(unmatched_sparse)),
            },
        ),
    ), ambiguous
