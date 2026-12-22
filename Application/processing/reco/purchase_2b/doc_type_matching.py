"""Document-type first pass for Purchase vs GSTR-2B reconciliation."""
from __future__ import annotations

from collections.abc import Callable
from collections import Counter
from uuid import uuid4

from Application.processing.algo.v2 import RecoConfig, ReconcileRequest, reconcile
from Application.processing.algo.v2.progress import RecoProgressReporter
from Application.processing.algo.v2.records import DatasetCounts, DatasetMatchDetail, MatchedPair, RecoCounts, RecoDataset, RecoMeta, ReconcileResult, UnmatchedRow

from .doc_types import B2B, CREDIT_NOTE, DEBIT_NOTE, INITIAL_MATCH_TYPES, OTHER


def reconcile_with_document_types(
    *,
    books_dataset: RecoDataset,
    two_b_dataset: RecoDataset,
    config: RecoConfig,
    progress_callback: Callable[[str], None] | None = None,
    stop_callback: Callable[[], bool] | None = None,
) -> ReconcileResult:
    """Prefer equal document types, then retain the established residual cascade.

    Only B2B, Credit Note, and Debit Note receive a type-specific first pass.
    Every unconsumed row, including OTHER, is deliberately sent to the existing
    generic cascade.  This preserves the established graceful matching path.
    """
    matched_pairs = []
    consumed_books: set[str] = set()
    consumed_two_b: set[str] = set()
    seed_meta = None
    for doc_type in INITIAL_MATCH_TYPES:
        books_rows = [row for row in books_dataset.rows if row.row_id not in consumed_books and books_doc_type_row(row) == doc_type]
        two_b_rows = [row for row in two_b_dataset.rows if row.row_id not in consumed_two_b and two_b_doc_type_row(row) == doc_type]
        if not books_rows or not two_b_rows:
            continue
        result = reconcile(
            ReconcileRequest(
                datasets=[
                    books_dataset.model_copy(update={"rows": books_rows}),
                    two_b_dataset.model_copy(update={"rows": two_b_rows}),
                ],
                config=config,
            ),
            progress_callback=progress_callback,
            stop_callback=stop_callback,
            match_count_baseline=(
                len(matched_pairs),
                len(books_dataset.rows) - len(consumed_books) - len(books_rows),
                len(two_b_dataset.rows) - len(consumed_two_b) - len(two_b_rows),
            ),
        )
        seed_meta = result.meta
        matched_pairs.extend(result.matched_pairs)
        _add_consumed_ids(result, consumed_books, consumed_two_b)

    residual_books = [row for row in books_dataset.rows if row.row_id not in consumed_books]
    residual_two_b = [row for row in two_b_dataset.rows if row.row_id not in consumed_two_b]
    if residual_books and residual_two_b:
        residual = reconcile(
            ReconcileRequest(
                datasets=[
                    books_dataset.model_copy(update={"rows": residual_books}),
                    two_b_dataset.model_copy(update={"rows": residual_two_b}),
                ],
                config=config,
            ),
            progress_callback=progress_callback,
            stop_callback=stop_callback,
            match_count_baseline=(len(matched_pairs), 0, 0),
        )
        matched_pairs.extend(residual.matched_pairs)
        _add_consumed_ids(residual, consumed_books, consumed_two_b)
        unmatched = residual.unmatched
        orphan_clusters = residual.orphan_clusters
        meta = residual.meta
    else:
        unmatched = {"books": [], "gstr2b": []}
        orphan_clusters = []
        meta = None

    # Rows that never entered a two-sided cascade still need a normal unmatched
    # result row; their best candidate is intentionally blank/zero.
    unmatched = _complete_unmatched(
        books_dataset=books_dataset,
        two_b_dataset=two_b_dataset,
        unmatched=unmatched,
        consumed_books=consumed_books,
        consumed_two_b=consumed_two_b,
    )
    if meta is None:
        meta = seed_meta or RecoMeta(
            run_id=str(uuid4()), anchor_dataset_id=books_dataset.dataset_id,
            anchor_was_autoselected=False, datasets_in_run=[books_dataset.dataset_id, two_b_dataset.dataset_id],
            config_snapshot=config,
        )
    return ReconcileResult(
        matched_pairs=matched_pairs,
        unmatched=unmatched,
        orphan_clusters=orphan_clusters,
        meta=meta,
        counts=_build_counts(books_dataset, two_b_dataset, matched_pairs, unmatched, len(orphan_clusters)),
    )


