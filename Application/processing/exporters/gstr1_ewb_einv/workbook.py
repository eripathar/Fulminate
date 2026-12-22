from __future__ import annotations
from Application.excel_metadata import save_export
from Application.processing.source_files.xlsx_workbook import staged_export_workbook

import warnings
from pathlib import Path
from typing import Callable, List, Optional

from openpyxl import Workbook

from Application.processing.exporters.common.layout import apply_header_filter

from Application.processing.exporters.common.openpyxl_renderer import preserve_literal_cell
from Application.processing.exporters.returns.shared import filename_fy_tag
from Application.processing.reco.common.output_paths import next_named_reco_output, reco_filename
from Application.processing.clients.identity import resolve_client_identity
from Application.processing.exporters.reco.summary_header import summary_identity, write_reco_summary_header
from Application.processing.reco.gstr1_ewb_einv.workflow import RecoOutput

from .dashboard import _build_dashboard_sheet
from .detail import _build_full_reco_sheet, _build_hsn_reco_sheet, _write_raw_sheet
from .summary import _build_summary_sheet

def build_workbook(
    reco: RecoOutput,
    out_path: Path,
    *,
    progress_callback: Optional[Callable[[str], None]] = None,
    hide_zero_tax_cols: bool = False,
    export_metadata: dict | None = None,
) -> Path:
    """Build the GSTR-1 × EWB × E-Invoice reconciliation Excel workbook.

    Args:
        reco:               RecoOutput from gstr1_ewb_einv_reco.reconcile_g1_ewb_einv()
        out_path:           Destination .xlsx file path.  Parent dir must exist.
        progress_callback:  Optional callable(str) for progress messages.
        hide_zero_tax_cols: When True, hide G1 Tax / EWB Tax / EInv Tax columns
                            in the Dashboard sheet if all values are zero.
                            Pass True when the user ticks "Hide zero tax columns"
                            in the pre-reco options dialog.
                            # TODO (wiring): Wire to pre-reco checkbox in GUI.

    Returns:
        out_path (same value, for chaining).

    Raises:
        OSError: If out_path parent directory does not exist.
        Exception: openpyxl errors propagate — caller should catch and surface
                   a user-friendly message.

    Sheet order:
        1. Dashboard  — Source Coverage Matrix (first sheet; one-glance gap view)
        2. Summary    — stacked summary tables (section-wise G1, EWB, EInv, match)
        3. full_reco  — all reco rows, colour-coded
        4. G1_raw     — raw GSTR-1 rows
        5. EWB_raw    — raw EWB rows (with threshold populated)
        6. EINV_raw   — raw E-Invoice rows
        7. HSN_reco   — HSN aggregate comparison

    Notes:
        • All long-running work in this function is CPU-bound (DataFrame ops
          + openpyxl writes).  The GUI layer MUST call this from a background
          thread — never on the Tkinter UI thread.
          # TODO (wiring): Wrap call in threading.Thread or
          #   Application/utils/bg_task.py once integrated.
        • out_path.parent must already exist; this function does not create
          parent directories (matches existing export.py convention).
    """
    def _report(msg: str) -> None:
        if progress_callback:
            try:
                progress_callback(msg)
            except Exception:
                pass

    _report("GSTR-1 Reco Export: Building workbook…")

    out_path = Path(out_path)
    if not out_path.parent.exists():
        raise OSError(f"Output directory does not exist: {out_path.parent}")

    wb = Workbook()
    # Remove the default empty sheet created by Workbook()
    if wb.active:
        del wb[wb.active.title]  # type: ignore[arg-type]

    # ── Sheet 1: Dashboard ──────────────────────────────────────────────────
    _report("  Writing Dashboard sheet…")
    ws_dash = wb.create_sheet("Dashboard")
    try:
        _build_dashboard_sheet(ws_dash, reco, hide_zero_tax_cols=hide_zero_tax_cols)
    except Exception as exc:
        warnings.warn(f"Dashboard sheet: error — {exc}")
        ws_dash.append([f"Error building Dashboard: {exc}"])

    # ── Sheet 2: Summary ─────────────────────────────────────────────────────
    _report("  Writing Summary sheet…")
    ws_summary = wb.create_sheet("Summary")
    try:
        identity = summary_identity(export_metadata)
        _build_summary_sheet(ws_summary, reco, start_row=3 if identity else 1)
        if identity:
            write_reco_summary_header(ws_summary, identity, (export_metadata or {}).get("periods", ()), columns=ws_summary.max_column)
    except Exception as exc:
        warnings.warn(f"Summary sheet: error — {exc}")
        ws_summary.append([f"Error building Summary: {exc}"])

    # ── Sheet 3: full_reco ──────────────────────────────────────────────────
    _report("  Writing full_reco sheet…")
    ws_full = wb.create_sheet("full_reco")
    try:
        _build_full_reco_sheet(ws_full, reco)
    except Exception as exc:
        warnings.warn(f"full_reco sheet: error — {exc}")
        ws_full.append([f"Error building full_reco: {exc}"])

    # ── Sheet 4: G1_raw ───────────────────────────────────────────────────────
    _report("  Writing G1_raw sheet…")
    ws_g1 = wb.create_sheet("G1_raw")
    try:
        _write_raw_sheet(
            ws_g1,
            reco.g1_raw_rows,
            sheet_label="G1",
            apply_threshold=False,
            currency_col_names=[
                "document_value", "taxable_value",
                "igst", "cgst", "sgst", "cess",
                "nil_amount", "exempt_amount", "nongst_amount",
            ],
        )
    except Exception as exc:
        warnings.warn(f"G1_raw sheet: error — {exc}")
        ws_g1.append([f"Error building G1_raw: {exc}"])

    # ── Sheet 5: EWB_raw ──────────────────────────────────────────────────────
    _report("  Writing EWB_raw sheet…")
    ws_ewb = wb.create_sheet("EWB_raw")
    try:
        _write_raw_sheet(
            ws_ewb,
            reco.ewb_raw_rows,
            sheet_label="EWB",
            apply_threshold=True,   
            currency_col_names=[
                "document_value", "taxable_value", "cess",
                "EWB Threshold Value",
            ],
        )
    except Exception as exc:
        warnings.warn(f"EWB_raw sheet: error — {exc}")
        ws_ewb.append([f"Error building EWB_raw: {exc}"])

    # ── Sheet 6: EINV_raw ─────────────────────────────────────────────────────
    _report("  Writing EINV_raw sheet…")
    ws_einv = wb.create_sheet("EINV_raw")
    try:
        _write_raw_sheet(
            ws_einv,
            reco.einv_raw_rows,
            sheet_label="EINV",
            apply_threshold=False,
            currency_col_names=[
                "document_value", "taxable_value",
                "igst", "cgst", "sgst", "cess",
            ],
        )
    except Exception as exc:
        warnings.warn(f"EINV_raw sheet: error — {exc}")
        ws_einv.append([f"Error building EINV_raw: {exc}"])

    # ── Sheet 7: HSN_reco ─────────────────────────────────────────────────────
    _report("  Writing HSN_reco sheet…")
    ws_hsn = wb.create_sheet("HSN_reco")
    try:
        _build_hsn_reco_sheet(ws_hsn, reco)
    except Exception as exc:
        warnings.warn(f"HSN_reco sheet: error — {exc}")
        ws_hsn.append([f"Error building HSN_reco: {exc}"])

    # ── Save ──────────────────────────────────────────────────────────────────
    for sheet in (ws_full, ws_g1, ws_ewb, ws_einv, ws_hsn):
        for row in sheet.iter_rows():
            for cell in row:
                preserve_literal_cell(cell)
        apply_header_filter(sheet)
    _report(f"  Saving {out_path.name}…")
    expected = {"Dashboard", "Summary", "full_reco", "G1_raw", "EWB_raw", "EINV_raw", "HSN_reco"}
    with staged_export_workbook(out_path, expected_sheets=expected) as staged:
        save_export(wb, staged, 'reco', **(export_metadata or {}))
    _report(f"GSTR-1 Reco Export: Done — {out_path.name}")

    return out_path


# ===========================================================================
# SECTION 9: Filename / output path helpers
# ===========================================================================
#
#
def make_output_filename(
    gstin_folder: str,
    periods: List[str],
    *,
    date_tag: Optional[str] = None,
) -> str:
    """Build the next workbook filename using the shared export naming contract."""
    business_name = gstin_folder.partition("_")[2].replace("_", " ").strip()
    return reco_filename("GSTR-1 vs EWB vs E-Invoice Reco", _fy_tag_from_periods(periods), business_name, date_tag=date_tag)


def _fy_tag_from_periods(periods: List[str]) -> str:
    """Return the shared FY tag used by the rest of the export pipeline."""
    return filename_fy_tag(list(periods))


def resolve_output_path(
    out_dir: Path,
    gstin_folder: str,
    periods: List[str],
) -> Path:
    """Compute a non-colliding output path for the reco workbook."""
    out_dir = Path(out_dir)
    business_name = resolve_client_identity(out_dir.parent.parent, gstin_folder).display_name
    return next_named_reco_output(out_dir, "GSTR-1 vs EWB vs E-Invoice Reco", _fy_tag_from_periods(periods), business_name)
