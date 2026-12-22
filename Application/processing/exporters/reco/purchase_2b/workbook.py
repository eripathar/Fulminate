"""Purchase-vs-2B workbook rendering via shared exporter infrastructure."""

from __future__ import annotations
from Application.excel_metadata import excel_writer

import asyncio
from datetime import date, datetime
from pathlib import Path
from typing import Callable

import pandas as pd
from openpyxl.styles import Alignment, Border, Side
from openpyxl.cell.rich_text import CellRichText, TextBlock
from openpyxl.cell.text import InlineFont

from Application.processing.clients.identity import ClientIdentity
from Application.processing.exporters.common.capabilities import BackendFeature
from Application.processing.exporters.common.features import (
    add_full_row_fill_rules,
    add_full_row_font_rules,
    amount_column_indices,
    amount_number_format,
    apply_amount_number_format,
)
from Application.processing.exporters.common.openpyxl_renderer import (
    finalize_dataframe_sheet,
    resolve_openpyxl_backend,
    write_dataframe_sheet,
)
from Application.processing.exporters.common.layout import SheetOptions, apply_header_filter
from Application.processing.exporters.common.styles import (
    STATUS_FILL_EXACT,
    STATUS_FILL_MISMATCH,
    STATUS_FILL_PROBABLE,
    STATUS_FILL_SECONDARY_ONLY,
    STATUS_FILL_STRONG,
)
from Application.processing.exporters.common.timing import timed_export_phase
from Application.processing.reco.purchase_2b.prep_purchase import PurchaseRecoWorkbookPayload
from Application.processing.reco.purchase_2b.full_reco_rows import STATUS_BOOKS_ONLY, STATUS_TWO_B_ONLY
from Application.processing.reco.purchase_2b.trace_formatter import (
    DISPLAY_TIER_BOOKS_ONLY,
    DISPLAY_TIER_EXACT,
    DISPLAY_TIER_MISMATCH,
    DISPLAY_TIER_PROBABLE,
    DISPLAY_TIER_STRONG,
    DISPLAY_TIER_TWO_B_ONLY,
)
from Application.processing.exporters.returns.gstr2b_validation_sheet import write_gstr2b_validation_sheet
from Application.processing.exporters.returns.gstr2b_amendments import add_amendments_sheet
from Application.processing.exporters.returns.shared import append_amendment_columns

from .partywise_sheet_formulas import AT_RISK_COL
from .partywise_sheet_layout import finalize_purchase_partywise_sheet, write_purchase_partywise_sheet
from .books_raw_sheet import seed_books_raw_workbook
from .summary_sheet import finalize_purchase_summary_sheet, write_purchase_summary_sheet
from .text import build_export_full_reco, purchase_source_export

_EXPORT_LABEL = "Purchase Reco"
_TOP_ALIGNMENT = Alignment(vertical="top", wrap_text=False)
_TOP_WRAP_ALIGNMENT = Alignment(vertical="top", wrap_text=True)
_DEFAULT_DETAIL_ROW_HEIGHT = 15
_MAX_DETAIL_ROW_HEIGHT = _DEFAULT_DETAIL_ROW_HEIGHT * 2
_WHITE_GRID_SIDE = Side(style="thin", color="FFFFFF")
_WHITE_GRID_BORDER = Border(
    left=_WHITE_GRID_SIDE,
    right=_WHITE_GRID_SIDE,
    top=_WHITE_GRID_SIDE,
    bottom=_WHITE_GRID_SIDE,
)
_PURCHASE_STATUS_FILLS = {
    DISPLAY_TIER_EXACT: STATUS_FILL_EXACT,
    DISPLAY_TIER_STRONG: STATUS_FILL_STRONG,
    DISPLAY_TIER_PROBABLE: STATUS_FILL_PROBABLE,
    DISPLAY_TIER_MISMATCH: STATUS_FILL_MISMATCH,
    DISPLAY_TIER_BOOKS_ONLY: STATUS_FILL_MISMATCH,
    DISPLAY_TIER_TWO_B_ONLY: STATUS_FILL_SECONDARY_ONLY,
}
_RICH_TEXT_COLORS = {
    "document_type": "FF185FA5",
    "invoice_number": "FF534AB7",
    "invoice_value": "FF0F6E56",
    "taxable_value": "FFD85A30",
    "tax": "FF993556",
    "invoice_date": "FF854F0B",
}
_RICH_TEXT_BOLD = InlineFont(b=True)
_RICH_TEXT_VALUE_FONTS = {key: InlineFont(color=value) for key, value in _RICH_TEXT_COLORS.items()}
_RICH_TEXT_BOLD_VALUE_FONTS = {key: InlineFont(b=True, color=value) for key, value in _RICH_TEXT_COLORS.items()}