def books_doc_type_row(row: object) -> str:
    return _reco_row_doc_type(row)


def two_b_doc_type_row(row: object) -> str:
    return _reco_row_doc_type(row)


def _reco_row_doc_type(row: object) -> str:
    value = str(getattr(row, "doc_type", "") or "").strip().upper()
    if value == "INV":
        return B2B
    if value == "CDN":
        return CREDIT_NOTE
    if value == "DBN":
        return DEBIT_NOTE
    return OTHER


def _add_consumed_ids(result: ReconcileResult, books: set[str], two_b: set[str]) -> None:
    for pair in result.matched_pairs:
        books.add(pair.anchor_row_id)
        detail = pair.dataset_matches.get("gstr2b")
        if detail:
            two_b.add(detail.row_id)


def _complete_unmatched(*, books_dataset, two_b_dataset, unmatched, consumed_books, consumed_two_b):
    result = {"books": list(unmatched.get("books", [])), "gstr2b": list(unmatched.get("gstr2b", []))}
    present_books = {item.row_id for item in result["books"]}
    present_two_b = {item.row_id for item in result["gstr2b"]}
    result["books"].extend(
        UnmatchedRow(dataset_id="books", row_id=row.row_id, row=row)
        for row in books_dataset.rows if row.row_id not in consumed_books and row.row_id not in present_books
    )
    result["gstr2b"].extend(
        UnmatchedRow(dataset_id="gstr2b", row_id=row.row_id, row=row)
        for row in two_b_dataset.rows if row.row_id not in consumed_two_b and row.row_id not in present_two_b
    )
    return result


def _build_counts(books_dataset, two_b_dataset, pairs, unmatched, orphan_count):
    by_tier: dict[str, int] = {}
    by_step: dict[str, int] = {}
    for pair in pairs:
        by_tier[pair.tier] = by_tier.get(pair.tier, 0) + 1
        by_step[pair.match_step] = by_step.get(pair.match_step, 0) + 1
    return RecoCounts(
        by_tier=by_tier,
        by_step=by_step,
        by_dataset={
            "books": DatasetCounts(total=len(books_dataset.rows), matched=len(pairs), unmatched=len(unmatched["books"])),
            "gstr2b": DatasetCounts(total=len(two_b_dataset.rows), matched=len(pairs), unmatched=len(unmatched["gstr2b"])),
        },
        orphan_clustered=orphan_count,
    )


__all__ = ["reconcile_with_document_types"]


