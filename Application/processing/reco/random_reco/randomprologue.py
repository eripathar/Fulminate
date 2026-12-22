"""Random Reco wrapper over the shared register-import contract."""

from __future__ import annotations

from pathlib import Path

import pandas as pd

from Application.processing.algo.v2.prologue import (
    apply_missing_invoice_value_action,
    collect_missing_invoice_value_rows,
)
from Application.processing.algo.v2.prologue_tax_basis import collect_tax_basis_rows
from Application.processing.reco.common.register_import import (
    RANDOM_REGISTER_IMPORT,
    apply_import_tax_basis_selections,
    load_register_dataframe,
)


def load_random_source_dataframe(path: Path) -> pd.DataFrame:
    return load_register_dataframe(Path(path), RANDOM_REGISTER_IMPORT)


def collect_random_tax_basis_rows(df: pd.DataFrame) -> list[dict[str, object]]:
    return collect_tax_basis_rows(df)


def apply_random_tax_basis_review(df: pd.DataFrame, selections: dict[str, object]) -> pd.DataFrame:
    normalized = {str(key): str(value).strip().lower() for key, value in selections.items()}
    unresolved = [
        row for row in collect_tax_basis_rows(df)
        if normalized.get(str(row["row_id"]), normalized.get("__default__", "")) not in {"tax_heads", "total_tax"}
    ]
    if unresolved:
        raise ValueError("Choose Total Tax or tax heads for every Total Tax conflict.")
    return apply_import_tax_basis_selections(df, selections)


def collect_random_missing_invoice_rows(df: pd.DataFrame) -> list[dict[str, object]]:
    return collect_missing_invoice_value_rows(df)


def apply_random_missing_invoice_review(df: pd.DataFrame, row_ids: object, action: str) -> pd.DataFrame:
    return apply_missing_invoice_value_action(df, row_ids=row_ids, action=action)


__all__ = [
    "apply_random_missing_invoice_review", "apply_random_tax_basis_review",
    "collect_random_missing_invoice_rows", "collect_random_tax_basis_rows", "load_random_source_dataframe",
]
