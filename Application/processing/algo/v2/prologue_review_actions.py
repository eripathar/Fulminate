"""Internal generic prologue review operations.

Tax-basis logic deliberately lives in ``prologue_tax_basis`` and is invoked by
workflow review-state owners after these operations complete.
"""
from __future__ import annotations

from datetime import date
from collections.abc import Mapping
from typing import Sequence

import pandas as pd

from .prologue_review_support import build_aggregation_note, join_notes, merge_notes
from .prologue_models import INVOICE_VALUE_PROVENANCE_COLUMN, TOTAL_TAX_SUPPLIED_COLUMN
from .invoice_controls import validate_invoice_conservation
from .invoice_groups import consolidate_invoice_rows, invoice_date_options, source_row_text
from .normalizer import invoice_identifier_text

PROLOGUE_NOTE_COLUMN = "Prologue Note"
PROLOGUE_ROW_ID_COLUMN = "_prologue_row_id"
PROLOGUE_SOURCE_ROW_COLUMN = "_prologue_source_row"
PROLOGUE_SOURCE_ROWS_COLUMN = "_prologue_source_rows"


def _round2(value: object) -> float:
    try:
        return round(float(value or 0.0), 2)
    except Exception:
        return 0.0


def _text(value: object) -> str:
    try:
        return "" if value is None or bool(pd.isna(value)) else str(value)
    except Exception:
        return "" if value is None else str(value)


def collect_negative_amount_rows(df: pd.DataFrame, *, numeric_columns: Sequence[str]) -> list[dict[str, object]]:
    rows = []
    for _, row in df.iterrows():
        if _text(row.get("Document type")).strip().upper() == "CREDIT NOTE":
            continue
        if not any(_round2(row.get(column)) < 0 for column in numeric_columns if column in row.index):
            continue
        rows.append({"row_id": int(row.get(PROLOGUE_ROW_ID_COLUMN) or 0), "source_row": int(row.get(PROLOGUE_SOURCE_ROW_COLUMN) or 0), "invoice_number": _text(row.get("Invoice number")).strip(), "invoice_date": row.get("Invoice Date").strftime("%d-%m-%Y") if isinstance(row.get("Invoice Date"), date) else "", "party": _text(row.get("Supplier name")).strip(), "gstin": _text(row.get("Supplier GSTIN")).strip(), "document_type": _text(row.get("Document type")).strip(), "selected": True, **{column.lower().replace(" ", "_"): _round2(row.get(column)) for column in numeric_columns}})
    return rows


def collect_document_sign_rows(
    df: pd.DataFrame,
    *,
    numeric_columns: Sequence[str],
    document_types: Sequence[str],
    expected_sign: int,
) -> list[dict[str, object]]:
    """Return note rows whose monetary direction conflicts with their role.

    Callers own the business mapping.  For example, Purchase vs 2B treats a
    purchaser-side debit note as a negative supplier credit note, while a
    future Sales mapping can use its own document types and direction.
    """
    normalized_types = {str(value).strip().upper() for value in document_types}
    comparator = (lambda value: value > 0) if expected_sign < 0 else (lambda value: value < 0)
    rows = []
    for _, row in df.iterrows():
        if _text(row.get("Document type")).strip().upper() not in normalized_types:
            continue
        if not any(comparator(_round2(row.get(column))) for column in numeric_columns if column in row.index):
            continue
        rows.append({"row_id": int(row.get(PROLOGUE_ROW_ID_COLUMN) or 0), "source_row": int(row.get(PROLOGUE_SOURCE_ROW_COLUMN) or 0), "invoice_number": _text(row.get("Invoice number")).strip(), "invoice_date": row.get("Invoice Date").strftime("%d-%m-%Y") if isinstance(row.get("Invoice Date"), date) else "", "party": _text(row.get("Supplier name")).strip(), "gstin": _text(row.get("Supplier GSTIN")).strip(), "document_type": _text(row.get("Document type")).strip(), "selected": True, **{column.lower().replace(" ", "_"): _round2(row.get(column)) for column in numeric_columns}})
    return rows


