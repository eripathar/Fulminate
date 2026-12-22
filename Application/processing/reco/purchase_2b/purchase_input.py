from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

import pandas as pd

from Application.processing.core import RecoRequest
from Application.processing.ingestion.periods import get_fy_periods
from Application.processing.source_files.file_access import report_source_lock
from Application.processing.source_files.read_files import raw_file_run

from .adapter import TwoBSourceResolution, resolve_supplied_two_b
from .purchaseprologue import (
    load_purchase_source_dataframe,
    normalize_tally_purchase_notes,
    prepare_purchase_prologue_dataframe,
)


@dataclass(frozen=True)
class PreparedSuppliedPurchase:
    books: pd.DataFrame
    two_b: TwoBSourceResolution


@raw_file_run
def load_supplied_purchase_inputs(request: RecoRequest, return_entries: list[dict]) -> PreparedSuppliedPurchase:
    """Read one immutable set of CLI source snapshots for review and matching."""
    books = _load_purchase_for_prologue(request, supplied_only=True)
    two_b = resolve_supplied_two_b(
        return_entries, _resolve_periods(request), allow_missing_periods=True, preserve_document_identity=True,
    )
    return PreparedSuppliedPurchase(books, two_b)


def _resolve_periods(request: RecoRequest) -> list[str]:
    periods = [str(period).strip() for period in list(request.periods or []) if str(period).strip()]
    if periods:
        return periods
    return list(get_fy_periods(str(request.fy or "").strip()))


def _purchase_input_origin(request: RecoRequest, *, supplied_only: bool = False) -> str:
    """Recognize stored Tally imports and rows loaded by the file-only caller."""
    if str(request.purchase_import_ref or "").strip() or (supplied_only and request.input_origin == "tally"):
        return "tally"
    return "purchase_register"


def _purchase_input_label(request: RecoRequest) -> str:
    if str(request.purchase_import_ref or "").strip():
        return "tally"
    return str(request.input_origin or "inline")


def _load_purchase_for_prologue(request: RecoRequest, *, supplied_only: bool = False) -> pd.DataFrame:
    if request.purchase_rows:
        frame = pd.DataFrame(list(request.purchase_rows))
        if "_prologue_row_id" in frame.columns:
            prepared = frame.copy()
        else:
            prepared = prepare_purchase_prologue_dataframe(frame)
        if _purchase_input_origin(request, supplied_only=supplied_only) == "tally":
            return normalize_tally_purchase_notes(prepared)
        return prepared
    if request.purchase_register_xlsx is None:
        raise ValueError("purchase_vs_2b requires purchase input")
    purchase_path = Path(request.purchase_register_xlsx)
    with report_source_lock(purchase_path):
        purchase_df = load_purchase_source_dataframe(purchase_path)
    if purchase_df.empty:
        raise ValueError(
            "Purchase template is empty. Add at least one purchase row, save it, and close the file before running reconciliation."
        )
    return purchase_df
