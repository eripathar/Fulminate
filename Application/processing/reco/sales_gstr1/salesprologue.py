from __future__ import annotations

from pathlib import Path

import pandas as pd

from Application.processing.algo.v2.prologue import (
    PROLOGUE_NOTE_COLUMN,
    apply_negative_rows_action as _apply_negative_rows_action,
    apply_missing_invoice_value_action as _apply_missing_invoice_value_action,
    apply_split_document_aggregation as _apply_split_document_aggregation,
    collect_negative_amount_rows as _collect_negative_amount_rows,
    collect_missing_invoice_value_rows as _collect_missing_invoice_value_rows,
    collect_split_document_groups as _collect_split_document_groups,
    finalize_prologue_dataframe as _finalize_prologue_dataframe,
)
from Application.processing.algo.v2.prologue_tax_basis import collect_tax_basis_rows
from Application.processing.reco.common.register_import import (
    REGISTER_NUMERIC_COLUMNS,
    SALES_REGISTER_IMPORT,
    apply_import_tax_basis_selections,
    load_register_dataframe,
    prepare_register_dataframe,
    refresh_import_tax_basis,
)

_SALES_NUMERIC_COLUMNS = REGISTER_NUMERIC_COLUMNS


def load_sales_source_dataframe(path: Path) -> pd.DataFrame:
    return _apply_sales_rules(load_register_dataframe(Path(path), SALES_REGISTER_IMPORT))


def prepare_sales_prologue_dataframe(df: pd.DataFrame) -> pd.DataFrame:
    return _apply_sales_rules(prepare_register_dataframe(df, SALES_REGISTER_IMPORT))


def _apply_sales_rules(prepared: pd.DataFrame) -> pd.DataFrame:
    if "Document type" in prepared.columns:
        invoice_like = prepared["Document type"].astype(str).str.upper().isin({"B2CL", "EXP"})
        prepared.loc[invoice_like, "Document type"] = "B2B"
    if "Recipient GSTIN" in prepared.columns and "Document type" in prepared.columns:
        prepared.loc[
            prepared["Document type"].astype(str).str.upper().eq("B2B")
            & prepared["Recipient GSTIN"].astype(str).str.strip().eq(""),
            "Recipient GSTIN",
        ] = "URP"
    return prepared


def collect_negative_amount_rows(df: pd.DataFrame) -> list[dict[str, object]]:
    renamed = _to_supplier_shape(df)
    findings = _collect_negative_amount_rows(renamed, numeric_columns=_SALES_NUMERIC_COLUMNS)
    for row in findings:
        row["party"] = str(row.get("party") or "").strip()
        row["gstin"] = str(row.get("gstin") or "").strip()
    return findings


def collect_missing_invoice_value_rows(df: pd.DataFrame) -> list[dict[str, object]]:
    return _collect_missing_invoice_value_rows(_to_supplier_shape(df))


def apply_missing_invoice_value_action(df: pd.DataFrame, *, row_ids: object, action: str) -> pd.DataFrame:
    updated = refresh_import_tax_basis(_apply_missing_invoice_value_action(
        _to_supplier_shape(df),
        row_ids=row_ids,
        action=action,
        notes_column=PROLOGUE_NOTE_COLUMN,
    ))
    return _from_supplier_shape(updated, df)


def collect_tax_basis_conflict_rows(df: pd.DataFrame) -> list[dict[str, object]]:
    return collect_tax_basis_rows(_to_supplier_shape(df))


def apply_tax_basis_review(df: pd.DataFrame, selections: dict[str, object]) -> pd.DataFrame:
    return _from_supplier_shape(apply_import_tax_basis_selections(_to_supplier_shape(df), selections), df)


def collect_split_invoice_groups(df: pd.DataFrame, *, include_invoice_date: bool) -> list[dict[str, object]]:
    return _collect_split_document_groups(
        _to_supplier_shape(df),
        include_invoice_date=include_invoice_date,
        notes_column=PROLOGUE_NOTE_COLUMN,
    )


def apply_negative_rows_action(df: pd.DataFrame, *, row_ids: object, action: str) -> pd.DataFrame:
    updated = refresh_import_tax_basis(_apply_negative_rows_action(
        _to_supplier_shape(df),
        row_ids=row_ids,
        action=action,
        numeric_columns=_SALES_NUMERIC_COLUMNS,
    ))
    return _from_supplier_shape(updated, df)


def apply_split_invoice_aggregation(
    df: pd.DataFrame,
    *,
    selected_group_keys: list[str],
    include_invoice_date: bool,
    aggregate_taxable_value: bool,
    aggregate_taxes: bool,
    aggregate_invoice_value: bool,
    date_selections: dict[str, object] | None = None,
) -> pd.DataFrame:
    updated = refresh_import_tax_basis(_apply_split_document_aggregation(
        _to_supplier_shape(df),
        selected_group_keys=selected_group_keys,
        include_invoice_date=include_invoice_date,
        aggregate_taxable_value=aggregate_taxable_value,
        aggregate_taxes=aggregate_taxes,
        aggregate_invoice_value=aggregate_invoice_value,
        date_selections=date_selections,
        notes_column=PROLOGUE_NOTE_COLUMN,
    ))
    return _from_supplier_shape(updated, df)


def finalize_sales_prologue_dataframe(df: pd.DataFrame) -> pd.DataFrame:
    return _finalize_prologue_dataframe(df)


def _to_supplier_shape(df: pd.DataFrame) -> pd.DataFrame:
    renamed = df.copy()
    return renamed.rename(
        columns={
            "Recipient GSTIN": "Supplier GSTIN",
            "Recipient name": "Supplier name",
        }
    )


def _from_supplier_shape(df: pd.DataFrame, original: pd.DataFrame) -> pd.DataFrame:
    restored = df.rename(
        columns={
            "Supplier GSTIN": "Recipient GSTIN",
            "Supplier name": "Recipient name",
        }
    )
    for column in original.columns:
        if column not in restored.columns:
            restored[column] = original[column]
    return restored