def finalize_effective_result(result: ReconcileResult, books_map: dict[str, dict[str, object]], two_b_map: dict[str, dict[str, object]], cutoff: float, *, minimal_mode: bool, progress: RecoProgressReporter | None = None) -> None:
    """Finalize recoveries and status once, before any output consumes the result."""
    from .doc_types import types_differ
    from .import_matching import IMPORT_MATCH_STEP, recover_import_matches
    from .prep_purchase import _PASS2_MISMATCH_REMATCH_STEP, _recover_mismatch_rematches, _tax_diff_heads_from_dicts

    if not minimal_mode:
        books_items = list(result.unmatched.get("books", []))
        two_b_items = list(result.unmatched.get("gstr2b", []))
        all_imports = recover_import_matches(books_items=books_items, two_b_items=two_b_items, books_map=books_map, two_b_map=two_b_map, config=result.meta.config_snapshot, progress=progress)
        imports = [item for item in all_imports if item.status != "Mismatch"]
        used_books = {item.books_row_id for item in imports}
        used_two_b = {item.two_b_row_id for item in imports}
        recovered = _recover_mismatch_rematches(
            books_items=[item for item in books_items if item.row_id not in used_books],
            two_b_items=[item for item in two_b_items if item.row_id not in used_two_b],
            config=result.meta.config_snapshot, cutoff=cutoff, progress=progress,
        )
        used_books.update(item.books_row_id for item in recovered)
        used_two_b.update(item.two_b_row_id for item in recovered)
        imports.extend(item for item in all_imports if item.status == "Mismatch" and item.books_row_id not in used_books and item.two_b_row_id not in used_two_b)
        books_rows = {item.row_id: item.row for item in books_items}
        two_b_rows = {item.row_id: item.row for item in two_b_items}
        for item, step in [*((item, IMPORT_MATCH_STEP) for item in imports), *((item, _PASS2_MISMATCH_REMATCH_STEP) for item in recovered)]:
            score = getattr(item, "score", None) or item.score_payload
            status = getattr(item, "status", None) or item.final_status
            left, right = books_rows[item.books_row_id], two_b_rows[item.two_b_row_id]
            detail = DatasetMatchDetail(
                dataset_id="gstr2b", row_id=right.row_id, row=right, score=score.total,
                tier=status, match_step=step, signals=score.signals, trace_buckets=score.trace_buckets,
                tier_cap_reasons=list(score.tier_cap_reasons), match_trace=score.match_trace,
                match_trace_text=score.match_trace_text, invoice_marker_band=score.invoice_marker_band,
                invoice_match_basis=score.invoice_match_basis, inv_value_marker_band=score.inv_value_marker_band,
                taxable_marker_band=score.taxable_marker_band, tax_marker_band=score.tax_marker_band,
                date_marker_band=score.date_marker_band,
            )
            result.matched_pairs.append(MatchedPair(
                pair_id=f"{step}:{left.row_id}:{right.row_id}", anchor_dataset_id="books",
                anchor_row_id=left.row_id, anchor_row=left, satellite_rows={"gstr2b": right.row_id},
                satellite_row_payloads={"gstr2b": right}, presence_flags={"gstr2b": True},
                dataset_matches={"gstr2b": detail}, tier=status, score=score.total,
                match_step=step, tier_cap_reasons=list(score.tier_cap_reasons), trace_buckets=score.trace_buckets,
                match_trace=score.match_trace, match_trace_text=score.match_trace_text,
            ))

    for pair in result.matched_pairs:
        detail = pair.dataset_matches.get("gstr2b")
        if not detail or pair.anchor_row_id not in books_map or detail.row_id not in two_b_map:
            continue
        reasons = list(pair.tier_cap_reasons)
        if not minimal_mode and _tax_diff_heads_from_dicts(books_map[pair.anchor_row_id], two_b_map[detail.row_id], cutoff):
            pair.tier = "Mismatch"
            reasons.append("tax_diff_beyond_cutoff")
        if types_differ(books_map[pair.anchor_row_id], two_b_map[detail.row_id]):
            pair.tier = "Mismatch"
            reasons.append("document_type_mismatch")
        pair.tier_cap_reasons = list(dict.fromkeys([*reasons, *detail.tier_cap_reasons]))
        detail.tier, detail.tier_cap_reasons = pair.tier, list(pair.tier_cap_reasons)
    used = {"books": {pair.anchor_row_id for pair in result.matched_pairs}, "gstr2b": {detail.row_id for pair in result.matched_pairs if (detail := pair.dataset_matches.get("gstr2b"))}}
    for dataset, ids in used.items():
        result.unmatched[dataset] = [item for item in result.unmatched.get(dataset, []) if item.row_id not in ids]
        if dataset in result.counts.by_dataset:
            result.counts.by_dataset[dataset].matched = len(ids)
            result.counts.by_dataset[dataset].unmatched = len(result.unmatched[dataset])
    result.orphan_clusters = [cluster for cluster in result.orphan_clusters if not any(row_id in used.get(dataset, set()) for dataset, row_id in cluster.members.items())]
    result.counts.by_tier = dict(Counter(pair.tier for pair in result.matched_pairs))
    result.counts.by_step = dict(Counter(pair.match_step for pair in result.matched_pairs))
    result.counts.orphan_clustered = len(result.orphan_clusters)