def collect_missing_invoice_value_rows(df: pd.DataFrame) -> list[dict[str, object]]:
    rows = []
    for _, row in df.loc[_missing_invoice_values(df)].iterrows():
        rows.append({"row_id": int(row.get(PROLOGUE_ROW_ID_COLUMN) or 0), "source_row": int(row.get(PROLOGUE_SOURCE_ROW_COLUMN) or 0), "invoice_number": _text(row.get("Invoice number")).strip(), "invoice_date": row.get("Invoice Date").strftime("%d-%m-%Y") if isinstance(row.get("Invoice Date"), date) else "", "party": _text(row.get("Supplier name")).strip(), "gstin": _text(row.get("Supplier GSTIN")).strip(), "document_type": _text(row.get("Document type")).strip(), "selected": True, "taxable_value": _round2(row.get("Taxable value")), "igst": _round2(row.get("IGST")), "cgst": _round2(row.get("CGST")), "sgst": _round2(row.get("SGST")), "cess": _round2(row.get("Cess")), "invoice_value": _round2(row.get("Invoice Value"))})
    return rows


def _missing_invoice_values(df: pd.DataFrame) -> pd.Series:
    if INVOICE_VALUE_PROVENANCE_COLUMN in df:
        return df[INVOICE_VALUE_PROVENANCE_COLUMN].eq("absent")
    return df.get("Invoice Value", pd.Series(0.0, index=df.index)).apply(_round2).eq(0)


def collect_split_document_groups(df: pd.DataFrame, *, include_invoice_date: bool, notes_column: str = PROLOGUE_NOTE_COLUMN, supplier_group_keys: Mapping[int, str] | None = None) -> list[dict[str, object]]:
    grouped: dict[tuple[object, ...], list[dict[str, object]]] = {}
    for _, row in df.iterrows():
        invoice = invoice_identifier_text(_text(row.get("Invoice number")))
        gstin, name = _text(row.get("Supplier GSTIN")).strip(), _text(row.get("Supplier name")).strip()
        if supplier_group_keys is not None and row[PROLOGUE_ROW_ID_COLUMN] in supplier_group_keys:
            gstin, name = "", supplier_group_keys[row[PROLOGUE_ROW_ID_COLUMN]]
        if not invoice or not (gstin or name):
            continue
        key: tuple[object, ...] = ("gstin" if gstin else "party", gstin or name, invoice)
        if include_invoice_date:
            key += (row.get("Invoice Date"),)
        grouped.setdefault(key, []).append(row.to_dict())
    findings = []
    for key, records in grouped.items():
        if len(records) < 2:
            continue
        group = pd.DataFrame(records).sort_values(PROLOGUE_ROW_ID_COLUMN)
        first = group.iloc[0]
        types = sorted({_text(value).strip().upper() for value in group["Document type"] if _text(value).strip()})
        row_ids = [int(value) for value in group[PROLOGUE_ROW_ID_COLUMN].tolist()]
        date_options = invoice_date_options(group)
        findings.append({"group_key": "|".join(value.isoformat() if hasattr(value, "isoformat") else _text(value).strip() for value in key), "first_row_id": row_ids[0], "title": f"{_text(first.get('Invoice number')).strip()} - {_text(first.get('Supplier name')).strip()}".strip(" -"), "subtitle": f"{len(group.index)} rows", "row_count": len(group.index), "group_basis": "gstin" if key[0] == "gstin" else "party_name", "row_ids": row_ids, "members": [{"row_id": int(row.get(PROLOGUE_ROW_ID_COLUMN) or 0), "source_row": int(row.get(PROLOGUE_SOURCE_ROW_COLUMN) or 0), "invoice_date": row.get("Invoice Date").strftime("%d-%m-%Y") if isinstance(row.get("Invoice Date"), date) else "", "document_type": _text(row.get("Document type")).strip(), "taxable_value": _round2(row.get("Taxable value")), "igst": _round2(row.get("IGST")), "cgst": _round2(row.get("CGST")), "sgst": _round2(row.get("SGST")), "cess": _round2(row.get("Cess")), "invoice_value": _round2(row.get("Invoice Value"))} for _, row in group.iterrows()], "combined": {column: _round2(group[source].sum()) for column, source in {"taxable_value": "Taxable value", "igst": "IGST", "cgst": "CGST", "sgst": "SGST", "cess": "Cess"}.items()} | {"invoice_value": _round2(group["Invoice Value"].sum()) if "Invoice Value" in group else 0.0}, "selected": len(types) <= 1, "blocked": len(types) > 1, "blocked_reason": "Mixed document types" if len(types) > 1 else "", "document_types": types, "mixed_dates": len(date_options["available_dates"]) > 1, **date_options, "non_contiguous": False, "notes_column": notes_column})
    for finding in findings:
        members = list(finding.get("members") or [])
        dates = [str(member.get("invoice_date") or "").strip() for member in members]
        invoice_values = [str(member.get("invoice_value") or "").strip() for member in members]
        same_date = bool(dates) and all(dates) and len(set(dates)) == 1
        same_invoice_value = bool(invoice_values) and all(invoice_values) and len(set(invoice_values)) == 1
        finding["quick_select_modes"] = [
            mode for mode, matches in (
                ("same_date", same_date),
                ("same_invoice_value", same_invoice_value),
                ("same_date_and_invoice_value", same_date and same_invoice_value),
            )
            if matches
        ]
    return sorted(findings, key=lambda item: (item["blocked"], item["first_row_id"]))