def write_purchase_workbook_impl(
    *,
    payload: PurchaseRecoWorkbookPayload,
    out_path: Path,
    progress_callback: Callable[[str], None] | None = None,
    stop_callback: Callable[[], bool] | None = None,
    export_metadata: dict | None = None,
    purchase_identity: ClientIdentity | None = None,
) -> Path:
    backend_name = _backend_name()
    with timed_export_phase(_EXPORT_LABEL, backend_name, "total export", progress_callback=progress_callback):
        _raise_if_cancelled(stop_callback)
        has_books_raw = seed_books_raw_workbook(payload, out_path)
        writer_options = {
            "engine": "openpyxl",
            "date_format": "DD-MM-YYYY",
            "datetime_format": "DD-MM-YYYY",
        }
        if has_books_raw:
            writer_options.update({"mode": "a", "if_sheet_exists": "new"})
        writer = excel_writer(out_path, 'reco', metadata=export_metadata, **writer_options)
        try:
            written = write_purchase_sheets(
                writer, payload, progress_callback=progress_callback, stop_callback=stop_callback,
                periods=(export_metadata or {}).get("periods", ()), purchase_identity=purchase_identity,
            )
            if has_books_raw:
                ws_books_raw = writer.book["books_raw"]
                writer.book._sheets.remove(ws_books_raw)
                writer.book._sheets.insert(writer.book._sheets.index(written["books"]) + 1, ws_books_raw)
            _raise_if_cancelled(stop_callback)
            with timed_export_phase(_EXPORT_LABEL, backend_name, "save workbook", progress_callback=progress_callback):
                writer.close()
        finally:
            if getattr(writer, "_handles", None) is not None and not writer._handles.handle.closed:
                writer.close()
    return Path(out_path)


