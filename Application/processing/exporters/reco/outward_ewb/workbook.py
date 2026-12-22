"""Four-sheet EWB workbook using the shared dataframe renderer."""

from __future__ import annotations
from Application.excel_metadata import excel_writer
from Application.processing.source_files.xlsx_workbook import staged_export_workbook

from pathlib import Path
from typing import Callable

import pandas as pd

from Application.processing.exporters.common.layout import SheetOptions
from Application.processing.exporters.common.features import amount_number_format
from Application.processing.exporters.common.openpyxl_renderer import (
    finalize_dataframe_sheet,
    write_dataframe_sheet,
)
from Application.processing.exporters.gstr1_ewb_einv.demo_workbook import (
    _add_decision_dropdown,
    _excel_safe,
    _format_full_reco,
    _format_summary,
    _write_summary,
)
from Application.processing.reco.gstr1_ewb_einv.ewb_core import EwbDemoResult
from Application.processing.reco.common.two_way_reco_defaults import RecoExcelFormatting
from Application.processing.reco.common.two_way_reco_settings_profile import normalize_party_name_source
from Application.processing.exporters.returns.shared import filename_fy_tag
from Application.processing.reco.common.output_paths import next_named_reco_output
from Application.processing.exporters.reco.summary_header import summary_identity, write_reco_summary_header


def write_outward_ewb_workbook(
    result: EwbDemoResult,
    out_path: Path,
    *,
    progress_callback: Callable[[str], None] | None = None,
    export_metadata: dict | None = None,
    stop_callback: Callable[[], bool] | None = None,
    excel_formatting: RecoExcelFormatting = RecoExcelFormatting(),
) -> Path:
    out_path = Path(out_path)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    expected = {"Summary", "Full Reco", "Comparison Source", "EWB Source"}
    amount_format = amount_number_format(
        negative_format=excel_formatting.negative_amount_format, negatives_in_red=excel_formatting.negative_amounts_in_red,
    )
    with staged_export_workbook(out_path, expected_sheets=expected, stop_callback=stop_callback) as staged:
        writer = excel_writer(staged, 'reco', metadata=export_metadata, engine="openpyxl")
        try:
            _report(progress_callback, "EWB Reco Export: Writing Summary...")
            ws_summary = _write_summary(writer, result)
            _report(progress_callback, "EWB Reco Export: Writing Full Reco...")
            ws_full = write_dataframe_sheet(writer, _full_reco_for_export(result), sheet_name="Full Reco", literal_text=True, amount_format=amount_format)
            _report(progress_callback, "EWB Reco Export: Writing Comparison Source...")
            comparison_source = _excel_safe(result.gstr1_source)
            ws_comparison = write_dataframe_sheet(writer, comparison_source, sheet_name="Comparison Source", literal_text=True, amount_format=amount_format)
            _report(progress_callback, "EWB Reco Export: Writing EWB Source...")
            ewb_source = _excel_safe(result.ewb_source)
            ws_ewb = write_dataframe_sheet(writer, ewb_source, sheet_name="EWB Source", literal_text=True, amount_format=amount_format)

            _format_summary(ws_summary, amount_format=amount_format)
            if (identity := summary_identity(export_metadata)) is not None:
                write_reco_summary_header(ws_summary, identity, (export_metadata or {}).get("periods", ()), columns=8)
            _format_full_reco(ws_full, status_color_scope=excel_formatting.match_status_color_scope)
            _add_decision_dropdown(
                ws_full,
                "Manual Decision",
                ("Pending", "Accept Match", "Reject Match", "Count First", "Count Second", "Count Both", "Exclude Group"),
            )
            for worksheet, frame in ((ws_comparison, comparison_source), (ws_ewb, ewb_source)):
                finalize_dataframe_sheet(
                    worksheet,
                    frame,
                    options=SheetOptions(hide_gridlines=True),
                    include_default_width_overrides=False,
                )
            for worksheet in (ws_full, ws_comparison, ws_ewb):
                if worksheet.max_row and worksheet.max_column:
                    worksheet.auto_filter.ref = f"A1:{worksheet.cell(worksheet.max_row, worksheet.max_column).coordinate}"
            writer.close()
        finally:
            if getattr(writer, "_handles", None) is not None and not writer._handles.handle.closed:
                writer.close()
    return out_path


def _full_reco_for_export(result: EwbDemoResult) -> pd.DataFrame:
    frame = result.full_reco
    comparison_name = "GSTR1 Recipient Name"
    ewb_name = "EWB Customer Name"
    if frame.empty or comparison_name not in frame or ewb_name not in frame:
        return frame
    mode = normalize_party_name_source(result.meta.get("party_name_source"))
    if mode == "both":
        if result.meta.get("comparison_kind") == "books":
            return frame.rename(columns={comparison_name: "Sales Books Recipient Name"})
        return frame
    preferred, fallback = (ewb_name, comparison_name) if mode == "portal" else (comparison_name, ewb_name)
    names = frame[preferred].replace("", None).combine_first(frame[fallback])
    return frame.assign(**{"Party Name": names}).drop(columns=[comparison_name, ewb_name])


def resolve_outward_ewb_output_path(
    out_dir: Path, periods: list[str], *, business_name: str = "", comparison_kind: str = "gstr1",
) -> Path:
    prefix = "Sales Books vs EWB Reco" if comparison_kind == "books" else "GSTR-1 vs EWB Reco"
    return next_named_reco_output(Path(out_dir), prefix, filename_fy_tag(periods), business_name)


def _report(callback: Callable[[str], None] | None, message: str) -> None:
    if callback:
        callback(message)


__all__ = ["resolve_outward_ewb_output_path", "write_outward_ewb_workbook"]