def apply_negative_rows_action(
    df: pd.DataFrame,
    *,
    row_ids: Sequence[int] | Mapping[str, object],
    action: str,
    numeric_columns: Sequence[str],
) -> pd.DataFrame:
    working = df.copy()
    action = str(action).lower()
    if not row_ids or action == "keep":
        return working
    if isinstance(row_ids, Mapping):
        candidate = ~working["Document type"].astype(str).str.upper().eq("CREDIT NOTE")
        numeric_flags = [
            pd.to_numeric(working[column], errors="coerce").fillna(0).lt(0)
            for column in numeric_columns if column in working
        ]
        numeric = pd.concat(numeric_flags, axis=1) if numeric_flags else pd.DataFrame(index=working.index)
        candidate &= numeric.any(axis=1) if not numeric.empty else False
        mask = _compact_mask(working, row_ids, candidate)
    else:
        mask = working[PROLOGUE_ROW_ID_COLUMN].isin({int(value) for value in row_ids})
    direction = -1 if action == "mark_credit_notes" else 1
    for column in numeric_columns:
        if column in working:
            working.loc[mask, column] = working.loc[mask, column].apply(lambda value: direction * abs(_round2(value)))
    if action == "mark_credit_notes":
        working.loc[mask, "Document type"] = "CREDIT NOTE"
        _append(working, mask, "Marked as credit note from negative amounts")
    elif action == "make_positive":
        working.loc[mask & working["Document type"].eq("CREDIT NOTE"), "Document type"] = "B2B"
        _append(working, mask, "Converted negative values to positive")
    return working


def apply_document_sign_action(
    df: pd.DataFrame,
    *,
    row_ids: Sequence[int] | Mapping[str, object],
    action: str,
    numeric_columns: Sequence[str],
    source_document_types: Sequence[str],
    target_document_type: str,
    expected_sign: int,
    audit_note: str,
) -> pd.DataFrame:
    """Apply a confirmed document-direction correction to working reco data."""
    working = df.copy()
    if not row_ids or str(action).lower() != "normalize_document_sign":
        return working
    source_types = {str(value).strip().upper() for value in source_document_types}
    candidate = working["Document type"].astype(str).str.strip().str.upper().isin(source_types)
    if isinstance(row_ids, Mapping):
        mask = _compact_mask(working, row_ids, candidate)
    else:
        mask = working[PROLOGUE_ROW_ID_COLUMN].isin({int(value) for value in row_ids}) & candidate
    multiplier = -1 if expected_sign < 0 else 1
    for column in numeric_columns:
        if column in working:
            working.loc[mask, column] = working.loc[mask, column].apply(lambda value: multiplier * abs(_round2(value)))
    working.loc[mask, "Document type"] = target_document_type
    _append(working, mask, audit_note)
    return working


def apply_missing_invoice_value_action(
    df: pd.DataFrame,
    *,
    row_ids: Sequence[int] | Mapping[str, object],
    action: str,
    notes_column: str = PROLOGUE_NOTE_COLUMN,
) -> pd.DataFrame:
    working = df.copy()
    if not row_ids or str(action).lower() != "compute":
        return working
    missing = _missing_invoice_values(working)
    mask = (
        _compact_mask(working, row_ids, missing)
        if isinstance(row_ids, Mapping)
        else working[PROLOGUE_ROW_ID_COLUMN].isin({int(value) for value in row_ids}) & missing
    )
    if not mask.any():
        return working
    taxes = sum((working.loc[mask, column].apply(_round2) for column in ("IGST", "CGST", "SGST", "Cess")), start=pd.Series(0.0, index=working.loc[mask].index))
    if "_authoritative_total_tax" in working:
        taxes = working.loc[mask, "_authoritative_total_tax"].apply(lambda value: _round2(value) if _text(value).strip() else 0.0).where(working.loc[mask, "_authoritative_total_tax"].notna(), taxes)
    working.loc[mask, "Invoice Value"] = (working.loc[mask, "Taxable value"].apply(_round2) + taxes).apply(_round2)
    if INVOICE_VALUE_PROVENANCE_COLUMN in working:
        working.loc[mask, INVOICE_VALUE_PROVENANCE_COLUMN] = "review_computed"
    _append(working, mask, "Computed invoice value from taxable + taxes", notes_column)
    return working


