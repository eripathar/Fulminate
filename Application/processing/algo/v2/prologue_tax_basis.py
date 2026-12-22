"""Total-tax validation and selection helpers for reconciliation imports.

This module owns tax-basis state.  Generic prologue review helpers must not
import it; workflow review-state builders orchestrate both concerns.
"""
from __future__ import annotations

from decimal import Decimal, ROUND_HALF_UP
from typing import Sequence

import pandas as pd

TAX_BASIS_ROW_ID = "_prologue_row_id"
TAX_BASIS_NOTE_COLUMN = "Prologue Note"
TAX_BASIS_TYPE_COLUMN = "_tax_basis_type"
TAX_BASIS_SUM_COLUMN = "_tax_head_sum"
TAX_BASIS_VARIANCE_COLUMN = "_tax_basis_variance"
TAX_BASIS_AUTHORITATIVE_COLUMN = "_authoritative_total_tax"
TAX_BASIS_TOTAL_ONLY_COLUMN = "_tax_total_only"
TAX_HEADS_ALL_BLANK_COLUMN = "_tax_heads_all_blank"
TAX_TOLERANCE = 2.0
_HEADS = ("IGST", "CGST", "SGST", "Cess")


def round2(value: object) -> float:
    try:
        if value is None or bool(pd.isna(value)):
            return 0.0
        return float(Decimal(str(value).strip()).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP))
    except Exception:
        return 0.0


def mark_tax_head_blank_rows(df: pd.DataFrame) -> pd.DataFrame:
    """Record whether a row arrived without a tax-head breakup before coercion."""
    working = df.copy()
    available = [column for column in _HEADS if column in working.columns]
    if not available:
        working[TAX_HEADS_ALL_BLANK_COLUMN] = True
        return working
    working[TAX_HEADS_ALL_BLANK_COLUMN] = working[available].apply(
        lambda row: all(_blank(value) for value in row), axis=1
    )
    return working


def annotate_tax_basis(
    df: pd.DataFrame,
    *,
    notes_column: str = TAX_BASIS_NOTE_COLUMN,
    zero_tax_heads_are_absent: bool = False,
) -> pd.DataFrame:
    """Classify rows without requiring user input or changing tax heads."""
    working = df.copy()
    if "Total Tax" not in working.columns:
        working["Total Tax"] = 0.0
    if TAX_HEADS_ALL_BLANK_COLUMN not in working.columns:
        working = mark_tax_head_blank_rows(working)
    head_sum = sum((working.get(column, pd.Series(0.0, index=working.index)).apply(round2) for column in _HEADS), start=pd.Series(0.0, index=working.index)).apply(round2)
    total = working["Total Tax"].apply(round2)
    all_blank = working[TAX_HEADS_ALL_BLANK_COLUMN].fillna(False).astype(bool)
    supplied = total.ne(0.0)
    heads_unavailable = all_blank | (head_sum.eq(0.0) if zero_tax_heads_are_absent else False)
    total_only = supplied & heads_unavailable
    variance = (total - head_sum).apply(round2)
    types = pd.Series("tax_heads", index=working.index, dtype="object")
    types.loc[total_only] = "total_tax_only"
    within = supplied & ~total_only & variance.abs().le(TAX_TOLERANCE)
    types.loc[within] = "within_tolerance_heads"
    conflicts = supplied & ~total_only & variance.abs().gt(TAX_TOLERANCE)
    types.loc[conflicts] = "conflict"
    working[TAX_BASIS_SUM_COLUMN] = head_sum
    working[TAX_BASIS_VARIANCE_COLUMN] = variance
    working[TAX_BASIS_TYPE_COLUMN] = types
    working[TAX_BASIS_TOTAL_ONLY_COLUMN] = total_only
    working[TAX_BASIS_AUTHORITATIVE_COLUMN] = pd.NA
    working.loc[total_only, TAX_BASIS_AUTHORITATIVE_COLUMN] = total.loc[total_only]
    if notes_column in working.columns:
        _append_notes(working, total_only, "Tax basis: Total Tax used because tax heads are absent")
        _append_notes(working, within & variance.ne(0.0), "Tax basis: tax heads used; Total Tax is within ₹2 tolerance")
    return working


