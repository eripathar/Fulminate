"""Purchase wrapper over the generic algo v2 prologue helpers."""

from __future__ import annotations

from pathlib import Path

import pandas as pd

from Application.processing.algo.v2.prologue import (
    PROLOGUE_NOTE_COLUMN,
    PROLOGUE_ROW_ID_COLUMN,
    apply_document_sign_action as _apply_document_sign_action,
    apply_negative_rows_action as _apply_negative_rows_action,
    apply_missing_invoice_value_action as _apply_missing_invoice_value_action,
    apply_split_document_aggregation as _apply_split_document_aggregation,
    collect_missing_invoice_value_rows as _collect_missing_invoice_value_rows,
    collect_document_sign_rows as _collect_document_sign_rows,
    collect_negative_amount_rows as _collect_negative_amount_rows,
    collect_split_document_groups as _collect_split_document_groups,
    finalize_prologue_dataframe as _finalize_prologue_dataframe,
)
from Application.processing.algo.v2.scoring_signals import normalize_supplier_name
from Application.processing.algo.v2.prologue_tax_basis import (
    collect_tax_basis_rows,
)
from Application.processing.reco.common.register_import import (
    PURCHASE_REGISTER_IMPORT,
    REGISTER_NUMERIC_COLUMNS,
    apply_import_tax_basis_selections,
    load_register_dataframe,
    prepare_register_dataframe,
    refresh_import_tax_basis,
)
from .doc_types import CREDIT_NOTE, DEBIT_NOTE, TALLY_NOTE_TYPE_EVIDENCE
from .supplier_gstin_mapping import invalid_supplier_group_key, supplier_gstin_issues

_PURCHASE_NUMERIC_COLUMNS = REGISTER_NUMERIC_COLUMNS
_PURCHASE_DEBIT_NOTE_AUDIT_NOTE = "Debit note as per books - reconciled with creditnotes in GSTR 2B"
_TEMPLATE_CREDIT_NOTE_AUDIT_NOTE = "Purchase-register credit note normalized to negative values for matching"
_TALLY_PURCHASE_MAPPING_NOTE = "Tally purchase mapping:"


def load_purchase_source_dataframe(path: Path) -> pd.DataFrame:
    return load_register_dataframe(Path(path), PURCHASE_REGISTER_IMPORT)


def prepare_purchase_prologue_dataframe(df: pd.DataFrame) -> pd.DataFrame:
    return prepare_register_dataframe(df, PURCHASE_REGISTER_IMPORT)


def collect_negative_amount_rows(df: pd.DataFrame) -> list[dict[str, object]]:
    rows = _collect_negative_amount_rows(df, numeric_columns=_PURCHASE_NUMERIC_COLUMNS)
    original_types = df.set_index("_prologue_row_id")["Document type"].to_dict()
    for row in rows:
        row["document_type"] = str(original_types.get(row["row_id"], row["document_type"]) or "").strip()
    return rows


def collect_debit_note_sign_rows(df: pd.DataFrame, *, input_origin: str = "purchase_register") -> list[dict[str, object]]:
    if input_origin == "tally":
        return []
    return _collect_document_sign_rows(
        df,
        numeric_columns=_PURCHASE_NUMERIC_COLUMNS,
        document_types=("DEBIT NOTE",),
        expected_sign=1,
    )


def normalize_purchase_register_credit_notes(df: pd.DataFrame) -> pd.DataFrame:
    """Credit notes from the fixed template always match as negative values."""
    row_ids = df.loc[df["Document type"].astype(str).str.strip().str.upper().eq("CREDIT NOTE"), "_prologue_row_id"].tolist()
    return refresh_import_tax_basis(_apply_document_sign_action(
        df, row_ids=row_ids, action="normalize_document_sign", numeric_columns=_PURCHASE_NUMERIC_COLUMNS,
        source_document_types=("CREDIT NOTE",), target_document_type="CREDIT NOTE", expected_sign=-1,
        audit_note=_TEMPLATE_CREDIT_NOTE_AUDIT_NOTE,
    ))


def normalize_tally_purchase_notes(df: pd.DataFrame) -> pd.DataFrame:
    """Use supplier Note Type directly, or translate the books voucher type once."""
    working = df.copy()
    if PROLOGUE_NOTE_COLUMN not in working:
        working[PROLOGUE_NOTE_COLUMN] = ""
    notes = working[PROLOGUE_NOTE_COLUMN].fillna("").astype(str)
    already_normalized = notes.str.contains(_TALLY_PURCHASE_MAPPING_NOTE, regex=False)
    supplier_note = notes.str.startswith(TALLY_NOTE_TYPE_EVIDENCE)
    document_types = working["Document type"].fillna("").astype(str).str.strip().str.upper()
    mappings = (
        (supplier_note, CREDIT_NOTE, CREDIT_NOTE, -1), (supplier_note, DEBIT_NOTE, DEBIT_NOTE, 1),
        (~supplier_note, CREDIT_NOTE, DEBIT_NOTE, 1), (~supplier_note, DEBIT_NOTE, CREDIT_NOTE, -1),
    )
    for authority, raw_type, purchase_type, expected_sign in mappings:
        mask = authority & document_types.eq(raw_type) & ~already_normalized
        if not mask.any():
            continue
        row_ids = working.loc[mask, "_prologue_row_id"].tolist()
        if raw_type == purchase_type:
            audit_note = f"{_TALLY_PURCHASE_MAPPING_NOTE} supplier {purchase_type.title()} kept for Purchase vs 2B"
        else:
            audit_note = f"{_TALLY_PURCHASE_MAPPING_NOTE} raw {raw_type.title()} mapped automatically to {purchase_type.title()} for Purchase vs 2B"
        working = _apply_document_sign_action(
            working,
            row_ids=row_ids,
            action="normalize_document_sign",
            numeric_columns=_PURCHASE_NUMERIC_COLUMNS,
            source_document_types=(raw_type,),
            target_document_type=purchase_type,
            expected_sign=expected_sign,
            audit_note=audit_note,
        )
    return refresh_import_tax_basis(working)