def apply_split_document_aggregation(df: pd.DataFrame, *, selected_group_keys: Sequence[str], include_invoice_date: bool, aggregate_taxable_value: bool = True, aggregate_taxes: bool = True, aggregate_invoice_value: bool, date_selections: dict[str, object] | None = None, notes_column: str = PROLOGUE_NOTE_COLUMN, precomputed_groups: Sequence[Mapping[str, object]] | None = None) -> pd.DataFrame:
    working = df.copy()
    if PROLOGUE_SOURCE_ROWS_COLUMN not in working:
        working[PROLOGUE_SOURCE_ROWS_COLUMN] = working[PROLOGUE_SOURCE_ROW_COLUMN].map(
            lambda value: (int(value),)
        )
    source_groups = precomputed_groups if precomputed_groups is not None else collect_split_document_groups(
        working, include_invoice_date=include_invoice_date, notes_column=notes_column
    )
    groups = {str(item["group_key"]): item for item in source_groups}
    before = working.copy()
    date_selections = dict(date_selections or {})
    drops = []
    for key in selected_group_keys:
        group = groups.get(str(key))
        if not group or group["blocked"]:
            continue
        subset = working[working[PROLOGUE_ROW_ID_COLUMN].isin(group["row_ids"])].sort_values(PROLOGUE_ROW_ID_COLUMN)
        if len(subset) < 2:
            continue
        base, columns = consolidate_invoice_rows(
            working,
            subset,
            aggregate_taxable_value=aggregate_taxable_value,
            aggregate_taxes=aggregate_taxes,
            aggregate_invoice_value=aggregate_invoice_value,
            date_selection=str(date_selections.get(str(key), date_selections.get("__default__", ""))),
        )
        source_rows = source_row_text(subset, PROLOGUE_SOURCE_ROW_COLUMN)
        working.at[base, PROLOGUE_SOURCE_ROWS_COLUMN] = tuple(
            int(source_row)
            for lineage in subset[PROLOGUE_SOURCE_ROWS_COLUMN]
            for source_row in lineage
        )
        if aggregate_invoice_value and INVOICE_VALUE_PROVENANCE_COLUMN in working:
            working.at[base, INVOICE_VALUE_PROVENANCE_COLUMN] = "review_computed"
        note = build_aggregation_note(len(subset), include_invoice_date, aggregate_taxable_value, aggregate_taxes, aggregate_invoice_value, group["group_basis"])
        working.at[base, notes_column] = join_notes(merge_notes(subset[notes_column].tolist()), f"{note}; Source rows: {source_rows}")
        drops.extend(subset.index[1:])
    result = working.drop(index=drops).sort_values(PROLOGUE_ROW_ID_COLUMN).reset_index(drop=True) if drops else working
    validate_invoice_conservation(before, result, aggregate_taxable_value=aggregate_taxable_value, aggregate_taxes=aggregate_taxes, aggregate_invoice_value=aggregate_invoice_value)
    return result


def finalize_prologue_dataframe(df: pd.DataFrame) -> pd.DataFrame:
    return df.drop(
        columns=[
            column
            for column in [PROLOGUE_ROW_ID_COLUMN, PROLOGUE_SOURCE_ROW_COLUMN, PROLOGUE_SOURCE_ROWS_COLUMN, INVOICE_VALUE_PROVENANCE_COLUMN, TOTAL_TAX_SUPPLIED_COLUMN]
            if column in df
        ],
        errors="ignore",
    )


def _append(df: pd.DataFrame, mask: object, note: str, column: str = PROLOGUE_NOTE_COLUMN) -> None:
    df.loc[mask, column] = df.loc[mask, column].apply(lambda current: join_notes(current, note))


def _compact_mask(
    df: pd.DataFrame,
    policy: Mapping[str, object],
    candidate: pd.Series,
) -> pd.Series:
    mode = str(policy.get("mode") or "none").strip().lower()
    mask = candidate.copy() if mode == "all" else pd.Series(False, index=df.index)
    include = {int(value) for value in list(policy.get("include") or [])}
    exclude = {int(value) for value in list(policy.get("exclude") or [])}
    if include:
        mask |= candidate & df[PROLOGUE_ROW_ID_COLUMN].isin(include)
    if exclude:
        mask &= ~df[PROLOGUE_ROW_ID_COLUMN].isin(exclude)
    return mask