def collect_tax_basis_rows(df: pd.DataFrame) -> list[dict[str, object]]:
    if TAX_BASIS_TYPE_COLUMN not in df.columns:
        return []
    rows: list[dict[str, object]] = []
    for _, row in df[df[TAX_BASIS_TYPE_COLUMN].eq("conflict")].iterrows():
        rows.append({
            "row_id": int(row.get(TAX_BASIS_ROW_ID) or 0),
            "source_row": int(row.get("_prologue_source_row") or 0),
            "invoice_number": str(row.get("Invoice number") or "").strip(),
            "invoice_date": row.get("Invoice Date").strftime("%d-%m-%Y") if hasattr(row.get("Invoice Date"), "strftime") else "",
            "party": str(row.get("Supplier name") or row.get("Recipient name") or "").strip(),
            "document_type": str(row.get("Document type") or "").strip(),
            "taxable_value": round2(row.get("Taxable value")),
            "total_tax": round2(row.get("Total Tax")),
            "tax_head_sum": round2(row.get(TAX_BASIS_SUM_COLUMN)),
            "variance": round2(row.get(TAX_BASIS_VARIANCE_COLUMN)),
            "selected_basis": "",
        })
    return rows


def tax_basis_resolved(df: pd.DataFrame, selections: dict[str, object] | None = None) -> bool:
    conflicts = collect_tax_basis_rows(df)
    selected = {str(key): str(value).strip().lower() for key, value in dict(selections or {}).items()}
    default = selected.get("__default__", "")
    return all(selected.get(str(row["row_id"]), default) in {"tax_heads", "total_tax"} for row in conflicts)


def apply_tax_basis_selections(
    df: pd.DataFrame,
    selections: dict[str, object] | None,
    *,
    notes_column: str = TAX_BASIS_NOTE_COLUMN,
    zero_tax_heads_are_absent: bool = False,
) -> pd.DataFrame:
    working = annotate_tax_basis(
        df,
        notes_column=notes_column,
        zero_tax_heads_are_absent=zero_tax_heads_are_absent,
    )
    selected = {str(key): str(value).strip().lower() for key, value in dict(selections or {}).items()}
    default = selected.get("__default__", "")
    for index, row in working[working[TAX_BASIS_TYPE_COLUMN].eq("conflict")].iterrows():
        basis = selected.get(str(int(row.get(TAX_BASIS_ROW_ID) or 0)), default)
        if basis == "total_tax":
            working.at[index, TAX_BASIS_TYPE_COLUMN] = "conflict_total_tax"
            working.at[index, TAX_BASIS_AUTHORITATIVE_COLUMN] = round2(row.get("Total Tax"))
            _append_notes(working, working.index == index, "Tax basis: Total Tax selected after conflict review")
            continue
        if basis != "tax_heads":
            continue
        working.at[index, TAX_BASIS_TYPE_COLUMN] = "conflict_tax_heads"
        _append_notes(working, working.index == index, "Tax basis: tax heads confirmed after conflict review")
    return working


def should_show_total_tax_columns(df: pd.DataFrame) -> bool:
    if TAX_BASIS_TOTAL_ONLY_COLUMN in df.columns and df[TAX_BASIS_TOTAL_ONLY_COLUMN].fillna(False).astype(bool).any():
        return True
    return TAX_BASIS_TYPE_COLUMN in df.columns and df[TAX_BASIS_TYPE_COLUMN].astype(str).eq("conflict_total_tax").any()


def effective_total_tax(row: object) -> float | None:
    if not isinstance(row, (dict, pd.Series)):
        return None
    value = row.get(TAX_BASIS_AUTHORITATIVE_COLUMN)
    if _blank(value):
        return None
    return round2(value)


def _append_notes(df: pd.DataFrame, mask: object, note: str) -> None:
    if TAX_BASIS_NOTE_COLUMN not in df.columns:
        return
    selected = pd.Series(mask, index=df.index) if not isinstance(mask, pd.Series) else mask
    df.loc[selected, TAX_BASIS_NOTE_COLUMN] = df.loc[selected, TAX_BASIS_NOTE_COLUMN].apply(
        lambda current: _join_note_once(current, note)
    )


def _join_note_once(current: object, note: str) -> str:
    text = "" if _blank(current) else str(current).strip()
    if note in {part.strip() for part in text.split(";")}:
        return text
    return f"{text}; {note}".strip("; ") if text else note


def _blank(value: object) -> bool:
    try:
        return value is None or bool(pd.isna(value)) or str(value).strip() == ""
    except Exception:
        return value is None


__all__ = [
    "TAX_BASIS_AUTHORITATIVE_COLUMN", "TAX_BASIS_SUM_COLUMN", "TAX_TOLERANCE",
    "TAX_BASIS_TOTAL_ONLY_COLUMN", "TAX_BASIS_TYPE_COLUMN", "TAX_BASIS_VARIANCE_COLUMN",
    "annotate_tax_basis", "apply_tax_basis_selections", "collect_tax_basis_rows", "effective_total_tax",
    "mark_tax_head_blank_rows", "should_show_total_tax_columns", "tax_basis_resolved",
]