def write_purchase_sheets(
    writer: pd.ExcelWriter,
    payload: PurchaseRecoWorkbookPayload,
    *,
    progress_callback: Callable[[str], None] | None = None,
    stop_callback: Callable[[], bool] | None = None,
    periods=(),
    purchase_identity: ClientIdentity | None = None,
) -> dict[str, object]:
    """Write the comparison sheets into an open writer, which may already hold other sheets; nothing is saved."""
    backend_name = _backend_name()
    formatting = payload.excel_formatting
    amount_options = dict(negative_format=formatting.negative_amount_format, negatives_in_red=formatting.negative_amounts_in_red)
    amount_format = amount_number_format(**amount_options)
    ungrouped_amount_format = amount_number_format(**amount_options, base="0.00")
    with timed_export_phase(_EXPORT_LABEL, backend_name, "build export dataframe", progress_callback=progress_callback):
        export_full_reco = build_export_full_reco(payload.full_reco, show_match_step=payload.show_match_step, show_algo_score=payload.show_algo_score, show_suggested_3b=payload.show_suggested_3b, purchase_document_columns=payload.purchase_document_columns, annual_8a_export=payload.annual_8a_export)
    _raise_if_cancelled(stop_callback)
    books, two_b = payload.books, payload.two_b_conso
    if payload.purchase_document_columns or payload.annual_8a_export:
        books = purchase_source_export(books)
        two_b = purchase_source_export(two_b)
        two_b = append_amendment_columns(two_b, two_b, hide_empty=payload.hide_empty_amendment_columns)
    with timed_export_phase(_EXPORT_LABEL, backend_name, "write Summary", progress_callback=progress_callback):
        ws_summary = write_purchase_summary_sheet(
            writer,
            export_full_reco,
            books_source=books,
            two_b_source=two_b, two_b_tax_warning=payload.two_b_tax_warning,
            identity=purchase_identity, periods=periods, annual_8a_export=payload.annual_8a_export,
        )
        apply_amount_number_format(ws_summary, range(3, 7), amount_format, start_row=5)
    ws_partywise = None
    if payload.partywise_reco_mode != "do_not_create":
        with timed_export_phase(_EXPORT_LABEL, backend_name, "write Partywise", progress_callback=progress_callback):
            ws_partywise = write_purchase_partywise_sheet(
                writer, export_full_reco, mode=payload.partywise_reco_mode,
                source_names=payload.partywise_source_names, review_labels=payload.purchase_document_columns,
                annual_8a=payload.annual_8a_export,
            )
            apply_amount_number_format(ws_partywise, (4, 5, 6, AT_RISK_COL), amount_format, start_row=5)
    with timed_export_phase(_EXPORT_LABEL, backend_name, "write full_reco", progress_callback=progress_callback):
        ws_full = write_dataframe_sheet(writer, export_full_reco, sheet_name="full_reco", literal_text=True, amount_format=amount_format)
    with timed_export_phase(_EXPORT_LABEL, backend_name, "write 2b_conso", progress_callback=progress_callback):
        ws_two_b = write_dataframe_sheet(writer, two_b, sheet_name="2b_conso", literal_text=True, amount_format=amount_format)
        _apply_export_date_format(ws_two_b, two_b)
        apply_header_filter(ws_two_b)
    with timed_export_phase(_EXPORT_LABEL, backend_name, "write books", progress_callback=progress_callback):
        ws_books = write_dataframe_sheet(writer, books, sheet_name="books", literal_text=True, amount_format=amount_format)
        _apply_export_date_format(ws_books, books)
        apply_header_filter(ws_books)
    if payload.unmatched_sheets_mode in {"separate", "both"} or (payload.unmatched_sheets_mode is None and payload.include_source_only_sheets):
        for source, status, sheet_name in (
            (books, STATUS_BOOKS_ONLY, "In books, not in 2B"),
            (payload.two_b_conso, STATUS_TWO_B_ONLY, "In 2B, not in books"),
        ):
            source_only = source.loc[source["Match Status"].eq(status)].drop(columns=["Matched To"] if payload.purchase_document_columns else [], errors="ignore")
            if (payload.purchase_document_columns or payload.annual_8a_export) and status == STATUS_TWO_B_ONLY:
                source_only = purchase_source_export(source_only)
                source_only = append_amendment_columns(source_only, source_only, hide_empty=payload.hide_empty_amendment_columns)
            ws = write_dataframe_sheet(writer, source_only, sheet_name=sheet_name, literal_text=True, amount_format=amount_format)
            _apply_export_date_format(ws, source_only)
            _apply_autofilter(ws)
            finalize_dataframe_sheet(ws, source_only, options=SheetOptions(hide_gridlines=True), include_default_width_overrides=False)
    if payload.unmatched_sheets_mode in {"combined", "both"}:
        columns = [*(["Audit Note"] if payload.annual_8a_export else []), "Supplier GSTIN", "Supplier name", "Document type", "Invoice number", "Invoice Date", "Taxable value", "Invoice Value", "IGST", "CGST", "SGST", "Cess", *(["Total Tax"] if payload.purchase_document_columns and "Total Tax" in books else []), "Prologue Note"]
        frames = []
        for source, status, label in ((books, STATUS_BOOKS_ONLY, "Books"), (payload.two_b_conso, STATUS_TWO_B_ONLY, "2B")):
            source_only = source.loc[source["Match Status"].eq(status)]
            rows = source_only.reindex(columns=columns).copy()
            if (payload.purchase_document_columns or payload.annual_8a_export) and status == STATUS_TWO_B_ONLY:
                rows = append_amendment_columns(rows, source_only, hide_empty=payload.hide_empty_amendment_columns)
            rows.insert(int(payload.annual_8a_export), "Source", label)
            frames.append(rows)
        _write_unmatched_sheet(writer, pd.concat(frames, ignore_index=True).fillna(""), amount_format)
    elif payload.unmatched_sheets_mode is None and payload.unmatched is not None:
        with timed_export_phase(_EXPORT_LABEL, backend_name, "write unmatched", progress_callback=progress_callback):
            _write_unmatched_sheet(writer, payload.unmatched, amount_format)
    if payload.validation_rows is not None:
        with timed_export_phase(_EXPORT_LABEL, backend_name, "write 2B_Validation", progress_callback=progress_callback):
            write_gstr2b_validation_sheet(
                writer,
                payload.validation_rows,
                write_detail_formulas=False,
                amount_format=ungrouped_amount_format,
            )
    if payload.amendment_audit_rows:
        with timed_export_phase(_EXPORT_LABEL, backend_name, "write Amendments", progress_callback=progress_callback):
            add_amendments_sheet(writer.book, payload.amendment_audit_rows, amount_format=ungrouped_amount_format)
    if payload.missing_coverage_periods:
        coverage = writer.book.create_sheet("Coverage")
        coverage.append(["Partial reconciliation", "Rows without a return cannot be checked for a match."])
        coverage.append(["Missing GSTR-2B periods (MMYYYY)"])
        for period in payload.missing_coverage_periods:
            coverage.append([period])
        coverage.column_dimensions["A"].width = 37
        coverage.column_dimensions["B"].width = 60
    with timed_export_phase(_EXPORT_LABEL, backend_name, "apply filter", progress_callback=progress_callback):
        _apply_autofilter(ws_full)
    with timed_export_phase(_EXPORT_LABEL, backend_name, "apply status formatting", progress_callback=progress_callback):
        _apply_status_formatting(ws_full, formatting.match_status_color_scope)
        _apply_orange_flag_rules(
            ws_full, amount_column_indices(export_full_reco.columns) if formatting.negative_amounts_in_red == "on" else (),
        )
    with timed_export_phase(_EXPORT_LABEL, backend_name, "finalize Summary layout", progress_callback=progress_callback):
        finalize_purchase_summary_sheet(ws_summary)
    if ws_partywise is not None:
        with timed_export_phase(_EXPORT_LABEL, backend_name, "finalize Partywise layout", progress_callback=progress_callback):
            finalize_purchase_partywise_sheet(ws_partywise)
    with timed_export_phase(_EXPORT_LABEL, backend_name, "finalize full_reco layout", progress_callback=progress_callback):
        finalize_dataframe_sheet(
            ws_full,
            export_full_reco,
            options=SheetOptions(hide_gridlines=False),
            include_default_width_overrides=False,
        )
        _apply_white_gridlines(ws_full)
        _apply_detail_column_alignment(ws_full)
    if payload.variance_color_mode == "default_colors":
        with timed_export_phase(_EXPORT_LABEL, backend_name, "Applying Variances rich-text colours...", progress_callback=progress_callback):
            _apply_variances_rich_text(ws_full)
    with timed_export_phase(_EXPORT_LABEL, backend_name, "finalize 2b_conso layout", progress_callback=progress_callback):
        finalize_dataframe_sheet(ws_two_b, two_b, options=SheetOptions(hide_gridlines=True), include_default_width_overrides=False)
    with timed_export_phase(_EXPORT_LABEL, backend_name, "finalize books layout", progress_callback=progress_callback):
        finalize_dataframe_sheet(ws_books, books, options=SheetOptions(hide_gridlines=True), include_default_width_overrides=False)
    return {"Summary": ws_summary, "full_reco": ws_full, "2b_conso": ws_two_b, "books": ws_books}


