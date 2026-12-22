"""Check the accepted rows and signed amounts before a Purchase Reco export."""

from __future__ import annotations

from collections import Counter
from typing import TYPE_CHECKING

import pandas as pd

from Application.processing.algo.v2.prologue import (
    PROLOGUE_EXCLUDED_PREFIX,
    PROLOGUE_NOTE_COLUMN,
    PROLOGUE_SOURCE_ROWS_COLUMN,
    RECO_ROW_ID_COLUMN,
)
from Application.processing.algo.v2.prologue_tax_basis import TAX_BASIS_AUTHORITATIVE_COLUMN
from Application.processing.algo.v2.records import ReconcileResult

from .full_reco_rows import build_summary, sum_column
from .workbook_payload_model import PurchaseRecoWorkbookPayload

if TYPE_CHECKING:
    from .amendment_matching import AmendmentMatchingRows

_TAX_COLUMNS = ("IGST", "CGST", "SGST", "Cess")


def books_source_members(frame: pd.DataFrame) -> Counter[int]:
    return Counter(member for group in frame[PROLOGUE_SOURCE_ROWS_COLUMN] for member in group)


def validate_two_b_coverage(source_count: int, projected: AmendmentMatchingRows) -> None:
    groups = (*projected.match_source_members, *projected.held_source_members)
    members = Counter(member for group in groups for member in group)
    held_count = sum(row.get("Values") == "Review required" for row in projected.amendment_audit_rows)
    if (
        members != Counter(range(source_count))
        or len(projected.match_source_members) != len(projected.match_rows)
        or len(projected.held_source_members) != held_count
    ):
        raise RuntimeError("GSTR-2B source coverage is inconsistent after grouping and amendments.")


def validate_purchase_workbook(
    result: ReconcileResult,
    payload: PurchaseRecoWorkbookPayload,
    books: pd.DataFrame,
    two_b: pd.DataFrame,
) -> None:
    matched_books = []
    matched_two_b = []
    for pair in result.matched_pairs:
        detail = pair.dataset_matches.get("gstr2b")
        if detail is None or pair.anchor_row_id != pair.anchor_row.row_id or detail.row_id != detail.row.row_id:
            raise RuntimeError("A reconciliation pair has inconsistent source identification.")
        matched_books.append(pair.anchor_row_id)
        matched_two_b.append(detail.row_id)

    full = payload.full_reco
    expected_rows = len(result.matched_pairs)
    for dataset, prefix, source, exported, matched in (
        ("books", "Books", books, payload.books, matched_books),
        ("gstr2b", "2B", two_b, payload.two_b_conso, matched_two_b),
    ):
        included = source.loc[~source[PROLOGUE_NOTE_COLUMN].fillna("").str.startswith(PROLOGUE_EXCLUDED_PREFIX)]
        unmatched = [item.row_id for item in result.unmatched.get(dataset, ())]
        expected_rows += len(unmatched)
        ids = list(included[RECO_ROW_ID_COLUMN])
        if len(ids) != len(set(ids)) or Counter(matched + unmatched) != Counter(ids):
            raise RuntimeError("A reconciliation row was duplicated, lost, or consumed despite exclusion.")
        if len(exported) != len(source) or _tax_totals(exported) != _tax_totals(source):
            raise RuntimeError("The workbook source sheet does not conserve accepted tax amounts.")
        _validate_full_tax(full, included, prefix)

    if len(full) != expected_rows:
        raise RuntimeError("The full reconciliation row count does not agree with the matching result.")
    _validate_summary(full, payload.summary_status, payload.counts_by_status, "Status")
    _validate_summary(full, payload.summary_tier, payload.counts_by_algo_tier, "ALGO TIER")


def _tax_totals(frame: pd.DataFrame) -> tuple[float, ...]:
    return (*(sum_column(frame, column) for column in _TAX_COLUMNS), _effective_tax_total(frame))


def _effective_tax_total(frame: pd.DataFrame) -> float:
    heads = frame.reindex(columns=list(_TAX_COLUMNS)).apply(pd.to_numeric, errors="coerce").sum(axis=1)
    if TAX_BASIS_AUTHORITATIVE_COLUMN in frame:
        authority = pd.to_numeric(frame[TAX_BASIS_AUTHORITATIVE_COLUMN], errors="coerce")
        heads = authority.fillna(heads)
    return round(float(heads.sum()), 2)


def _validate_full_tax(full: pd.DataFrame, included: pd.DataFrame, prefix: str) -> None:
    amounts = tuple(sum_column(full, f"{prefix} {column}") for column in _TAX_COLUMNS)
    total_column = f"{prefix} Total Tax"
    full_total = sum_column(full, total_column) if total_column in full else round(sum(amounts), 2)
    if (*amounts, full_total) != _tax_totals(included):
        raise RuntimeError("The full reconciliation does not conserve effective signed tax.")


def _validate_summary(full: pd.DataFrame, summary: pd.DataFrame, counts: dict[str, int], group: str) -> None:
    expected = dict(Counter(full[group]))
    expected_summary = build_summary(full, group, tuple(summary[group]))
    if (
        {label: count for label, count in counts.items() if count} != expected
        or sum(summary["Count"]) != len(full)
        or not summary.equals(expected_summary)
    ):
        raise RuntimeError("The reconciliation summary does not agree with the full reconciliation.")
