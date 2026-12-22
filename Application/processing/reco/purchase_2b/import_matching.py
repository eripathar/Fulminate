"""Import-of-goods residual matching for Purchase vs GSTR-2B."""

from __future__ import annotations

from dataclasses import dataclass

from Application.processing.algo.v2.candidate_safety import CANDIDATE_CHECK_INTERVAL, CandidateBudget
from Application.processing.algo.v2.cascade_shared import has_positive_invoice_support
from Application.processing.algo.v2.defaults import TIER_EXACT, TIER_MISMATCH, TIER_PROBABLE, TIER_STRONG
from Application.processing.algo.v2.records import MatchScore, RecoConfig, Signal, UnmatchedRow
from Application.processing.algo.v2.progress import RecoProgressReporter
from Application.processing.algo.v2.scorer import INVALID_SUPPLIER_GSTIN_CAP, score_pair

# This is a experimental value and not battle tested. ymmv.
IMPORT_BOOST = 9.0
IMPORT_MATCH_STEP = "pass2_import"
_TAX_MATCH_BANDS = {"exact", "strong", "probable"}


@dataclass(frozen=True)
class ImportMatchCandidate:
    books_row_id: str
    two_b_row_id: str
    score: MatchScore
    status: str
    date_gap_days: int
    taxable_gap: float


def recover_import_matches(
    *,
    books_items: list[UnmatchedRow],
    two_b_items: list[UnmatchedRow],
    books_map: dict[str, dict[str, object]],
    two_b_map: dict[str, dict[str, object]],
    config: RecoConfig,
    progress: RecoProgressReporter | None = None,
) -> list[ImportMatchCandidate]:
    """Pair residual IMPORT and IMPG rows using tax and BOE-date evidence."""
    books = [item for item in books_items if _is_books_import(books_map.get(item.row_id, {}))]
    two_b = [item for item in two_b_items if _is_two_b_import(two_b_map.get(item.row_id, {}))]
    if not books or not two_b:
        return []

    budget = CandidateBudget("Import matching", progress)
    budget.reserve(len(books) * len(two_b))
    candidates: list[ImportMatchCandidate] = []
    checked = 0
    for books_item in books:
        for two_b_item in two_b:
            checked += 1
            if checked % CANDIDATE_CHECK_INTERVAL == 0:
                budget.checkpoint()
            score = _score_import_pair(books_item, two_b_item, config)
            if score is None:
                continue
            date_gap = _date_gap_days(books_item, two_b_item)
            candidates.append(
                ImportMatchCandidate(
                    books_row_id=books_item.row_id,
                    two_b_row_id=two_b_item.row_id,
                    score=score,
                    status=_status_for_score(score, config),
                    date_gap_days=date_gap,
                    taxable_gap=abs(float(books_item.row.taxable_value) - float(two_b_item.row.taxable_value)),
                )
            )

    candidates.sort(
        key=lambda item: (-_tier_rank(item.status), -item.score.total, item.date_gap_days, item.taxable_gap, _row_order(item.books_row_id), _row_order(item.two_b_row_id))
    )
    selected: list[ImportMatchCandidate] = []
    used_books: set[str] = set()
    used_two_b: set[str] = set()
    for candidate in candidates:
        if candidate.books_row_id in used_books or candidate.two_b_row_id in used_two_b:
            continue
        used_books.add(candidate.books_row_id)
        used_two_b.add(candidate.two_b_row_id)
        selected.append(candidate)
    return selected


def import_status_detail(*, date_gap_days: int) -> str:
    return (
        f"Import paired in Pass 2: Import boost +{IMPORT_BOOST:g}; "
        f"BOE date gap {date_gap_days} days; supplier GSTIN and name unavailable; "
        "Books invoice and 2B BOE differ"
    )


def _score_import_pair(books_item: UnmatchedRow, two_b_item: UnmatchedRow, config: RecoConfig) -> MatchScore | None:
    if books_item.row.total_tax <= 0 or two_b_item.row.total_tax <= 0:
        return None
    date_gap = _date_gap_days(books_item, two_b_item)
    if date_gap > config.import_date_tolerance_days:
        return None
    import_config = config.model_copy(
        update={"date_probable_tol_days": max(config.date_exact_tol_days, config.date_strong_tol_days, config.import_date_tolerance_days)}
    )
    score = score_pair(books_item.row, two_b_item.row, import_config)
    if str(score.tax_marker_band or "").strip().lower() not in _TAX_MATCH_BANDS:
        return None
    boost = Signal(name="IMPORT_BOOST", weight=IMPORT_BOOST, detail="IMPG to Books IMPORT")
    total = round(score.total + IMPORT_BOOST, 4)
    boosted = score.model_copy(
        update={
            "total": total,
            "signals": [*score.signals, boost],
            "match_trace": f"{score.match_trace}|IMPORT_BOOST:{IMPORT_BOOST:g}:IMPG to Books IMPORT",
            "match_trace_text": f"{score.match_trace_text}; Import boost +{IMPORT_BOOST:g}",
        }
    )
    return boosted.model_copy(update={"tier": _status_for_score(boosted, config)})


def _status_for_score(score: MatchScore, config: RecoConfig) -> str:
    if "tax_diff_beyond_cutoff" in score.tier_cap_reasons:
        return TIER_MISMATCH
    if score.total < config.probable_score:
        return TIER_MISMATCH
    if score.total >= config.exact_score:
        tier = TIER_EXACT
    elif score.total >= config.strong_score:
        tier = TIER_STRONG
    else:
        tier = TIER_PROBABLE
    if INVALID_SUPPLIER_GSTIN_CAP in score.tier_cap_reasons or score.tax_marker_band == "probable" or not has_positive_invoice_support(score):
        return min((tier, TIER_PROBABLE), key=_tier_rank)
    return tier


def _tier_rank(value: str) -> int:
    return {TIER_MISMATCH: 0, TIER_PROBABLE: 1, TIER_STRONG: 2, TIER_EXACT: 3}.get(value, 0)


def _is_books_import(row: dict[str, object]) -> bool:
    return str(row.get("Document type") or "").strip().upper() == "IMPORT"


def _is_two_b_import(row: dict[str, object]) -> bool:
    return str(row.get("source") or "").strip().upper() == "IMPG"


def _date_gap_days(books_item: UnmatchedRow, two_b_item: UnmatchedRow) -> int:
    books_date = books_item.row.invoice_date
    two_b_date = two_b_item.row.invoice_date
    if books_date is None or two_b_date is None:
        return 10**6
    return abs((books_date - two_b_date).days)


def _row_order(row_id: str) -> int:
    try:
        return int(str(row_id).rsplit(":", 1)[-1])
    except ValueError:
        return 10**9


__all__ = ["IMPORT_BOOST", "IMPORT_MATCH_STEP", "ImportMatchCandidate", "import_status_detail", "recover_import_matches"]