def _backend_name() -> str:
    backend = resolve_openpyxl_backend(
        required_features=(
            BackendFeature.FORMULAS,
            BackendFeature.CONDITIONAL_FORMATTING,
            BackendFeature.FREEZE_PANES,
            BackendFeature.WIDTHS,
            BackendFeature.SHEET_ORDER,
        ),
    )
    return backend.resolved_backend.value


def _apply_status_formatting(ws_full, scope: str) -> None:
    header = {str(ws_full.cell(row=1, column=column).value or "").strip(): column for column in range(1, ws_full.max_column + 1)}
    tier_column = header.get("Match Status", header.get("Algo Tier"))
    if not tier_column:
        return
    add_full_row_fill_rules(
        ws_full,
        start_row=2,
        end_row=ws_full.max_row,
        end_column=ws_full.max_column,
        status_column=tier_column,
        fill_by_status=_PURCHASE_STATUS_FILLS,
        scope=scope,
    )


def _apply_orange_flag_rules(ws_full, skip_negative_columns: tuple[int, ...]) -> None:
    if ws_full.max_row < 2 or ws_full.max_column < 1:
        return
    header = {str(ws_full.cell(row=1, column=col).value or "").strip(): col for col in range(1, ws_full.max_column + 1)}
    from openpyxl.styles import Font as _Font
    orange_font = _Font(bold=True, color="FF833C00")
    add_full_row_font_rules(
        ws_full,
        start_row=2,
        end_row=ws_full.max_row,
        end_column=ws_full.max_column,
        column_index_by_name=header,
        font_rules=[
            ("2B RCM", "Y", orange_font),
            ("2B ITC Avail", "N", orange_font),
        ],
        skip_negative_columns=skip_negative_columns,
    )


