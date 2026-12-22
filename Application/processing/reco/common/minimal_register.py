"""Preparation and deterministic matching helpers for sparse books registers."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from decimal import Decimal, ROUND_HALF_UP
from collections import defaultdict
from typing import Callable, Mapping, Sequence

import pandas as pd

from Application.processing.algo.v2.candidate_safety import CANDIDATE_CHECK_INTERVAL, CandidateBudget
from Application.processing.algo.v2.normalizer import normalize_invoice_no
from Application.processing.algo.v2.progress import RecoProgressReporter
from Application.processing.algo.v2.prologue import (
    PROLOGUE_NOTE_COLUMN,
    PROLOGUE_ROW_ID_COLUMN,
    PROLOGUE_SOURCE_ROW_COLUMN,
    PROLOGUE_SOURCE_ROWS_COLUMN,
)

TOTAL_TAX_TEMPLATE_HEADER = "Total Tax (optional)"
TOTAL_TAX_COLUMN = "Total Tax"
MINIMAL_AMOUNT_COLUMNS = ("Taxable value", TOTAL_TAX_COLUMN, "IGST", "CGST", "SGST", "Cess", "Invoice Value")
DEFAULT_MINIMAL_DATE_TOLERANCE_DAYS = 3
DEFAULT_MINIMAL_AMOUNT_TOLERANCE = 5.0


@dataclass(frozen=True)
class MinimalRegisterProfile:
    label: str
    missing_mandatory_columns: tuple[str, ...]
    available_indicators: tuple[str, ...]
    skipped_source_rows: tuple[int, ...]
    date_available: bool
    minimal_mode_required: bool


def prepare_sparse_register(
    df: pd.DataFrame,
    *,
    label: str,
    required_columns: Sequence[str],
    aliases: Mapping[str, str],
    gstin_column: str,
    name_column: str,
) -> pd.DataFrame:
    working = df.copy()
    working.columns = [str(column).strip() for column in working.columns]
    effective_aliases = {source: target for source, target in aliases.items() if source in working.columns}
    if TOTAL_TAX_TEMPLATE_HEADER in working.columns:
        effective_aliases[TOTAL_TAX_TEMPLATE_HEADER] = TOTAL_TAX_COLUMN
    working = working.rename(columns=effective_aliases)
    source_columns = set(working.columns)
    missing = tuple(column for column in required_columns if column not in source_columns)
    available = tuple(column for column in ("Invoice number", "Invoice Date", *MINIMAL_AMOUNT_COLUMNS) if column in source_columns)

    defaults: dict[str, object] = {
        gstin_column: "",
        name_column: "",
        "Invoice number": "",
        "Invoice Date": None,
        "Document type": "",
        "Taxable value": None,
        "IGST": None,
        "CGST": None,
        "SGST": None,
        "Cess": None,
        "Invoice Value": None,
        TOTAL_TAX_COLUMN: None,
        "Books S.No.": "",
        PROLOGUE_NOTE_COLUMN: "",
    }
    for column, default in defaults.items():
        if column not in working.columns:
            working[column] = default

    for column in (gstin_column, name_column, "Invoice number", "Document type", "Books S.No.", PROLOGUE_NOTE_COLUMN):
        working[column] = working[column].fillna("").astype(str).str.strip()
    working[gstin_column] = working[gstin_column].str.upper()
    working["Invoice Date"] = pd.to_datetime(working["Invoice Date"], errors="coerce", dayfirst=True).dt.date

    for column in MINIMAL_AMOUNT_COLUMNS:
        supplied_column = column in source_columns
        raw = working[column]
        working[f"_minimal_has_{_key(column)}"] = supplied_column & raw.notna() & raw.astype(str).str.strip().ne("")
        working[column] = pd.to_numeric(raw)

    tax_head_flags = [working[f"_minimal_has_{_key(column)}"] for column in ("IGST", "CGST", "SGST", "Cess")]
    derived_tax_mask = ~working[f"_minimal_has_{_key(TOTAL_TAX_COLUMN)}"] & pd.concat(tax_head_flags, axis=1).any(axis=1)
    tax_head_total = working[["IGST", "CGST", "SGST", "Cess"]].fillna(0.0).sum(axis=1)
    working.loc[derived_tax_mask, TOTAL_TAX_COLUMN] = tax_head_total.loc[derived_tax_mask]
    working.loc[derived_tax_mask, f"_minimal_has_{_key(TOTAL_TAX_COLUMN)}"] = True

    for column in MINIMAL_AMOUNT_COLUMNS:
        working[column] = working[column].apply(_round_optional)

    has_amount = pd.concat(
        [working[f"_minimal_has_{_key(column)}"] for column in MINIMAL_AMOUNT_COLUMNS],
        axis=1,
    ).any(axis=1)
    skipped_rows = tuple(int(index) + 2 for index in working.index[~has_amount])
    working = working.loc[has_amount].copy().reset_index(drop=True)
    working[PROLOGUE_ROW_ID_COLUMN] = range(1, len(working) + 1)
    if PROLOGUE_SOURCE_ROW_COLUMN not in working:
        working[PROLOGUE_SOURCE_ROW_COLUMN] = [int(index) + 2 for index in working.index]
    working[PROLOGUE_SOURCE_ROWS_COLUMN] = working[PROLOGUE_SOURCE_ROW_COLUMN].map(lambda value: (int(value),))
    working.attrs["minimal_register_profile"] = MinimalRegisterProfile(
        label=label,
        missing_mandatory_columns=missing,
        available_indicators=available,
        skipped_source_rows=skipped_rows,
        date_available="Invoice Date" in source_columns,
        minimal_mode_required=bool(missing),
    )
    return working


def get_minimal_profile(df: pd.DataFrame) -> MinimalRegisterProfile | None:
    profile = df.attrs.get("minimal_register_profile")
    return profile if isinstance(profile, MinimalRegisterProfile) else None


def build_minimal_review_state(df: pd.DataFrame) -> dict[str, object]:
    profile = get_minimal_profile(df)
    if profile is None or not profile.minimal_mode_required:
        return {}
    tolerances = {
        _key(column): DEFAULT_MINIMAL_AMOUNT_TOLERANCE
        for column in MINIMAL_AMOUNT_COLUMNS
        if f"_minimal_has_{_key(column)}" in df.columns and bool(df[f"_minimal_has_{_key(column)}"].any())
    }
    return {
        "minimal_matching_required": True,
        "minimal_matching_enabled": False,
        "minimal_missing_columns": list(profile.missing_mandatory_columns),
        "minimal_available_indicators": list(profile.available_indicators),
        "minimal_date_missing": not profile.date_available,
        "minimal_skipped_source_rows": list(profile.skipped_source_rows),
        "minimal_date_tolerance_days": DEFAULT_MINIMAL_DATE_TOLERANCE_DAYS,
        "minimal_amount_tolerances": tolerances,
        "minimal_candidate_strategy": "automatic",
        "minimal_manual_pairs": {},
    }


def minimal_candidate_pairs(
    books_df: pd.DataFrame,
    portal_df: pd.DataFrame,
    review_state: Mapping[str, object],
    *,
    progress_callback: Callable[[str], None] | None = None,
    candidate_budget: CandidateBudget | None = None,
) -> tuple[list[tuple[int, int, str]], list[dict[str, object]]]:
    date_tolerance = max(0, int(review_state.get("minimal_date_tolerance_days", DEFAULT_MINIMAL_DATE_TOLERANCE_DAYS) or 0))
    amount_tolerances = dict(review_state.get("minimal_amount_tolerances") or {})
    strategy = str(review_state.get("minimal_candidate_strategy") or "automatic")
    manual_pairs = {int(key): int(value) for key, value in dict(review_state.get("minimal_manual_pairs") or {}).items()}
    used_portal: set[int] = set()
    matches: list[tuple[int, int, str]] = []
    ambiguous: list[dict[str, object]] = []
    progress = RecoProgressReporter(progress_callback) if progress_callback else None
    if progress:
        progress.start_minimal_matching(anchor_rows=len(books_df), satellite_rows=len(portal_df))
    books_rows = books_df.to_dict("index")
    portal_rows = portal_df.to_dict("index")
    books_invoice_norm = {
        index: _normalized_invoice(row.get("Invoice number"))
        for index, row in books_rows.items()
    }
    portal_invoice_norm = {
        index: _normalized_invoice(row.get("Invoice number"))
        for index, row in portal_rows.items()
    }
    portal_by_invoice: dict[str, list[int]] = defaultdict(list)
    blank_portal_indices: list[int] = []
    for index in portal_rows:
        normalized = portal_invoice_norm[index]
        if normalized:
            portal_by_invoice[normalized].append(int(index))
        else:
            blank_portal_indices.append(int(index))

    checked = 0
    for books_index, books_row in books_rows.items():
        normalized = books_invoice_norm[books_index]
        if candidate_budget:
            candidate_budget.reserve(
                len(portal_by_invoice.get(normalized, ())) + len(blank_portal_indices) if normalized else len(portal_rows)
            )
        candidate_indices = (
            [*portal_by_invoice.get(normalized, ()), *blank_portal_indices]
            if normalized
            else _indicator_candidate_indices(books_row, portal_df, date_tolerance, amount_tolerances)
        )
        candidates: list[tuple[float, int, bool]] = []
        for portal_index in candidate_indices:
            checked += 1
            if candidate_budget and checked % CANDIDATE_CHECK_INTERVAL == 0:
                candidate_budget.checkpoint()
            portal_row = portal_rows[portal_index]
            evaluation = _evaluate_candidate(
                books_row,
                portal_row,
                date_tolerance,
                amount_tolerances,
                book_invoice_norm=normalized,
                portal_invoice_norm=portal_invoice_norm[portal_index],
            )
            if evaluation is not None:
                candidates.append((evaluation[0], int(portal_index), evaluation[1]))
        candidates.sort(key=lambda item: (item[0], item[1]))
        source_row = int(books_row.get(PROLOGUE_SOURCE_ROW_COLUMN) or books_index + 2)
        if strategy == "manual" and source_row in manual_pairs:
            selected = manual_pairs[source_row]
            if any(candidate[1] == selected for candidate in candidates) and selected not in used_portal:
                exact = next(candidate[2] for candidate in candidates if candidate[1] == selected)
                matches.append((int(books_index), selected, "Exact" if exact else "Strong"))
                used_portal.add(selected)
                if progress:
                    progress.minimal_anchor_completed(match_count=len(matches), candidate_count=len(candidate_indices))
                continue
        available = [candidate for candidate in candidates if candidate[1] not in used_portal]
        if not available:
            if progress:
                progress.minimal_anchor_completed(match_count=len(matches), candidate_count=len(candidate_indices))
            continue
        best_score = available[0][0]
        tied = [candidate for candidate in available if candidate[0] == best_score]
        if len(tied) == 1 and strategy == "automatic":
            _, portal_index, exact = tied[0]
            matches.append((int(books_index), portal_index, "Exact" if exact else "Strong"))
            used_portal.add(portal_index)
            if progress:
                progress.minimal_anchor_completed(match_count=len(matches), candidate_count=len(candidate_indices))
            continue
        ambiguous.append({
            "source_row": source_row,
            "invoice_number": str(books_row.get("Invoice number") or ""),
            "invoice_date": _date_text(books_row.get("Invoice Date")),
            "candidates": [
                {
                    "portal_index": portal_index,
                    "invoice_number": str(portal_df.loc[portal_index].get("Invoice number") or ""),
                    "invoice_date": _date_text(portal_df.loc[portal_index].get("Invoice Date")),
                    "invoice_value": _optional_number(portal_df.loc[portal_index].get("Invoice Value")),
                    "taxable_value": _optional_number(portal_df.loc[portal_index].get("Taxable value")),
                    "total_tax": _portal_total_tax(portal_df.loc[portal_index]),
                }
                for _, portal_index, _ in tied
            ],
        })
        if progress:
            progress.minimal_anchor_completed(match_count=len(matches), candidate_count=len(candidate_indices))
    if progress:
        progress.finish_minimal_matching()
    return matches, ambiguous


def _evaluate_candidate(
    books_row: Mapping[str, object],
    portal_row: Mapping[str, object],
    date_tolerance: int,
    amount_tolerances: Mapping[str, object],
    *,
    book_invoice_norm: str | None = None,
    portal_invoice_norm: str | None = None,
) -> tuple[float, bool] | None:
    left = book_invoice_norm if book_invoice_norm is not None else _normalized_invoice(books_row.get("Invoice number"))
    right = portal_invoice_norm if portal_invoice_norm is not None else _normalized_invoice(portal_row.get("Invoice number"))
    if left and right and left != right:
        return None
    gaps: list[float] = []
    exact = True
    book_date = books_row.get("Invoice Date")
    portal_date = portal_row.get("Invoice Date")
    if isinstance(book_date, date):
        if not isinstance(portal_date, date):
            return None
        gap = abs((book_date - portal_date).days)
        if gap > date_tolerance:
            return None
        gaps.append(float(gap))
        exact = exact and gap == 0
    doc_type = str(portal_row.get("Document type") or portal_row.get("source") or "").upper()
    use_absolute = "CDN" in doc_type or "CREDIT" in doc_type or "DEBIT" in doc_type
    for column in MINIMAL_AMOUNT_COLUMNS:
        if not bool(books_row.get(f"_minimal_has_{_key(column)}", False)):
            continue
        left_value = books_row.get(column)
        right_value = _portal_total_tax(portal_row) if column == TOTAL_TAX_COLUMN else portal_row.get(column)
        if pd.isna(left_value) or pd.isna(right_value):
            return None
        left_number, right_number = float(left_value), float(right_value)
        if use_absolute:
            left_number, right_number = abs(left_number), abs(right_number)
        gap = abs(left_number - right_number)
        tolerance = max(0.0, float(amount_tolerances.get(_key(column), DEFAULT_MINIMAL_AMOUNT_TOLERANCE) or 0.0))
        if gap > tolerance:
            return None
        gaps.append(gap / max(tolerance, 1.0))
        exact = exact and gap == 0.0
    return (round(sum(gaps), 8), exact)


def _portal_total_tax(row: Mapping[str, object]) -> float:
    supplied = row.get(TOTAL_TAX_COLUMN)
    head_total = round(sum(float(row.get(column) or 0.0) for column in ("IGST", "CGST", "SGST", "Cess")), 2)
    if supplied is not None and not pd.isna(supplied) and (float(supplied) != 0.0 or head_total == 0.0):
        return float(supplied)
    return head_total


def _round_optional(value: object) -> float | None:
    if value is None or pd.isna(value):
        return None
    return float(Decimal(str(value)).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP))


def _optional_number(value: object) -> float | None:
    return None if value is None or pd.isna(value) else float(value)


def _date_text(value: object) -> str:
    return value.strftime("%d-%m-%Y") if isinstance(value, date) else ""


def _key(column: str) -> str:
    return column.lower().replace(" ", "_")


def _normalized_invoice(value: object) -> str:
    return "" if pd.isna(value) else normalize_invoice_no(value)[0]


def _indicator_candidate_indices(
    books_row: Mapping[str, object],
    portal_df: pd.DataFrame,
    date_tolerance: int,
    amount_tolerances: Mapping[str, object],
) -> list[int]:
    """Vector-filter invoice-less rows without changing candidate eligibility."""
    if portal_df.empty:
        return []
    mask = pd.Series(True, index=portal_df.index, dtype=bool)
    book_date = books_row.get("Invoice Date")
    if isinstance(book_date, date):
        portal_dates = pd.to_datetime(portal_df.get("Invoice Date"), errors="coerce")
        mask &= portal_dates.notna() & portal_dates.sub(pd.Timestamp(book_date)).dt.days.abs().le(date_tolerance)

    sources = portal_df.get("source", pd.Series("", index=portal_df.index)).fillna("").astype(str)
    doc_types = portal_df.get("Document type", sources).fillna("").astype(str)
    doc_types = doc_types.where(doc_types.str.strip().ne(""), sources).str.upper()
    use_absolute = doc_types.str.contains("CDN|CREDIT|DEBIT", regex=True)
    for column in MINIMAL_AMOUNT_COLUMNS:
        if not bool(books_row.get(f"_minimal_has_{_key(column)}", False)):
            continue
        left_value = books_row.get(column)
        if left_value is None or pd.isna(left_value):
            return []
        if column == TOTAL_TAX_COLUMN:
            supplied = pd.to_numeric(portal_df.get(TOTAL_TAX_COLUMN, pd.Series(index=portal_df.index, dtype=float)), errors="coerce")
            head_values = pd.DataFrame({
                head: pd.to_numeric(portal_df[head], errors="coerce") if head in portal_df else 0.0
                for head in ("IGST", "CGST", "SGST", "Cess")
            }, index=portal_df.index)
            heads = head_values.sum(axis=1, skipna=False).round(2)
            right_values = supplied.where(supplied.notna() & (supplied.ne(0.0) | heads.eq(0.0)), heads)
        else:
            right_values = pd.to_numeric(portal_df.get(column, pd.Series(index=portal_df.index, dtype=float)), errors="coerce")
        left_number = float(left_value)
        comparable_left = pd.Series(left_number, index=portal_df.index).where(~use_absolute, abs(left_number))
        comparable_right = right_values.where(~use_absolute, right_values.abs())
        tolerance = max(0.0, float(amount_tolerances.get(_key(column), DEFAULT_MINIMAL_AMOUNT_TOLERANCE) or 0.0))
        mask &= right_values.notna() & comparable_left.sub(comparable_right).abs().le(tolerance)
    return [int(index) for index in portal_df.index[mask]]
