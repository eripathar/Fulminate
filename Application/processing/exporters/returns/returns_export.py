from __future__ import annotations
from Application.excel_metadata import excel_writer
from Application.processing.source_files.read_files import raw_file_run, source_worker



import concurrent.futures

import json

import os

from datetime import datetime

from pathlib import Path

from typing import Callable, Dict, List, Optional, Tuple, Union, cast



import pandas as pd

from loguru import logger



from Application.constants import MONTH_ABBR
from Application.processing.parsers.gstr3bjson_full import parse_dict as _parse_gstr3b_full
from Application.processing.exporters.returns.gstr3b_exporter import export_gstr3b_to_excel
from Application.processing.exporters.returns.gstr3b_pdf_conso import export_gstr3b_pdf_first_conso
from Application.processing.exporters.returns.gstr1_conso_rows import (
    AMENDMENT_SHEET,
    MAIN_SHEET,
    HSN_SHEET,
    DOCUMENTS_SHEET,
    apply_gstr1_workbook_format,
    build_amendment_audit,
)
from Application.processing.exporters.returns.conso_zero_display import select_zero_rows, zero_columns
from Application.processing.exporters.returns.gstr1_hsn_validation import add_hsn_validation



from .shared import (
    _COL_MAP,
    _DEFAULT_EXPORT_THREADS,
    _FLATTEN_FN,
    _apply_standard_header_alignment,
    _autofit_columns,

    _filename_fy_tag,

    _load_gstr1_json_from_zip,
    _load_gstr1_json_from_zip_bytes,
    _load_json,
    _next_export_path,
    _period_sort_key,
    _transpose_gstr3b_summary_rows,
    consos_dir,
    extract_gstin_from_folder,
    find_json_files,
    find_gstr2b_json_sets,
    load_gstr2b_json_set,
)




def _format_period(period: str) -> str:

    mm = period[:2]

    yy = period[4:6]

    return f"{MONTH_ABBR.get(mm, mm)} {yy}"



