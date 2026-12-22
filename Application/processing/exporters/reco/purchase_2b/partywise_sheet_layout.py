"""Partywise sheet entrypoints for purchase reco workbooks."""

from __future__ import annotations

import pandas as pd
from openpyxl.utils import get_column_letter

from Application.processing.exporters.common.widths import apply_dataframe_widths

from .partywise_sheet_formulas import HELPER_KEY_COL, HELPER_MODE_COL, HELPER_RCM_COUNT_COL, PARTYWISE_SHEET_NAME
from .partywise_sheet_rows import build_partywise_layout


def write_purchase_partywise_sheet(
    writer: pd.ExcelWriter, export_full_reco: pd.DataFrame, *, mode: str = "full_formulas",
    source_names=(), review_labels: bool = True, annual_8a: bool = False,
):
    ws = writer.book.create_sheet(PARTYWISE_SHEET_NAME, 1)
    writer.sheets[ws.title] = ws
    if mode == "static_values" and source_names:
        books_names, portal_names = zip(*source_names)
        export_full_reco = export_full_reco.assign(**{"Books Supplier Name": books_names, "2B Supplier Name": portal_names})
    build_partywise_layout(ws, export_full_reco, mode=mode, review_labels=review_labels, annual_8a=annual_8a)
    return ws


def finalize_purchase_partywise_sheet(ws_partywise) -> None:
    width_df = getattr(ws_partywise, "_partywise_width_df", None)
    if isinstance(width_df, pd.DataFrame):
        apply_dataframe_widths(ws_partywise, width_df, include_default_overrides=False)
    ws_partywise.column_dimensions[get_column_letter(HELPER_KEY_COL)].hidden = True
    ws_partywise.column_dimensions[get_column_letter(HELPER_MODE_COL)].hidden = True
    ws_partywise.column_dimensions[get_column_letter(HELPER_RCM_COUNT_COL)].hidden = True
    ws_partywise.freeze_panes = "A5"
    ws_partywise.sheet_view.showGridLines = False
