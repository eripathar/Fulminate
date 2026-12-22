"""Data contract between purchase reconciliation and its workbook exporter."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

import pandas as pd

from Application.processing.reco.common.two_way_reco_defaults import RecoExcelFormatting


@dataclass(frozen=True)
class PurchaseRecoWorkbookPayload:
    full_reco: pd.DataFrame
    summary_status: pd.DataFrame
    summary_tier: pd.DataFrame
    books: pd.DataFrame
    two_b_conso: pd.DataFrame
    counts_by_status: dict[str, int]
    counts_by_algo_tier: dict[str, int]
    partywise_reco_mode: str = "full_formulas"
    variance_color_mode: str = "default_colors"
    unmatched: pd.DataFrame | None = None
    validation_rows: list[dict[str, object]] | None = None
    books_raw_source_path: Path | None = None
    books_raw_sheet_name: str | None = None
    books_raw_header_row: int = 1
    books_raw_audit_by_row: dict[int, dict[str, str]] | None = None
    amendment_audit_rows: list[dict[str, object]] | None = None
    include_source_only_sheets: bool = False
    unmatched_sheets_mode: str | None = None
    show_match_step: bool = False
    show_algo_score: bool = False
    show_suggested_3b: bool = False
    purchase_document_columns: bool = True
    annual_8a_export: bool = False
    hide_empty_amendment_columns: bool = True
    missing_coverage_periods: tuple[str, ...] = ()
    two_b_tax_warning: str | None = None
    partywise_source_names: tuple[tuple[object, object], ...] = ()
    excel_formatting: RecoExcelFormatting = RecoExcelFormatting()

    def comparison_sheet_names(self, *, separate_sheets: tuple[str, str]) -> set[str]:
        """Expected sheets for the Random and annual exports before source relabelling."""
        names = {"Summary", "full_reco", "books", "2b_conso"}
        mode = self.unmatched_sheets_mode
        if mode in {"separate", "both"} or (mode is None and self.include_source_only_sheets):
            names.update(separate_sheets)
        if mode in {"combined", "both"} or (mode is None and self.unmatched is not None):
            names.add("unmatched")
        if self.partywise_reco_mode != "do_not_create":
            names.add("Partywise")
        if self.validation_rows is not None:
            names.add("2B_Validation")
        if self.amendment_audit_rows:
            names.add("Amendments")
        if self.missing_coverage_periods:
            names.add("Coverage")
        return names