def collect_missing_invoice_value_rows(df: pd.DataFrame) -> list[dict[str, object]]:
    return _collect_missing_invoice_value_rows(df)


def collect_tax_basis_conflict_rows(df: pd.DataFrame) -> list[dict[str, object]]:
    return collect_tax_basis_rows(df)


def apply_tax_basis_review(df: pd.DataFrame, selections: dict[str, object]) -> pd.DataFrame:
    return apply_import_tax_basis_selections(df, selections)


def collect_split_invoice_groups(df: pd.DataFrame, *, include_invoice_date: bool, check_supplier_gstin: bool = False) -> list[dict[str, object]]:
    group_keys = None
    if check_supplier_gstin:
        raw = df["Supplier GSTIN"].fillna("").astype(str).str.strip().str.upper()
        issues = supplier_gstin_issues(raw)
        names = df["Supplier name"].map(normalize_supplier_name)
        group_keys = {
            int(row_id): invalid_supplier_group_key(name, gstin)
            for row_id, name, gstin in zip(df[PROLOGUE_ROW_ID_COLUMN], names, raw, strict=True)
            if issues[gstin]
        }
    return _collect_split_document_groups(df, include_invoice_date=include_invoice_date, notes_column=PROLOGUE_NOTE_COLUMN, supplier_group_keys=group_keys)


def apply_negative_rows_action(df: pd.DataFrame, *, row_ids: object, action: str) -> pd.DataFrame:
    return refresh_import_tax_basis(
        _apply_negative_rows_action(df, row_ids=row_ids, action=action, numeric_columns=_PURCHASE_NUMERIC_COLUMNS)
    )


def apply_debit_note_sign_action(df: pd.DataFrame, *, row_ids: object, action: str, input_origin: str = "purchase_register") -> pd.DataFrame:
    if str(action).strip().lower() == "normalize_document_sign":
        if input_origin == "tally":
            return normalize_tally_purchase_notes(df)
        return refresh_import_tax_basis(_apply_document_sign_action(
            df,
            row_ids=row_ids,
            action=action,
            numeric_columns=_PURCHASE_NUMERIC_COLUMNS,
            source_document_types=("DEBIT NOTE",),
            target_document_type="CREDIT NOTE",
            expected_sign=-1,
            audit_note=_PURCHASE_DEBIT_NOTE_AUDIT_NOTE,
        ))
    if input_origin == "purchase_register" and str(action).strip().lower() in {"convert_to_credit_note", "make_positive_debit_note"}:
        convert = str(action).strip().lower() == "convert_to_credit_note"
        return refresh_import_tax_basis(_apply_document_sign_action(
            df, row_ids=row_ids, action="normalize_document_sign", numeric_columns=_PURCHASE_NUMERIC_COLUMNS,
            source_document_types=("DEBIT NOTE",), target_document_type="CREDIT NOTE" if convert else "DEBIT NOTE",
            expected_sign=-1 if convert else 1,
            audit_note="Negative debit note converted to credit note" if convert else "Negative debit note made positive and retained as debit note",
        ))
    return df.copy()


def apply_missing_invoice_value_action(df: pd.DataFrame, *, row_ids: object, action: str) -> pd.DataFrame:
    return _apply_missing_invoice_value_action(df, row_ids=row_ids, action=action, notes_column=PROLOGUE_NOTE_COLUMN)


def apply_split_invoice_aggregation(
    df: pd.DataFrame,
    *,
    selected_group_keys: list[str],
    include_invoice_date: bool,
    aggregate_taxable_value: bool,
    aggregate_taxes: bool,
    aggregate_invoice_value: bool,
    date_selections: dict[str, object] | None = None,
    precomputed_groups: list[dict[str, object]] | None = None,
) -> pd.DataFrame:
    return refresh_import_tax_basis(_apply_split_document_aggregation(
        df,
        selected_group_keys=selected_group_keys,
        include_invoice_date=include_invoice_date,
        aggregate_taxable_value=aggregate_taxable_value,
        aggregate_taxes=aggregate_taxes,
        aggregate_invoice_value=aggregate_invoice_value,
        date_selections=date_selections,
        notes_column=PROLOGUE_NOTE_COLUMN,
        precomputed_groups=precomputed_groups,
    ))


def finalize_purchase_prologue_dataframe(df: pd.DataFrame) -> pd.DataFrame:
    return _finalize_prologue_dataframe(df)
