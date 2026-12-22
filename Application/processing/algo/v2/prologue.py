"""For generic reconciliation prologue preparation.

Import public helpers from this module.  Review actions and tax-basis handling
are deliberately internal modules to keep their dependencies one-way.
"""
from __future__ import annotations

from datetime import date
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
from pathlib import Path
import re

import pandas as pd

from .prologue_dataset import build_reco_dataset
from .date_values import parse_reco_date
from .prologue_models import DatasetColumnMap, INVOICE_VALUE_PROVENANCE_COLUMN, PrologueSchema
from .prologue_review_actions import (
    apply_document_sign_action, apply_missing_invoice_value_action,
    apply_negative_rows_action, apply_split_document_aggregation,
    collect_document_sign_rows, collect_missing_invoice_value_rows,
    collect_negative_amount_rows, collect_split_document_groups,
    finalize_prologue_dataframe,
)
from .prologue_tax_basis import annotate_tax_basis, mark_tax_head_blank_rows

PROLOGUE_NOTE_COLUMN = "Prologue Note"
PROLOGUE_ROW_ID_COLUMN = "_prologue_row_id"
PROLOGUE_SOURCE_ROW_COLUMN = "_prologue_source_row"
PROLOGUE_SOURCE_ROWS_COLUMN = "_prologue_source_rows"
RECO_ROW_ID_COLUMN = "_reco_row_id"
PROLOGUE_EXCLUDED_PREFIX = "Excluded:"


def _is_blank(value: object) -> bool:
    try:
        return value is None or bool(pd.isna(value))
    except Exception:
        return value is None


def _round2(value: object) -> float:
    if _is_blank(value) or not str(value).strip():
        return 0.0
    amount = Decimal(str(value).strip())
    if not amount.is_finite():
        raise InvalidOperation
    return float(amount.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP))


def _to_text(value: object) -> str:
    return "" if _is_blank(value) else str(value)


def stamp_invoice_value_provenance(working: pd.DataFrame) -> None:
    if INVOICE_VALUE_PROVENANCE_COLUMN not in working:
        amounts = working.get("Invoice Value", pd.Series(index=working.index, dtype=object))
        supplied = amounts.map(lambda amount: bool(_to_text(amount).strip()))
        working[INVOICE_VALUE_PROVENANCE_COLUMN] = supplied.map({True: "supplied", False: "absent"})


def _parse_any_date(value: object) -> date | None:
    return parse_reco_date(value)


def _normalize_doc_type(value: object) -> str:
    text = re.sub(r"\s+", " ", _to_text(value).strip().upper())
    return {"INV": "B2B", "INVOICE": "B2B", "CN": "CREDIT NOTE", "DN": "DEBIT NOTE"}.get(text, text)


def _ensure_required_columns(df: pd.DataFrame, required: tuple[str, ...], *, label: str) -> None:
    missing = [column for column in required if column not in df.columns]
    if missing:
        raise ValueError(f"{label}: Missing required columns: {', '.join(missing)}")


def load_source_dataframe(path: Path, *, sheet_name: str | None = None) -> pd.DataFrame:
    path = Path(path)
    if path.suffix.lower() == ".csv":
        return pd.read_csv(path, dtype=str, keep_default_na=False, skip_blank_lines=False)
    if path.suffix.lower() not in {".xlsx", ".xls", ".xlsm"}:
        raise ValueError(f"Unsupported file type: {path.suffix}")
    from Application.processing.source_files.xlsx_workbook import xlsx_sheet_names

    if path.suffix.lower() in {".xlsx", ".xls"}:
        xlsx_sheet_names(path)
    with pd.ExcelFile(path) as excel:
        selected_sheet = sheet_name if sheet_name and sheet_name in excel.sheet_names else excel.sheet_names[0]
        return pd.read_excel(excel, sheet_name=selected_sheet, keep_default_na=False)


def prepare_prologue_dataframe(df: pd.DataFrame, *, schema: PrologueSchema) -> pd.DataFrame:
    working = df.copy()
    working.columns = [str(column).strip() for column in working.columns]
    aliases = {source: target for source, target in schema.column_aliases.items() if source in working.columns}
    if aliases:
        working = working.rename(columns=aliases)
    unsupported = {"Total GST (optional)"} & set(working.columns)
    if unsupported:
        raise ValueError(f"{schema.label}: Unsupported Total Tax header: {', '.join(sorted(unsupported))}. Use Total Tax or Total GST.")
    if "Total Tax" in working.columns:
        for column in ("IGST", "CGST", "SGST", "Cess"):
            if column not in working.columns:
                working[column] = pd.NA
    # Cess is optional in source registers; an omitted or blank value means zero.
    if "Cess" not in working.columns:
        working["Cess"] = 0.0
    _ensure_required_columns(working, schema.required_columns, label=schema.label)
    working = mark_tax_head_blank_rows(working)
    for column, default in schema.defaults.items():
        if column not in working:
            working[column] = default
    if schema.notes_column not in working:
        working[schema.notes_column] = ""
    for column in schema.text_columns:
        if column in working:
            working[column] = working[column].fillna("").astype(str).str.strip()
    for column, normalize in {schema.gstin_column: lambda value: _to_text(value).strip().upper(), schema.invoice_column: lambda value: _to_text(value).strip(), schema.invoice_date_column: _parse_any_date, schema.doc_type_column: _normalize_doc_type}.items():
        if column in working:
            working[column] = working[column].apply(normalize)
    source_rows = working.get(PROLOGUE_SOURCE_ROW_COLUMN, range(2, len(working) + 2))
    for column in schema.numeric_columns:
        if column in working:
            amounts = []
            for row, value in zip(source_rows, working[column]):
                try:
                    amounts.append(_round2(value))
                except InvalidOperation:
                    raise ValueError(f"Invalid amount at row {row}, column {column}.") from None
            working[column] = pd.Series(amounts, index=working.index, dtype=float)
    working[schema.notes_column] = working[schema.notes_column].fillna("").astype(str).str.strip()
    working[PROLOGUE_ROW_ID_COLUMN] = range(1, len(working) + 1)
    if PROLOGUE_SOURCE_ROW_COLUMN not in working:
        working[PROLOGUE_SOURCE_ROW_COLUMN] = range(2, len(working) + 2)
    working[PROLOGUE_SOURCE_ROWS_COLUMN] = working[PROLOGUE_SOURCE_ROW_COLUMN].map(
        lambda value: (int(value),)
    )
    return annotate_tax_basis(
        working,
        notes_column=schema.notes_column,
        zero_tax_heads_are_absent=schema.zero_tax_heads_are_absent,
    )


__all__ = [name for name in globals() if not name.startswith("_")]
