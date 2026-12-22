"""Approved supplier-name to GSTIN cleanup before Purchase-vs-2B reconciliation."""
from __future__ import annotations

from collections.abc import Iterable, Mapping
from hashlib import sha256

import pandas as pd

from Application.business_rules.gstin_validation import validate_supplier_gstin
from Application.processing.algo.v2.prologue import PROLOGUE_NOTE_COLUMN, PROLOGUE_SOURCE_ROW_COLUMN
from Application.processing.algo.v2.prologue_models import (
    APPROVED_SUPPLIER_GSTIN, MATCHING_SUPPLIER_GSTIN, SUPPLIER_GSTIN_INTERNAL_COLUMNS, UNRESOLVED_SUPPLIER_GSTIN,
)
from Application.processing.algo.v2.scoring_signals import name_ratio, normalize_supplier_name

# TODO(supplier-name matching): ``token_set_ratio`` can over-score a match when
# the names share only a generic business word. For example, "SHARP
# ENTERPRISES" and "Micosoft ENTERPRISES" above score 90% because of "ENTERPRISES".
# When this rule is finalised, exclude generic/legal suffixes from the GSTIN
# mapping score (known examples: ENTERPRISES, TRADERS, AGENCIES, PVT, PRIVATE, LTD) and
# require meaningful common name tokens. Do not turn this list into matching
# behaviour until the rule and its regression cases are approved.
SUPPLIER_GSTIN_NAME_MATCH_THRESHOLD = 0.90
_MAPPING_NOTE = "Supplier GSTIN filled from approved GSTR-2B supplier-name mapping"


def supplier_gstin_issue(gstin: str) -> str:
    if not gstin:
        return ""
    result = validate_supplier_gstin(gstin)
    if result.is_valid:
        return ""
    code = result.issues[0].code
    return {"INVALID_LENGTH": "Invalid GSTIN length", "CHECKSUM_MISMATCH": "Invalid GSTIN checksum"}.get(
        code, "Invalid GSTIN format",
    )


def supplier_gstin_issues(values: Iterable[str]) -> dict[str, str]:
    return {value: supplier_gstin_issue(value) for value in set(values)}


def stamp_matching_supplier_gstin(working: pd.DataFrame) -> None:
    raw = working["Supplier GSTIN"].map(_text).str.upper()
    issues = raw.map(supplier_gstin_issues(raw))
    approved = working.get(APPROVED_SUPPLIER_GSTIN, pd.Series("", index=working.index)).fillna("")
    working[MATCHING_SUPPLIER_GSTIN] = raw.where(issues.eq(""), approved)
    working[UNRESOLVED_SUPPLIER_GSTIN] = issues.ne("") & approved.eq("")
    invalid = issues.ne("")
    corrections = approved.where(approved.eq(""), "; Approved matching GSTIN: " + approved)
    notes = working[PROLOGUE_NOTE_COLUMN].fillna("").astype(str)
    # Keep exclusions at the beginning of the note for dataset filtering.
    prefix = notes.where(notes.eq(""), notes + "; ")
    working.loc[invalid, PROLOGUE_NOTE_COLUMN] = (prefix + issues + corrections).loc[invalid]


def invalid_supplier_group_key(name: str, gstin: str) -> str:
    return "invalid:" + sha256(f"{name}\0{gstin}".encode()).hexdigest()


