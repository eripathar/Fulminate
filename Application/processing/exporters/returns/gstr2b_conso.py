from __future__ import annotations
from Application.excel_metadata import excel_writer
from Application.processing.conso.gstr3b_filed import load_filed_other_itc
from Application.processing.exporters.common.openpyxl_renderer import write_dataframe_sheet
from Application.processing.source_files.read_files import raw_file_run, source_worker



import concurrent.futures
import json
import os
from datetime import datetime
from pathlib import Path

from typing import Callable, Dict, List, Mapping, Optional, Sequence, Tuple, Union, cast


import pandas as pd
from openpyxl.utils import get_column_letter
from loguru import logger



from Application.processing.validation.two_b_vs_three_b import (
    THREADS as _DEFAULT_EXPORT_THREADS,

    TwoBComponents,

    build_validation_rows,
    extract_b2ba_supplier_summaries,
)



from .gstr2b_rows import (
    _apply_amendment_logic_to_rows,
    _compute_2b_b2b_breakdowns,
    _compute_2b_oth_totals,
    _extract_2b_all_other_itc_components_from_itcsumm,


    _flatten_gstr2b_conso_rows,
    flatten_gstr2b_conso_rows_with_diagnostics,

    _format_period,

    _round2,

)
from .gstr2b_amendments import (
    add_amendments_sheet,
    apply_conso_table_format,
    normalize_amendment_mode,
    project_amendments,
)
from .gstr2b_validation_projection import (
    UNVERIFIED_AMENDMENT_MOVEMENT, apply_b2ba_summary_support,
    exclude_unverified_amendment_movements, projected_line_totals,
)
from .gstr2b_validation_sheet import write_gstr2b_validation_sheet
from .gstr2b_b2ba_controls import (
    apply_zero_summary_adapter,
    b2ba_structural_status,
    extract_b2ba_summary_groups,
)
from .conso_first_row_summary import add_first_row_subtotal
from .gstr2b_slicers import add_type_slicer
from .shared import (
    GSTR2B_AMENDMENT_COLUMNS,
    GSTR2B_CONSO_FRONT_COLS,
    append_amendment_columns,
    _apply_standard_header_alignment,
    _autofit_columns,
    _filename_fy_tag,
    _highlight_validation_matches,
    _next_export_path,
    _period_sort_key,
    consos_dir,
    extract_gstin_from_folder,
    find_gstr2b_json_sets,
    load_gstr2b_json_set,
)


def _parse_error(period: str) -> dict:
    return {"severity": "warning", "code": "parse_error", "period": period, "section": "", "field": "", "source_reference": "", "affected_rows": 0, "message": "GSTR 2B data for this period could not be parsed and was excluded. This output is incomplete."}


def _format_collection_summary(month_abbr: str, rows: List[dict], diagnostics: List[dict]) -> str:
    """Build a safe progress message for both Conso export and row collection."""
    skipped = sum(int(item.get("affected_rows") or 0) for item in diagnostics if item.get("code") == "invalid_numeric_value")
    unsupported = sum(1 for item in diagnostics if item.get("code") == "unsupported_nonempty_section")
    suffix = f" | skipped={skipped} | unsupported_sections={unsupported}" if diagnostics else ""
    return f"2B rows: {month_abbr} | rows={len(rows)}{suffix}"


