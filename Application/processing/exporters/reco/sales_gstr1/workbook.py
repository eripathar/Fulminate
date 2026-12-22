"""Sales-vs-GSTR1 workbook rendering via shared exporter infrastructure."""

from __future__ import annotations
from Application.excel_metadata import excel_writer

import asyncio
from pathlib import Path
from typing import TYPE_CHECKING, Callable

import pandas as pd

from Application.processing.exporters.common.capabilities import BackendFeature
from Application.processing.exporters.common.features import (
    add_full_row_fill_rules,
    amount_column_indices,
    amount_number_format,
    apply_amount_number_format,
)
from Application.processing.exporters.common.layout import SheetOptions, apply_header_filter
from Application.processing.exporters.common.openpyxl_renderer import (
    finalize_dataframe_sheet,
    resolve_openpyxl_backend,
    write_dataframe_sheet,
)
from Application.processing.exporters.common.styles import (
    STATUS_FILL_EXACT,
    STATUS_FILL_MISMATCH,
    STATUS_FILL_PROBABLE,
    STATUS_FILL_SECONDARY_ONLY,
    STATUS_FILL_STRONG,
)
from Application.processing.exporters.common.timing import timed_export_phase
from Application.processing.exporters.common.widths import apply_dataframe_widths
from Application.processing.exporters.reco.summary_header import summary_identity, write_reco_summary_header

if TYPE_CHECKING:
    from Application.processing.reco.sales_gstr1.prep_sales import SalesRecoWorkbookPayload

_EXPORT_LABEL = "Sales Reco"
_STATUS_BOOKS_ONLY = "In Books, Not in GSTR1"
_STATUS_GSTR1_ONLY = "In GSTR1, Not in Books"


def write_sales_workbook_impl(
    *,
    payload: SalesRecoWorkbookPayload,
    out_path: Path,
    progress_callback: Callable[[str], None] | None = None,
    stop_callback: Callable[[], bool] | None = None,
    export_metadata: dict | None = None,
) -> Path:
    backend = resolve_openpyxl_backend(
        required_features=(
            BackendFeature.FORMULAS,
            BackendFeature.CONDITIONAL_FORMATTING,
            BackendFeature.FREEZE_PANES,
            BackendFeature.WIDTHS,
            BackendFeature.SHEET_ORDER,
        ),
    )
    backend_name = backend.resolved_backend.value
    formatting = payload.excel_formatting
    amount_format = amount_number_format(
        negative_format=formatting.negative_amount_format, negatives_in_red=formatting.negative_amounts_in_red,
    )
    drop = ([] if payload.show_match_step else ["Match Step"]) + ([] if payload.show_algo_score else ["ALGO SCORE"])
    export_full_reco = payload.full_reco.drop(columns=drop, errors="ignore")
    with timed_export_phase(_EXPORT_LABEL, backend_name, "total export", progress_callback=progress_callback):
        _raise_if_cancelled(stop_callback)
        writer = excel_writer(out_path, 'reco', metadata=export_metadata, engine="openpyxl")
        try:
            with timed_export_phase(_EXPORT_LABEL, backend_name, "write Summary", progress_callback=progress_callback):
                ws_summary = _write_summary_sheet(writer, payload, amount_format=amount_format, export_metadata=export_metadata)
            with timed_export_phase(_EXPORT_LABEL, backend_name, "write full_reco", progress_callback=progress_callback):
                ws_full = write_dataframe_sheet(writer, export_full_reco, sheet_name="full_reco", literal_text=True, amount_format=amount_format)
            with timed_export_phase(_EXPORT_LABEL, backend_name, "write trace", progress_callback=progress_callback):
                ws_trace = write_dataframe_sheet(writer, payload.trace_rows, sheet_name="trace", literal_text=True)
            with timed_export_phase(_EXPORT_LABEL, backend_name, "write source_files", progress_callback=progress_callback):
                ws_sources = write_dataframe_sheet(writer, payload.source_files, sheet_name="source_files", literal_text=True)
            with timed_export_phase(_EXPORT_LABEL, backend_name, "write books", progress_callback=progress_callback):
                ws_books = write_dataframe_sheet(writer, payload.books, sheet_name="books", literal_text=True, amount_format=amount_format)
            with timed_export_phase(_EXPORT_LABEL, backend_name, "write gstr1_raw", progress_callback=progress_callback):
                ws_gstr1 = write_dataframe_sheet(writer, payload.gstr1_raw, sheet_name="gstr1_raw", literal_text=True, amount_format=amount_format)
            for data, title in ((payload.books_only, "In books, not in GSTR 1"), (payload.gstr1_only, "In GSTR 1, not in books")):
                if data is not None:
                    sheet = write_dataframe_sheet(writer, data, sheet_name=title, literal_text=True, amount_format=amount_format)
                    _apply_autofilter(sheet)
                    finalize_dataframe_sheet(sheet, data, options=SheetOptions(hide_gridlines=True))
            with timed_export_phase(_EXPORT_LABEL, backend_name, "apply filter", progress_callback=progress_callback):
                _apply_autofilter(ws_full)
                for sheet in (ws_trace, ws_sources, ws_books, ws_gstr1):
                    apply_header_filter(sheet)
            with timed_export_phase(_EXPORT_LABEL, backend_name, "apply status formatting", progress_callback=progress_callback):
                _apply_status_formatting(ws_full, formatting.match_status_color_scope)
            with timed_export_phase(_EXPORT_LABEL, backend_name, "set widths and layout", progress_callback=progress_callback):
                _finalize_summary_sheet(ws_summary, payload)
                finalize_dataframe_sheet(ws_full, export_full_reco, options=SheetOptions(hide_gridlines=False))
                finalize_dataframe_sheet(ws_trace, payload.trace_rows, options=SheetOptions(hide_gridlines=True))
                finalize_dataframe_sheet(ws_sources, payload.source_files, options=SheetOptions(hide_gridlines=True))
                finalize_dataframe_sheet(ws_books, payload.books, options=SheetOptions(hide_gridlines=True))
                finalize_dataframe_sheet(ws_gstr1, payload.gstr1_raw, options=SheetOptions(hide_gridlines=True))
            _raise_if_cancelled(stop_callback)
            with timed_export_phase(_EXPORT_LABEL, backend_name, "save workbook", progress_callback=progress_callback):
                writer.close()
        finally:
            if getattr(writer, "_handles", None) is not None and not writer._handles.handle.closed:
                writer.close()
    return Path(out_path)