def collect_supplier_gstin_mapping_rows(
    purchase_df: pd.DataFrame,
    two_b_rows: Iterable[Mapping[str, object]] | None,
    *,
    tally_source: bool = False,
) -> list[dict[str, object]]:
    """Return compact, deterministic supplier candidates; never invoice-level candidates.

    This intentionally only reduces to unique suppliers. Chunked processing or more
    advanced optimization for very large supplier tables is deferred.
    """
    books = _books_supplier_groups(purchase_df, tally_source=tally_source)
    portal = _unique_portal_suppliers(two_b_rows)
    if not books or not portal:
        return []

    rows: list[dict[str, object]] = []
    for books_key, groups in sorted(books.items()):
        books_name = min((group["books_supplier_name"] for group in groups.values()), key=lambda value: (value.casefold(), value))
        by_gstin: dict[str, tuple[float, str, str]] = {}
        for portal_key, portal_name, gstin in portal:
            similarity = name_ratio(books_name, portal_name, normalized_a=books_key, normalized_b=portal_key)
            if similarity < SUPPLIER_GSTIN_NAME_MATCH_THRESHOLD:
                continue
            candidate = (similarity, portal_key, portal_name)
            current = by_gstin.get(gstin)
            if current is None or _candidate_sort_key(candidate, gstin) < _candidate_sort_key(current, gstin):
                by_gstin[gstin] = candidate
        candidates = [
            {
                "supplier_name": name,
                "gstin": gstin,
                "similarity": round(similarity * 100, 2),
            }
            for gstin, (similarity, portal_key, name) in sorted(
                by_gstin.items(), key=lambda item: _candidate_sort_key(item[1], item[0])
            )
        ]
        if candidates:
            for key, group in sorted(groups.items()):
                rows.append({
                    "row_id": key,
                    "books_supplier_key": key,
                    **group,
                    "candidates": candidates,
                    "ambiguous": len(candidates) > 1,
                    "default_selected": len(candidates) == 1 and not group.get("gstin_issue"),
                })
    return rows


def default_supplier_gstin_approvals(rows: Iterable[Mapping[str, object]]) -> dict[str, str]:
    """Return explicit default approvals for the unambiguous review rows only."""
    approvals: dict[str, str] = {}
    for row in rows:
        candidates = list(row.get("candidates") or [])
        key = str(row.get("books_supplier_key") or "").strip()
        if key and len(candidates) == 1 and row.get("default_selected", True):
            gstin = str(dict(candidates[0]).get("gstin") or "").strip().upper()
            if gstin:
                approvals[key] = gstin
    return approvals


def apply_approved_supplier_gstin_mappings(
    purchase_df: pd.DataFrame,
    two_b_rows: Iterable[Mapping[str, object]] | None,
    approvals: Mapping[str, object] | None,
) -> tuple[pd.DataFrame, dict[str, int]]:
    """Revalidate each approval against its current supplier group and candidates."""
    working = purchase_df.drop(columns=list(SUPPLIER_GSTIN_INTERNAL_COLUMNS), errors="ignore")
    requested = {
        str(key).strip(): str(value).strip().upper()
        for key, value in dict(approvals or {}).items()
        if str(key).strip() and str(value).strip()
    }
    outcome = {"approved_mappings_applied": 0, "books_rows_enriched": 0, "stale_or_invalid_mappings_skipped": 0}
    if not requested:
        return working, outcome
    eligible = {
        str(row["books_supplier_key"]): {str(candidate["gstin"]).upper() for candidate in list(row["candidates"])}
        for row in collect_supplier_gstin_mapping_rows(working, two_b_rows)
    }
    if "Supplier GSTIN" not in working.columns or "Supplier name" not in working.columns:
        outcome["stale_or_invalid_mappings_skipped"] = len(requested)
        return working, outcome
    names = working["Supplier name"].map(_text).map(normalize_supplier_name)
    raw = working["Supplier GSTIN"].map(_text).str.upper()
    issues = raw.map(supplier_gstin_issues(raw))
    keys = pd.Series(
        [_review_key(name, gstin, issue) for name, gstin, issue in zip(names, raw, issues, strict=True)],
        index=working.index,
    )
    if PROLOGUE_NOTE_COLUMN not in working.columns:
        working[PROLOGUE_NOTE_COLUMN] = ""
    for books_key, approved_gstin in requested.items():
        if approved_gstin not in eligible.get(books_key, set()):
            outcome["stale_or_invalid_mappings_skipped"] += 1
            continue
        mask = keys.eq(books_key)
        affected = int(mask.sum())
        if not affected:
            outcome["stale_or_invalid_mappings_skipped"] += 1
            continue
        blank = mask & raw.eq("")
        working.loc[blank, "Supplier GSTIN"] = approved_gstin
        working.loc[blank, PROLOGUE_NOTE_COLUMN] = working.loc[blank, PROLOGUE_NOTE_COLUMN].map(_append_note)
        if (mask & ~blank).any():
            if APPROVED_SUPPLIER_GSTIN not in working:
                working[APPROVED_SUPPLIER_GSTIN] = ""
            working.loc[mask & ~blank, APPROVED_SUPPLIER_GSTIN] = approved_gstin
        outcome["approved_mappings_applied"] += 1
        outcome["books_rows_enriched"] += int(blank.sum())
    return working, outcome