def _apply_autofilter(ws_full) -> None:
    if ws_full.max_row < 1 or ws_full.max_column < 1:
        return
    ws_full.auto_filter.ref = f"A1:{ws_full.cell(row=ws_full.max_row, column=ws_full.max_column).coordinate}"


def _apply_detail_column_alignment(ws_full) -> None:
    header = {str(ws_full.cell(row=1, column=column).value or "").strip(): column for column in range(1, ws_full.max_column + 1)}
    matches_index = header.get("Matches")
    variances_index = header.get("Variances")
    for row in range(2, ws_full.max_row + 1):
        if matches_index:
            ws_full.cell(row=row, column=matches_index).alignment = _TOP_ALIGNMENT
        if variances_index:
            ws_full.cell(row=row, column=variances_index).alignment = _TOP_WRAP_ALIGNMENT
            if str(ws_full.cell(row=row, column=variances_index).value or "").strip():
                ws_full.row_dimensions[row].height = _MAX_DETAIL_ROW_HEIGHT


def _apply_variances_rich_text(ws_full) -> None:
    header = {str(ws_full.cell(row=1, column=column).value or "").strip(): column for column in range(1, ws_full.max_column + 1)}
    variances_index = header.get("Variances")
    if not variances_index:
        return
    for row in range(2, ws_full.max_row + 1):
        cell = ws_full.cell(row=row, column=variances_index)
        value = str(cell.value or "")
        if value.strip():
            cell.value = _build_variances_rich_text(value)