@raw_file_run
def export_gstr2b_conso(
    base_dir: Path,

    gstin_folder: str,

    periods: List[str],

    progress_callback: Optional[Callable[[str], None]] = None,

    *,

    db_path: Optional[Path] = None,

    source: str = "auto",  # auto | db | filesystem

    return_source: bool = False,

    hide_zero_rows: bool = False,
    hide_cess_column: bool = False,
    amendment_mode: str = "final",
    amendment_trace_rows: Sequence[Mapping[str, object]] = (),
    searched_amendment_periods: Sequence[str] = (),
    output_path_callback: Optional[Callable[[Path], None]] = None,
    include_first_row_subtotals: bool = False,
    include_type_slicer: bool = False,
    hide_empty_amendment_columns: bool = True,
    filed_3b_root: Path | None = None,
    sysgen_records=None,
    validation_result=None,
) -> Union[Optional[Path], Tuple[Optional[Path], str]]:
    """Create 2B Conso workbook:



    - Sheet 1: single consolidated 2B rows across all docdata sections

    - Sheet 2: 2B Validation (month-wise 4A5 breakdown + totals + difference)

    """



    source = "filesystem"  # Legacy DB aliases now select authoritative originals.
    def _report(msg: str):

        logger.info(msg)

        if progress_callback:

            progress_callback(msg)

    sorted_periods = sorted(periods, key=_period_sort_key)

    conso_dir = consos_dir(base_dir, gstin_folder)

    conso_dir.mkdir(parents=True, exist_ok=True)



    fy_tag = _filename_fy_tag(sorted_periods)

    date_tag = datetime.now().strftime("%d%m%Y")



    gstin = extract_gstin_from_folder(gstin_folder)

    payloads_2b = None

    payloads_3b = None

    db_label = None




    files_2b = find_gstr2b_json_sets(base_dir, gstin_folder, sorted_periods, complete_only=True) if source != "db" else {}
    filed_by_period = load_filed_other_itc(filed_3b_root, gstin_folder, sorted_periods) if filed_3b_root is not None else None

    if sysgen_records is None:
        from Application.processing.conso.sysgen_preflight import preflight_sysgen
        sysgen_records = preflight_sysgen(base_dir, gstin_folder, sorted_periods, progress_callback)

    # Source report for the filesystem originals.

    db_hits = 0

    fs_hits = 0

    fs_hits = len(sorted_periods)



    conso_source_desc = "filesystem"

    _report(f"2B Conso: Source: {conso_source_desc}")



    all_rows: List[dict] = []

    all_diagnostics: List[dict] = []

    validation_context: Dict[str, Dict[str, object]] = {}



    def _max_workers_for(n: int) -> int:

        if n <= 1:

            return 1

        env = os.getenv("GSTR_EXPORT_THREADS")

        if env:

            try:

                return max(1, min(int(env), n))

            except Exception:

                pass

        try:

            return max(1, min(int(_DEFAULT_EXPORT_THREADS), n))

        except Exception:

            return min(4, n)



    max_workers = _max_workers_for(len(sorted_periods))

    if max_workers > 1:

        _report(f"2B Conso: Processing {len(sorted_periods)} period(s) with {max_workers} thread(s)...")



    def _process_one_period(period: str):

        month_abbr = _format_period(period)



        fp_2b = files_2b.get(period)

        period_rows: List[dict] = []
        period_diagnostics: List[dict] = []

        two_b_comp = None
        raw_2b: dict = {}
        if fp_2b:

            try:

                raw_2b = load_gstr2b_json_set(fp_2b, period=period)
                _compute_2b_b2b_breakdowns(raw_2b, period)  # keep side computations for diagnostics

                two_b_comp = _extract_2b_all_other_itc_components_from_itcsumm(raw_2b)

                flattened = flatten_gstr2b_conso_rows_with_diagnostics(raw_2b, period)
                period_rows = flattened.rows
                period_diagnostics = [item.__dict__ for item in flattened.diagnostics]

                msg_2b = f"2B Conso: {month_abbr} | 2B rows={len(period_rows)} | diagnostics={len(period_diagnostics)}"

            except Exception:

                msg_2b = f"2B Conso: {month_abbr} | parse error; this output is incomplete."

                logger.exception(f"Failed parsing 2B JSON set for {period}: {fp_2b}")
                period_rows, period_diagnostics = [], [_parse_error(period)]

                two_b_comp = None

        else:

            msg_2b = f"2B Conso: {month_abbr} | 2B file missing"



        # 2B numbers (preferred: itcsumm-based; fallback: row totals only)

        if two_b_comp is None:

            net_from_rows = {k: _round2(v) for k, v in _compute_2b_oth_totals(period_rows).items()}

            two_b_for_sheet = TwoBComponents(

                b2b={"Taxable": 0.0, "IGST": 0.0, "CGST": 0.0, "SGST": 0.0, "Cess": 0.0},

                b2ba={"Taxable": 0.0, "IGST": 0.0, "CGST": 0.0, "SGST": 0.0, "Cess": 0.0},

                cdnr={"Taxable": 0.0, "IGST": 0.0, "CGST": 0.0, "SGST": 0.0, "Cess": 0.0},

                cdnra={"Taxable": 0.0, "IGST": 0.0, "CGST": 0.0, "SGST": 0.0, "Cess": 0.0},

                net=net_from_rows,

            )

        else:

            two_b_for_sheet = two_b_comp



        three_b_net = {}
        three_b_source = "missing"
        record = sysgen_records.get(period)
        month = datetime.strptime(period, "%m%Y").strftime("%b %Y")
        msg_3b = f"{month} SysGen file missing"
        if record is not None:
            if record.preparation_status == "identity_mismatch":
                three_b_source = "sysgen_identity_mismatch"
                msg_3b = f"{month} PDF identity does not match the selected SysGen return"
            elif record.sysgen is None:
                three_b_source = "sysgen_preparation_required"
                msg_3b = f"{month} SysGen preparation required. Use Rescan files in Downloads."
            else:
                row_d = record.sysgen.amounts("4a5_d")
                if row_d is not None and len(row_d) == 4:
                    three_b_net = {key: float(value) for key, value in row_d.items()}
                    three_b_source = "sysgen_pdf"
                    msg_3b = f"{month} SysGen validation ready"
                else:
                    three_b_source = "sysgen_pdf_parse_error"
                    msg_3b = f"{month} SysGen 4A(5) net row is incomplete"

        msgs = [msg_2b]

        if msg_3b:

            msgs.append(msg_3b)

        ctx = {
            "two_b": two_b_for_sheet,
            "two_b_ready": bool(raw_2b) and not any(item.get("code") == "parse_error" for item in period_diagnostics),
            "has_b2ba_period_summary": two_b_comp is not None,
            "three_b_net": dict(three_b_net),
            "three_b_source": three_b_source,
            "b2ba_supplier_summaries": extract_b2ba_supplier_summaries(raw_2b),
            "b2ba_summary_groups": extract_b2ba_summary_groups(raw_2b),
        }

        return period, period_rows, period_diagnostics, ctx, msgs



    per_period_conso: Dict[str, List[dict]] = {}



    if max_workers == 1:

        for period in sorted_periods:

            period, period_rows, period_diagnostics, ctx, msgs = _process_one_period(period)

            for m in msgs:

                _report(m)

            per_period_conso[period] = period_rows
            all_diagnostics.extend(period_diagnostics)

            validation_context[period] = ctx

    else:

        with concurrent.futures.ThreadPoolExecutor(max_workers=max_workers) as ex:

            future_to_period = {ex.submit(source_worker(_process_one_period), period): period for period in sorted_periods}

            for fut in concurrent.futures.as_completed(future_to_period):

                try:

                    period, period_rows, period_diagnostics, ctx, msgs = fut.result()

                    for m in msgs:

                        _report(m)

                    per_period_conso[period] = period_rows
                    all_diagnostics.extend(period_diagnostics)

                    validation_context[period] = ctx

                except Exception as exc:

                    period = future_to_period[fut]

                    month_abbr = _format_period(period)

                    _report(f"2B Conso: {month_abbr} | Error: {exc}")

                    logger.exception(f"2B Conso worker failed for period {period}")

                    per_period_conso[period] = []

                    validation_context[period] = {

                        "two_b": None,

                        "three_b_net": {"IGST": 0.0, "CGST": 0.0, "SGST": 0.0, "Cess": 0.0},

                        "three_b_source": "error",

                    }



    # Merge in period order to keep workbook stable.

    for period in sorted_periods:

        all_rows.extend(per_period_conso.get(period, []))



    try:

        all_rows = _apply_amendment_logic_to_rows(all_rows)

    except Exception as exc:

        logger.debug(f"2B Conso amendment enrichment skipped: {exc}")



    if not sorted_periods:
        _report("2B Conso: No data to export")

        if return_source:

            return None, conso_source_desc

        return None



    out_path = _next_export_path(conso_dir, "GSTR2B_Conso", fy_tag, date_tag)
    if output_path_callback:
        output_path_callback(out_path)

    amendment_mode = normalize_amendment_mode(amendment_mode)
    projection = project_amendments(
        all_rows, amendment_mode=amendment_mode, trace_rows=amendment_trace_rows,
        searched_periods=searched_amendment_periods, monthly_validation=True,
    )
    if projection.wip_periods:
        _report(
            "2B Conso: Amendment WIP in "
            + ", ".join(projection.wip_periods)
            + "; those periods are excluded from the matched claim."
        )
    apply_b2ba_summary_support(
        projection.conso_rows,
        projection.amendment_rows,
        {
            period: cast(
                Optional[Dict[str, Dict[str, float]]],
                (validation_context.get(period) or {}).get("b2ba_supplier_summaries"),
            )
            for period in sorted_periods
        }, amendment_mode=amendment_mode,
    )
    apply_zero_summary_adapter(
        projection.conso_rows,
        projection.amendment_rows,
        {
            period: cast(
                Optional[Dict[tuple[str, str], Dict[str, float]]],
                (validation_context.get(period) or {}).get("b2ba_summary_groups"),
            )
            for period in sorted_periods
        },
    )
    validation_rows = []
    pending_periods = exclude_unverified_amendment_movements(projection.conso_rows, projection.amendment_rows)
    projected_totals = projected_line_totals(projection.conso_rows, projection.amendment_rows)
    for period in sorted_periods:
        ctx = validation_context.get(period) or {}
        two_b = cast(Optional[TwoBComponents], ctx.get("two_b"))
        b2ba_status = b2ba_structural_status(
            [row for row in projection.conso_rows if str(row.get("Period") or "") == period],
            [row for row in projection.amendment_rows if str(row.get("Period") or "") == period],
            cast(Optional[Dict[tuple[str, str], Dict[str, float]]], ctx.get("b2ba_summary_groups")),
            period_summary=two_b.b2ba if two_b is not None and bool(ctx.get("has_b2ba_period_summary")) else None,
        )
        period_rows = build_validation_rows(
            period=period,
            two_b=two_b,
            three_b_net=cast(Dict[str, float], ctx.get("three_b_net") or {}),
            three_b_source=str(ctx.get("three_b_source") or "error"),
            two_b_line_totals=projected_totals.get(period, {}) if ctx.get("two_b_ready") else None,
            b2ba_control_status=UNVERIFIED_AMENDMENT_MOVEMENT if period in pending_periods else b2ba_status,
        )
        if filed_by_period is not None:
            period_rows[-1]["filed_two_b_ready"] = bool(ctx.get("two_b_ready"))
            period_rows[-1]["filed_review"] = period in pending_periods or period in projection.wip_periods
        validation_rows.extend(period_rows)
    export_front_cols = ["type" if column == "source" else column for column in GSTR2B_CONSO_FRONT_COLS]
    if validation_result is not None:
        from .gstr2b_validation_sheet import summarize_validation_values
        validation_result.update(summarize_validation_values(validation_rows))
    df_conso = pd.DataFrame(projection.conso_rows) if projection.conso_rows else pd.DataFrame(columns=export_front_cols)
    front_cols = [column for column in export_front_cols if column not in GSTR2B_AMENDMENT_COLUMNS]
    additional_cols = sorted(
        (column for column in df_conso if column not in front_cols and column not in GSTR2B_AMENDMENT_COLUMNS and column != "_invoice_value_provenance"),
        key=str.lower,
    )
    df_conso = append_amendment_columns(
        df_conso.reindex(columns=front_cols + additional_cols), df_conso, hide_empty=hide_empty_amendment_columns,
    )

    with excel_writer(out_path, 'conso', metadata=dict(base_dir=base_dir, folder=gstin_folder, periods=periods), engine="openpyxl") as writer:

        ws_conso = write_dataframe_sheet(writer, df_conso, sheet_name="2B_Conso", literal_text=True)
        ws_val = write_gstr2b_validation_sheet(
            writer,
            validation_rows,
            hide_cess_column=hide_cess_column,
            has_amendments=projection.has_amendments,
            filed_by_period=filed_by_period,
            write_detail_formulas=filed_by_period is None or bool(projection.conso_rows),
        )














        for header in ws_conso[1]:
            if header.value not in {"Invoice Date", "Original document date"}:
                continue
            for (cell,) in ws_conso.iter_rows(min_row=2, min_col=header.column, max_col=header.column):
                if isinstance(cell.value, str) and cell.value.strip():
                    for pattern in ("%d-%m-%Y", "%d/%m/%Y", "%Y-%m-%d", "%Y/%m/%d", "%d.%m.%Y"):
                        try:
                            cell.value = datetime.strptime(cell.value.strip(), pattern).date()
                        except ValueError:
                            continue
                        break
                if cell.data_type == "d":
                    cell.number_format = "DD-MM-YYYY"



        # Fixed widths (approx): 250px ~ 36, 40px ~ 6

        _autofit_columns(

            ws_conso,

            fixed_widths={

                "Supplier name": 36.0,

                "Document type": 6.0,

                "type": 6.0,
            },

        )





        _apply_standard_header_alignment(ws_conso)
        if include_first_row_subtotals:
            add_first_row_subtotal(
                ws_conso,
                amount_headers=("Taxable value", "IGST", "CGST", "SGST", "Cess", "Invoice Value"),
                label="Total",
            )
        header_row = 2 if include_first_row_subtotals else 1
        if include_type_slicer:
            ws_conso.move_range(
                f"A1:{get_column_letter(ws_conso.max_column)}{ws_conso.max_row}",
                rows=3 if include_first_row_subtotals else 4,
            )
            header_row = 5
        apply_conso_table_format(ws_conso, header_row=header_row)
        if all_diagnostics:
            diagnostic_columns = ["period", "section", "field", "code", "source_reference", "affected_rows", "message"]
            diagnostic_frame = pd.DataFrame(all_diagnostics).reindex(columns=diagnostic_columns)
            diagnostic_frame.columns = ["Period", "Section", "Field", "Code", "Source Reference", "Affected Rows", "Message"]
            ws_diagnostics = write_dataframe_sheet(writer, diagnostic_frame, sheet_name="2B_Diagnostics", literal_text=True)
            _autofit_columns(ws_diagnostics, fixed_widths={"Source Reference": 28.0, "Message": 52.0})
            _apply_standard_header_alignment(ws_diagnostics)
        add_amendments_sheet(writer.book, projection.amendment_rows)
    if include_type_slicer:
        add_type_slicer(out_path)

    _report(

        f"2B Conso: Saved {out_path.name} (rows={len(df_conso)}, validation_rows={len(validation_rows)})"
        f" | Source: {conso_source_desc}"

    )

    if return_source:

        return out_path, conso_source_desc

    return out_path