@raw_file_run
def export_returns(

    base_dir: Path,

    gstin_folder: str,

    periods: List[str],

    return_types: List[str],

    progress_callback: Optional[Callable[[str], None]] = None,

    *,

    db_path: Optional[Path] = None,

    source: str = "auto",  # auto | db | filesystem

    return_sources: bool = False,

    include_gstr3b_sysgen_validation: bool = True,
    include_first_row_subtotals: bool = False,
    gstr1_zero_rows: str = "show",
    gstr1_zero_columns: str = "show",
    gstr1_originals_dir: Optional[Path] = None,
    failed_periods: Optional[Dict[str, List[str]]] = None,

) -> Union[List[Path], Tuple[List[Path], Dict[str, str]]]:

    """Export merged Excel files from downloaded JSON data.



    Creates one .xlsx per return type, combining all selected periods.



    Args:

        base_dir: Root download directory (e.g., ./downloads)

        gstin_folder: GSTIN_TradeName folder name

        periods: List of MMYYYY period strings

        return_types: Subset of ["GSTR1", "GSTR2B", "GSTR3B"]

        progress_callback: Optional callable for status messages



    Returns:

        List of created file paths

    """

    source = "filesystem"  # Legacy DB aliases now select authoritative originals.
    def _report(msg: str):

        logger.info(msg)

        if progress_callback:

            progress_callback(msg)



    sorted_periods = sorted(periods, key=_period_sort_key)

    output_dir = consos_dir(base_dir, gstin_folder)

    output_dir.mkdir(parents=True, exist_ok=True)

    fy_tag = _filename_fy_tag(sorted_periods)

    date_tag = datetime.now().strftime("%d%m%Y")



    created: List[Path] = []

    sources_by_return: Dict[str, str] = {}



    gstin = extract_gstin_from_folder(gstin_folder)



    for rtype in return_types:

        if rtype == "GSTR3B":

            result = export_gstr3b_pdf_first_conso(
                base_dir=base_dir,
                gstin_folder=gstin_folder,
                periods=sorted_periods,
                progress_callback=progress_callback,
                db_path=db_path,
                source=source,
                return_source=True,
                include_sysgen_validation=include_gstr3b_sysgen_validation,
                failed_periods=failed_periods.setdefault(rtype, []) if failed_periods is not None else None,
            )

            out_path, source_desc = cast(Tuple[Optional[Path], str], result)

            if out_path:

                created.append(out_path)

            sources_by_return[rtype] = source_desc

            continue

        flatten_fn = _FLATTEN_FN.get(rtype)

        col_map = _COL_MAP.get(rtype)

        if not flatten_fn or not col_map:

            _report(f"Export: Unknown return type {rtype}, skipping")

            continue



        flatten = cast(Callable[[dict, str], Dict[str, List[dict]]], flatten_fn)



        payloads_by_period = None

        db_label = None




        # Select validated originals for every legacy source setting.

        files: Dict[str, Path] = {}
        two_b_sets = {}

        if source != "db":

            _report(f"Export: {rtype} | Scanning files...")

            if rtype == "GSTR2B":
                two_b_sets = find_gstr2b_json_sets(base_dir, gstin_folder, sorted_periods)
                files = {period: paths[0] for period, paths in two_b_sets.items() if paths}
            else:
                files = find_json_files(base_dir, gstin_folder, sorted_periods, rtype)



        # Periods available from either source

        periods_with_files = [

            p for p in sorted_periods

            if (payloads_by_period is not None and p in (payloads_by_period or {})) or (p in files)

        ]

        if not periods_with_files:

            _report(f"Export: {rtype} | No validated original files found, skipping")

            continue



        # Report source mode

        db_hits = 0

        fs_hits = 0

        fs_hits = len(periods_with_files)



        source_desc = "filesystem"

        _report(f"Export: {rtype} | Source: {source_desc}")



        sources_by_return[rtype] = source_desc



        # Accumulate rows per sheet across all periods

        all_rows: Dict[str, List[dict]] = {sheet: [] for sheet in col_map}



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



        max_workers = _max_workers_for(len(periods_with_files))

        if max_workers > 1:

            _report(f"Export: {rtype} | Processing {len(periods_with_files)} period(s) with {max_workers} thread(s)...")



        def _load_and_flatten_one(period: str) -> Dict[str, List[dict]]:

            if period in files:

                fp = files[period]

                if rtype == "GSTR1":

                    raw = _load_gstr1_json_from_zip(fp)

                elif rtype == "GSTR2B":
                    from Application.processing.parsers.gstr2bjson import prepare_gstr2b_payload
                    prepared = prepare_gstr2b_payload(load_gstr2b_json_set(two_b_sets[period], period=period))
                    raw = prepared.payload
                    if prepared.diagnostics:
                        _report(f"GSTR2B source diagnostics: {len(prepared.diagnostics)} warning(s) for {period}.")

                else:

                    raw = _load_json(fp)

            else:

                raise FileNotFoundError(f"No validated original file found for {rtype} period {period}")

            if rtype in {"GSTR1", "GSTR3B"}:
                _raw_by_period[period] = raw  # thread-safe: CPython dict key assignment
            return flatten(raw, period)



        _raw_by_period: Dict[str, dict] = {}  # raw JSON dicts for GSTR3B rich export
        per_period_rows: Dict[str, Dict[str, List[dict]]] = {}

        processed = 0

        total = len(periods_with_files)



        if max_workers == 1:

            for period in periods_with_files:

                month_abbr = _format_period(period)

                processed += 1

                _report(f"Export: {rtype} | {month_abbr} ({processed}/{total})")

                try:

                    sheet_rows = _load_and_flatten_one(period)

                    per_period_rows[period] = sheet_rows

                except Exception as exc:

                    if failed_periods is not None:
                        failed_periods.setdefault(rtype, []).append(period)

                    _report(f"Export: {rtype} | {month_abbr} | Error: {exc}")

                    fp = files.get(period)

                    logger.exception(f"Failed to process {fp}")

        else:

            with concurrent.futures.ThreadPoolExecutor(max_workers=max_workers) as ex:

                future_to_period = {ex.submit(source_worker(_load_and_flatten_one), period): period for period in periods_with_files}

                for fut in concurrent.futures.as_completed(future_to_period):

                    period = future_to_period[fut]

                    month_abbr = _format_period(period)

                    processed += 1

                    try:

                        per_period_rows[period] = fut.result()

                        _report(f"Export: {rtype} | {month_abbr} ({processed}/{total})")

                    except Exception as exc:

                        if failed_periods is not None:
                            failed_periods.setdefault(rtype, []).append(period)

                        _report(f"Export: {rtype} | {month_abbr} | Error: {exc}")

                        fp = files.get(period)

                        logger.exception(f"Failed to process {fp}")



        # Merge in deterministic period order so output stays stable.

        for period in sorted_periods:

            sheet_rows = per_period_rows.get(period)

            if not sheet_rows:

                continue

            for sheet, rows in sheet_rows.items():

                if sheet in all_rows:

                    all_rows[sheet].extend(rows)


        if rtype == "GSTR1":

            all_rows[AMENDMENT_SHEET] = build_amendment_audit(
                all_rows[MAIN_SHEET], selected_periods=sorted_periods,
                load_originals=lambda requested: find_json_files(gstr1_originals_dir or base_dir, gstin_folder, requested, "GSTR1"),
            )



        # Check if we got any data

        total_rows = sum(len(r) for r in all_rows.values())

        if total_rows == 0:

            _report(f"Export: {rtype} | No data rows extracted")

            continue



        # Write Excel
        out_path = _next_export_path(output_dir, rtype, fy_tag, date_tag)

        if rtype == "GSTR3B":
            # Rich 3-sheet export using the new form-faithful exporter
            from Application.processing.parsers import flatten_gstr3b_for_export as _flat3b
            records_3b = []
            raw_rows_3b = []
            for period in sorted_periods:
                raw = _raw_by_period.get(period)
                if raw is None:
                    continue
                try:
                    records_3b.append(_parse_gstr3b_full(raw))
                    flat = _flat3b(raw, period)
                    raw_rows_3b.extend(flat.get("summary", []))
                except Exception as exc:
                    if failed_periods is not None and period not in failed_periods.setdefault(rtype, []):
                        failed_periods[rtype].append(period)
                    logger.warning(f"GSTR3B parse failed for period {period}: {exc}")
            if records_3b:
                export_gstr3b_to_excel(
                    records_3b, out_path,
                    gstin=gstin, fy_label=fy_tag,
                    raw_rows=raw_rows_3b,
                    base_dir=base_dir,
                    gstin_folder=gstin_folder,
                )
                _report(f"Export: GSTR3B | Saved {out_path.name} | Source: {source_desc}")
                created.append(out_path)
            else:
                _report("Export: GSTR3B | No records parsed, skipping")
        else:
            hidden_rows = {}
            hidden_columns = {}
            export_rows = dict(all_rows)
            export_columns = dict(col_map)
            if rtype == "GSTR1":
                measures = {
                    MAIN_SHEET: ("Document Value", "Taxable Value", "IGST", "CGST", "SGST", "Cess", "Nil Rated", "Exempted", "Non-GST"),
                    HSN_SHEET: ("Quantity", "Taxable Value", "IGST", "CGST", "SGST", "Cess"),
                    DOCUMENTS_SHEET: ("Issued", "Cancelled", "Net Issued"),
                }
                for sheet_name, fields in measures.items():
                    export_rows[sheet_name], hidden_rows[sheet_name] = select_zero_rows(all_rows.get(sheet_name, []), fields, gstr1_zero_rows)
                optional = zero_columns(export_rows[MAIN_SHEET], ("Rate",), gstr1_zero_columns)
                if gstr1_zero_columns == "omit":
                    export_columns[MAIN_SHEET] = [column for column in col_map[MAIN_SHEET] if column not in optional]
                elif gstr1_zero_columns == "hide":
                    hidden_columns[MAIN_SHEET] = optional
            with excel_writer(out_path, 'conso', metadata=dict(base_dir=base_dir, folder=gstin_folder, periods=periods), engine="openpyxl") as writer:
                for sheet_name, cols in export_columns.items():
                    rows = export_rows.get(sheet_name, [])
                    if rows:
                        df = pd.DataFrame(rows, columns=cols)
                    else:
                        df = pd.DataFrame(columns=cols)
                    df.to_excel(writer, sheet_name=sheet_name, index=False)

                wb = writer.book
                if rtype == "GSTR1":
                    apply_gstr1_workbook_format(wb, include_first_row_subtotals=include_first_row_subtotals, hidden_rows=hidden_rows, hidden_columns=hidden_columns)
                    warning = add_hsn_validation(wb, _raw_by_period, all_rows, export_rows)
                    if warning:
                        _report(f"GSTR1 HSN validation: {warning}")
                for ws in wb.worksheets:
                    if rtype != "GSTR1":
                        _apply_standard_header_alignment(ws)
                        _autofit_columns(ws, fixed_widths={})

            row_summary = ", ".join(
                f"{s}: {len(all_rows.get(s, []))} rows"
                for s in col_map if all_rows.get(s)
            )
            _report(f"Export: {rtype} | Saved {out_path.name} ({row_summary}) | Source: {source_desc}")
            created.append(out_path)



    if return_sources:

        return created, sources_by_return

    return created