def _review_key(name: str, gstin: str, issue: str) -> str:
    if not name:
        return ""
    if issue:
        return invalid_supplier_group_key(name, gstin)
    return name if not gstin else ""


def _books_supplier_groups(purchase_df: pd.DataFrame, *, tally_source: bool) -> dict[str, dict[str, dict[str, object]]]:
    if not {"Supplier GSTIN", "Supplier name"}.issubset(purchase_df.columns):
        return {}
    groups: dict[str, dict[str, dict[str, object]]] = {}
    raw = purchase_df["Supplier GSTIN"].map(_text).str.upper()
    issues = supplier_gstin_issues(raw)
    source_rows = purchase_df.get(PROLOGUE_SOURCE_ROW_COLUMN, range(2, len(purchase_df) + 2))
    document_types = purchase_df.get("Document type", pd.Series("", index=purchase_df.index))
    for name, gstin, source_row, document_type in zip(purchase_df["Supplier name"], raw, source_rows, document_types, strict=True):
        display = _text(name)
        books_key = normalize_supplier_name(display)
        issue = issues[gstin]
        key = _review_key(books_key, gstin, issue)
        if not key:
            continue
        row = groups.setdefault(books_key, {}).setdefault(key, {"books_supplier_name": display})
        row["books_supplier_name"] = min(str(row["books_supplier_name"]), display, key=lambda value: (value.casefold(), value))
        if issue:
            row["gstin_issue"] = issue
            row["source_row_count"] = int(row.get("source_row_count", 0)) + 1
            if "source_row" not in row or int(source_row) < row["source_row"]:
                row["source_row"] = int(source_row)
                if tally_source:
                    row["source_type"] = "B2B" if document_type == "B2B" else "Credit/Debit Notes"
    return groups


def _unique_portal_suppliers(two_b_rows: Iterable[Mapping[str, object]] | None) -> list[tuple[str, str, str]]:
    choices: dict[tuple[str, str], str] = {}
    for raw in two_b_rows or []:
        name = _text(raw.get("Supplier name"))
        gstin = _text(raw.get("Supplier GSTIN")).upper()
        key = normalize_supplier_name(name)
        if key and gstin:
            pair = (key, gstin)
            choices[pair] = min(choices.get(pair, name), name, key=lambda value: (value.casefold(), value))
    issues = supplier_gstin_issues(gstin for _, gstin in choices)
    return [(key, name, gstin) for (key, gstin), name in sorted(choices.items()) if not issues[gstin]]


def _candidate_sort_key(candidate: tuple[float, str, str], gstin: str) -> tuple[float, str, str]:
    similarity, portal_key, _ = candidate
    return (-similarity, portal_key, gstin)


def _text(value: object) -> str:
    if value is None or pd.isna(value):
        return ""
    return str(value).strip()


def _append_note(value: object) -> str:
    current = _text(value)
    return _MAPPING_NOTE if not current else f"{current}; {_MAPPING_NOTE}"


__all__ = [
    "SUPPLIER_GSTIN_NAME_MATCH_THRESHOLD",
    "apply_approved_supplier_gstin_mappings",
    "collect_supplier_gstin_mapping_rows",
    "default_supplier_gstin_approvals",
]