@raw_file_run
def collect_gstr2b_conso_rows(

    base_dir: Path,

    gstin_folder: str,

    periods: List[str],

    progress_callback: Optional[Callable[[str], None]] = None,

    *,

    db_path: Optional[Path] = None,

    source: str = "auto",  # auto | db | filesystem

    return_source: bool = False,

    return_diagnostics: bool = False,
    preserve_document_identity: bool = False,
) -> Union[List[dict], Tuple[List[dict], str], Tuple[List[dict], List[dict]], Tuple[List[dict], str, List[dict]]]:

    """Collect normalized 2B conso rows WITHOUT writing an Excel file.



    This mirrors the 2B row extraction behavior of export_gstr2b_conso(), but is

    used by other features (e.g., purchase register reconciliation) that should

    not create a standalone Conso workbook as a side effect.

    """



    source = "filesystem"  # Legacy DB aliases now select authoritative originals.
    def _report(msg: str):

        logger.info(msg)

        if progress_callback:

            progress_callback(msg)



    sorted_periods = sorted(periods, key=_period_sort_key)



    gstin = extract_gstin_from_folder(gstin_folder)

    payloads_2b = None

    db_label = None




    files_2b = find_gstr2b_json_sets(base_dir, gstin_folder, sorted_periods, complete_only=True) if source != "db" else {}


    # Source report

    db_hits = 0

    fs_hits = 0

    fs_hits = len(sorted_periods)



    source_desc = "filesystem"

    _report(f"2B rows: Source: {source_desc}")



    def _max_workers_for(n: int) -> int:

        if n <= 1:

            return 1

        env = os.getenv("GSTR_EXPORT_THREADS")

        if env:

            try:

                return max(1, min(int(env), n))

            except Exception:

                pass

        try:

            return max(1, min(int(_DEFAULT_EXPORT_THREADS), n))

        except Exception:

            return min(4, n)



    max_workers = _max_workers_for(len(sorted_periods))

    if max_workers > 1:

        _report(f"2B rows: Processing {len(sorted_periods)} period(s) with {max_workers} thread(s)...")



    def _process_one_period(period: str) -> Tuple[str, List[dict], List[dict], str]:

        month_abbr = _format_period(period)

        fp_2b = files_2b.get(period)

        pass

        if fp_2b:

            try:

                raw_2b = load_gstr2b_json_set(fp_2b, period=period)
                flattened = flatten_gstr2b_conso_rows_with_diagnostics(raw_2b, period, preserve_document_identity=preserve_document_identity)
                rows = flattened.rows
                diagnostics = [item.__dict__ for item in flattened.diagnostics]
                return period, rows, diagnostics, _format_collection_summary(month_abbr, rows, diagnostics)

            except Exception:

                logger.exception(f"Failed parsing 2B JSON set for {period}: {fp_2b}")
                return period, [], [_parse_error(period)], f"2B rows: {month_abbr} | parse error; this output is incomplete."

        return period, [], [], f"2B rows: {month_abbr} | file missing"



    per_period: Dict[str, List[dict]] = {}
    all_diagnostics: List[dict] = []

    if max_workers == 1:

        for p in sorted_periods:

            period, rows, diagnostics, msg = _process_one_period(p)

            _report(msg)

            per_period[period] = rows
            all_diagnostics.extend(diagnostics)

    else:

        with concurrent.futures.ThreadPoolExecutor(max_workers=max_workers) as ex:

            futs = {ex.submit(source_worker(_process_one_period), p): p for p in sorted_periods}

            for fut in concurrent.futures.as_completed(futs):

                try:

                    period, rows, diagnostics, msg = fut.result()

                    _report(msg)

                    per_period[period] = rows
                    all_diagnostics.extend(diagnostics)

                except Exception as exc:

                    p = futs[fut]

                    month_abbr = _format_period(p)

                    _report(f"2B rows: {month_abbr} | Error: {exc}")

                    per_period[p] = []



    all_rows: List[dict] = []

    for p in sorted_periods:

        all_rows.extend(per_period.get(p, []))



    try:

        all_rows = _apply_amendment_logic_to_rows(all_rows)

    except Exception as exc:

        logger.debug(f"2B rows amendment enrichment skipped: {exc}")



    if return_source and return_diagnostics:

        return all_rows, source_desc, all_diagnostics

    if return_source:

        return all_rows, source_desc

    if return_diagnostics:

        return all_rows, all_diagnostics

    return all_rows