def _write_summary_sheet(writer: pd.ExcelWriter, payload: SalesRecoWorkbookPayload, *, amount_format: str, export_metadata=None):
    identity = summary_identity(export_metadata)
    status_title_row = 3 if identity is not None else 2
    payload.summary_status.to_excel(writer, sheet_name="Summary", index=False, startrow=status_title_row)
    ws = writer.book["Summary"]
    write_reco_summary_header(ws, identity, (export_metadata or {}).get("periods", ()), columns=max(3, ws.max_column))
    ws.cell(row=status_title_row, column=1, value="Status Summary")
    tier_start_row = len(payload.summary_status.index) + status_title_row + 2
    payload.summary_tier.to_excel(writer, sheet_name="Summary", index=False, startrow=tier_start_row)
    ws.cell(row=tier_start_row, column=1, value="ALGO TIER Summary")
    for data, start in ((payload.summary_status, status_title_row), (payload.summary_tier, tier_start_row)):
        apply_amount_number_format(
            ws, amount_column_indices(data.columns), amount_format,
            start_row=start + 2, end_row=start + len(data) + 1,
        )
    return ws


def _finalize_summary_sheet(ws_summary, payload: SalesRecoWorkbookPayload) -> None:
    combined = pd.concat([payload.summary_status, payload.summary_tier], axis=0, ignore_index=True)
    ws_summary.freeze_panes = "A4" if ws_summary["A3"].value == "Status Summary" else "A2"
    apply_dataframe_widths(ws_summary, combined)


def _apply_status_formatting(ws_full, scope: str) -> None:
    header = {str(ws_full.cell(row=1, column=column).value or "").strip(): column for column in range(1, ws_full.max_column + 1)}
    tier_column = header.get("ALGO TIER")
    if not tier_column:
        return
    fills = {
        "Exact": STATUS_FILL_EXACT,
        "Strong": STATUS_FILL_STRONG,
        "Probable": STATUS_FILL_PROBABLE,
        "Mismatch": STATUS_FILL_MISMATCH,
        _STATUS_BOOKS_ONLY.lower(): STATUS_FILL_MISMATCH,
        _STATUS_GSTR1_ONLY.lower(): STATUS_FILL_SECONDARY_ONLY,
    }
    add_full_row_fill_rules(
        ws_full,
        start_row=2,
        end_row=ws_full.max_row,
        end_column=ws_full.max_column,
        status_column=tier_column,
        fill_by_status=fills,
        scope=scope,
    )


def _apply_autofilter(ws_full) -> None:
    if ws_full.max_row < 1 or ws_full.max_column < 1:
        return
    ws_full.auto_filter.ref = f"A1:{ws_full.cell(row=ws_full.max_row, column=ws_full.max_column).coordinate}"


def _raise_if_cancelled(stop_callback: Callable[[], bool] | None) -> None:
    if stop_callback and stop_callback():
        raise asyncio.CancelledError("Reco cancelled by user")