def _build_variances_rich_text(value: str) -> CellRichText:
    if value.startswith("2B:    "):
        return CellRichText(_build_variances_rich_line(value, "2B:    ", bold=True))
    books_line, separator, two_b_line = value.partition("\n")
    parts = _build_variances_rich_line(books_line, "Books: ", bold=False)
    if separator:
        _append_line_break(parts)
        parts.extend(_build_variances_rich_line(two_b_line, "2B:    ", bold=True))
    return CellRichText(parts)


def _append_line_break(parts: list[str | TextBlock]) -> None:
    """Keep the line break inside the preceding rich-text run for Excel."""
    if not parts:
        parts.append("\n")
        return
    last = parts[-1]
    if isinstance(last, TextBlock):
        parts[-1] = TextBlock(last.font, f"{last.text}\n")
    else:
        parts[-1] = f"{last}\n"


def _build_variances_rich_line(line: str, prefix: str, *, bold: bool) -> list[str | TextBlock]:
    if not line.startswith(prefix):
        return [_rich_text_block(line, None, bold)]
    parts: list[str | TextBlock] = [_rich_text_block(prefix, None, bold)]
    for index, token in enumerate(line[len(prefix):].split(" | ")):
        if index:
            parts.append(_rich_text_block(" | ", None, bold))
        parts.extend(_build_variances_rich_token(token, bold=bold))
    return parts


def _build_variances_rich_token(token: str, *, bold: bool) -> list[str | TextBlock]:
    for label, color_key in (
        ("Doc. Type ", "document_type"),
        ("Inv. No. ", "invoice_number"),
        ("Inv. Val.: ", "invoice_value"),
        ("Taxbl. Val.: ", "taxable_value"),
        ("IGST: ", "tax"),
        ("CGST: ", "tax"),
        ("SGST: ", "tax"),
        ("Cess: ", "tax"),
        ("Inv. Dt. ", "invoice_date"),
    ):
        if token.startswith(label):
            return [_rich_text_block(label, None, bold), _rich_text_block(token[len(label):], color_key, bold)]
    return [_rich_text_block(token, None, bold)]


def _rich_text_block(text: str, color_key: str | None, bold: bool) -> str | TextBlock:
    if not bold and color_key is None:
        return text
    font = (
        _RICH_TEXT_BOLD_VALUE_FONTS[color_key]
        if bold and color_key is not None
        else _RICH_TEXT_VALUE_FONTS[color_key]
        if color_key is not None
        else _RICH_TEXT_BOLD
    )
    return TextBlock(font, text)


def _apply_export_date_format(worksheet, dataframe: pd.DataFrame) -> None:
    for column_index, column_name in enumerate(dataframe.columns, start=1):
        if str(column_name).strip().lower() not in {"invoice date", "original document date"}:
            continue
        for row_index in range(2, worksheet.max_row + 1):
            cell = worksheet.cell(row=row_index, column=column_index)
            if isinstance(cell.value, (date, datetime)):
                cell.number_format = "DD-MM-YYYY"


def _apply_white_gridlines(ws_full) -> None:
    for row in ws_full.iter_rows(min_row=1, max_row=ws_full.max_row, min_col=1, max_col=ws_full.max_column):
        for cell in row:
            cell.border = _WHITE_GRID_BORDER


def _raise_if_cancelled(stop_callback: Callable[[], bool] | None) -> None:
    if stop_callback and stop_callback():
        raise asyncio.CancelledError("Reco cancelled by user")


_EXTRA_SHEET_COL_WIDTH = 18.0


def _write_unmatched_sheet(writer: pd.ExcelWriter, df: pd.DataFrame, amount_format: str) -> None:
    ws = write_dataframe_sheet(writer, df, sheet_name="unmatched", literal_text=True, amount_format=amount_format)
    _apply_export_date_format(ws, df)
    ws.freeze_panes = "A2"
    _apply_autofilter(ws)
    for col_idx in range(1, ws.max_column + 1):
        ws.column_dimensions[ws.cell(1, col_idx).column_letter].width = _EXTRA_SHEET_COL_WIDTH
