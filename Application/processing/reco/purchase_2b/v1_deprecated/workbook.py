from __future__ import annotations
from Application.excel_metadata import excel_writer

from datetime import datetime
from pathlib import Path
from typing import Callable, Dict, List, MutableSet, Optional

import pandas as pd
from Application.path_layout import recos_dir

from Application.processing.exporters.returns.shared import filename_fy_tag, next_export_path, period_sort_key

from .shared import (
    RecoResult,
    STATUS_EXACT_MATCH,
    STATUS_FUZZY,
    STATUS_IN_2B_NOT_IN_BOOKS,
    STATUS_IN_BOOKS_NOT_IN_2B,
    STATUS_MINOR_MISMATCH,
    STATUS_MISMATCH,
    STATUS_ORDER,
    _FULL_RECO_COL_RENAME,
    _normalize_gstin,
    _round2,
    _to_text,
)


def finalize_purchase_reco_output(
    *,
    matches: List[Dict[str, object]],
    counts_by_step: Dict[str, int],
    unmatched_pr: MutableSet[int],
    unmatched_b2: MutableSet[int],
    pr_df: pd.DataFrame,
    b2_df: pd.DataFrame,
    periods: List[str],
    base_dir: Path,
    gstin_folder: str,
    out_dir: Path | None,
    match_supplier_name_source: str,
    hide_cess_when_all_zero: bool,
    hide_igst_when_all_zero: bool,
    status_for_match: Callable[[Dict[str, object], pd.Series, pd.Series], str],
    note_for_match: Callable[[Dict[str, object], pd.Series, pd.Series, str], str],
    summary_source_for_status: Callable[[str], str],
    calculate_3b_value: Callable[[float, float, str], float],
    report: Callable[[str], None],
) -> RecoResult:
    full_rows: List[Dict[str, object]] = []

    def _fmt_date(d: object) -> str:
        if pd.isna(d):
            return ""
        if isinstance(d, datetime):
            return d.strftime("%d-%m-%Y")
        try:
            return pd.to_datetime(d).strftime("%d-%m-%Y")
        except Exception:
            return _to_text(d).strip()

    def _idx_to_int(x: object) -> int:
        if isinstance(x, int):
            return x
        try:
            return int(x)  # type: ignore[arg-type]
        except Exception:
            return int(str(x))

    # Matched pairs
    for m in matches:
        pri = _idx_to_int(m.get("_pr_index"))
        b2i = _idx_to_int(m.get("_2b_index"))
        pr_row = pr_df.loc[pri]
        b2_row = b2_df.loc[b2i]
        if isinstance(pr_row, pd.DataFrame):
            pr_row = pr_row.iloc[0]
        if isinstance(b2_row, pd.DataFrame):
            b2_row = b2_row.iloc[0]

        d_taxable = _round2(pr_row.get("Taxable value")) - _round2(b2_row.get("Taxable value"))
        d_igst = _round2(pr_row.get("IGST")) - _round2(b2_row.get("IGST"))
        d_cgst = _round2(pr_row.get("CGST")) - _round2(b2_row.get("CGST"))
        d_sgst = _round2(pr_row.get("SGST")) - _round2(b2_row.get("SGST"))
        d_cess = _round2(pr_row.get("Cess")) - _round2(b2_row.get("Cess"))

        status = status_for_match(m, pr_row, b2_row)
        note = note_for_match(m, pr_row, b2_row, status)

        books_name = _to_text(pr_row.get("Supplier name")).strip()
        b2_name = _to_text(b2_row.get("Supplier name")).strip()
        if match_supplier_name_source in {"books", "2b"}:
            chosen = books_name if match_supplier_name_source == "books" else b2_name
            if not chosen:
                chosen = b2_name if match_supplier_name_source == "books" else books_name
            books_name = chosen
            b2_name = chosen

        full_rows.append(
            {
                "Books GSTIN": _normalize_gstin(pr_row.get("Supplier GSTIN")),
                "Books Supplier Name": books_name,
                "Books Invoice No.": _to_text(pr_row.get("Invoice number")).strip(),
                "Books Invoice Date": _fmt_date(pr_row.get("Invoice Date")),
                "Books Invoice Value": _round2(pr_row.get("Invoice Value")) if "Invoice Value" in pr_df.columns else 0.0,
                "Books Taxable Value": _round2(pr_row.get("Taxable value")),
                "Books IGST": _round2(pr_row.get("IGST")),
                "Books CGST": _round2(pr_row.get("CGST")),
                "Books SGST": _round2(pr_row.get("SGST")),
                "Books Cess": _round2(pr_row.get("Cess")),
                "2B GSTIN": _normalize_gstin(b2_row.get("Supplier GSTIN")),
                "2B Supplier Name": b2_name,
                "2B Source": _to_text(b2_row.get("source")).strip().upper(),
                "2B Invoice No.": _to_text(b2_row.get("Invoice number")).strip(),
                "2B Invoice Date": _fmt_date(b2_row.get("Invoice Date")),
                "2B Invoice Value": _round2(b2_row.get("Invoice Value")),
                "2B Taxable Value": _round2(b2_row.get("Taxable value")),
                "2B IGST": _round2(b2_row.get("IGST")),
                "2B CGST": _round2(b2_row.get("CGST")),
                "2B SGST": _round2(b2_row.get("SGST")),
                "2B Cess": _round2(b2_row.get("Cess")),
                "Difference Taxable Value": _round2(d_taxable),
                "Difference IGST": _round2(d_igst),
                "Difference CGST": _round2(d_cgst),
                "Difference SGST": _round2(d_sgst),
                "Difference Cess": _round2(d_cess),
                "3B Taxable Value": calculate_3b_value(
                    _round2(pr_row.get("Taxable value")),
                    _round2(b2_row.get("Taxable value")),
                    summary_source_for_status(status),
                ),
                "3B IGST": calculate_3b_value(
                    _round2(pr_row.get("IGST")),
                    _round2(b2_row.get("IGST")),
                    summary_source_for_status(status),
                ),
                "3B CGST": calculate_3b_value(
                    _round2(pr_row.get("CGST")),
                    _round2(b2_row.get("CGST")),
                    summary_source_for_status(status),
                ),
                "3B SGST": calculate_3b_value(
                    _round2(pr_row.get("SGST")),
                    _round2(b2_row.get("SGST")),
                    summary_source_for_status(status),
                ),
                "Match Step": str(m.get("match_step") or ""),
                "Books S.No.": _to_text(pr_row.get("Books S.No.")),
                "Status": status,
                "Notes": note,
            }
        )

    # Unmatched purchase -> in books, not in 2B
    for pri in sorted(unmatched_pr):
        pr_row = pr_df.loc[pri]
        books_name = _to_text(pr_row.get("Supplier name")).strip()
        full_rows.append(
            {
                "Books GSTIN": _normalize_gstin(pr_row.get("Supplier GSTIN")),
                "Books Supplier Name": books_name,
                "Books Invoice No.": _to_text(pr_row.get("Invoice number")).strip(),
                "Books Invoice Date": _fmt_date(pr_row.get("Invoice Date")),
                "Books Invoice Value": _round2(pr_row.get("Invoice Value")) if "Invoice Value" in pr_df.columns else 0.0,
                "Books Taxable Value": _round2(pr_row.get("Taxable value")),
                "Books IGST": _round2(pr_row.get("IGST")),
                "Books CGST": _round2(pr_row.get("CGST")),
                "Books SGST": _round2(pr_row.get("SGST")),
                "Books Cess": _round2(pr_row.get("Cess")),
                "2B GSTIN": "",
                "2B Supplier Name": "",
                "2B Source": "",
                "2B Invoice No.": "",
                "2B Invoice Date": "",
                "2B Invoice Value": None,
                "2B Taxable Value": None,
                "2B IGST": None,
                "2B CGST": None,
                "2B SGST": None,
                "2B Cess": None,
                "Difference Taxable Value": _round2(pr_row.get("Taxable value")),
                "Difference IGST": _round2(pr_row.get("IGST")),
                "Difference CGST": _round2(pr_row.get("CGST")),
                "Difference SGST": _round2(pr_row.get("SGST")),
                "Difference Cess": _round2(pr_row.get("Cess")),
                "3B Taxable Value": _round2(pr_row.get("Taxable value")),
                "3B IGST": _round2(pr_row.get("IGST")),
                "3B CGST": _round2(pr_row.get("CGST")),
                "3B SGST": _round2(pr_row.get("SGST")),
                "Match Step": "",
                "Books S.No.": _to_text(pr_row.get("Books S.No.")),
                "Status": STATUS_IN_BOOKS_NOT_IN_2B,
                "Notes": "",
            }
        )

    # Unmatched 2B -> in 2B, not in books
    for b2i in sorted(unmatched_b2):
        b2_row = b2_df.loc[b2i]
        b2_name = _to_text(b2_row.get("Supplier name")).strip()
        full_rows.append(
            {
                "Books GSTIN": "",
                "Books Supplier Name": "",
                "Books Invoice No.": "",
                "Books Invoice Date": "",
                "Books Invoice Value": None,
                "Books Taxable Value": None,
                "Books IGST": None,
                "Books CGST": None,
                "Books SGST": None,
                "Books Cess": None,
                "2B GSTIN": _normalize_gstin(b2_row.get("Supplier GSTIN")),
                "2B Supplier Name": b2_name,
                "2B Source": _to_text(b2_row.get("source")).strip().upper(),
                "2B Invoice No.": _to_text(b2_row.get("Invoice number")).strip(),
                "2B Invoice Date": _fmt_date(b2_row.get("Invoice Date")),
                "2B Invoice Value": _round2(b2_row.get("Invoice Value")),
                "2B Taxable Value": _round2(b2_row.get("Taxable value")),
                "2B IGST": _round2(b2_row.get("IGST")),
                "2B CGST": _round2(b2_row.get("CGST")),
                "2B SGST": _round2(b2_row.get("SGST")),
                "2B Cess": _round2(b2_row.get("Cess")),
                "Difference Taxable Value": -_round2(b2_row.get("Taxable value")),
                "Difference IGST": -_round2(b2_row.get("IGST")),
                "Difference CGST": -_round2(b2_row.get("CGST")),
                "Difference SGST": -_round2(b2_row.get("SGST")),
                "Difference Cess": -_round2(b2_row.get("Cess")),
                "3B Taxable Value": _round2(b2_row.get("Taxable value")),
                "3B IGST": _round2(b2_row.get("IGST")),
                "3B CGST": _round2(b2_row.get("CGST")),
                "3B SGST": _round2(b2_row.get("SGST")),
                "Match Step": "",
                "Books S.No.": "",
                "Status": STATUS_IN_2B_NOT_IN_BOOKS,
                "Notes": "",
            }
        )

    df_full = pd.DataFrame(full_rows)

    # Group by Status, keep purchase serial for within-group order.
    def _status_rank(s: object) -> int:
        try:
            return STATUS_ORDER.index(str(s))
        except Exception:
            return 999

    df_full["_status_rank"] = df_full["Status"].apply(_status_rank)
    df_full["_books_sn_sort"] = df_full["Books S.No."].apply(lambda v: int(v) if str(v).isdigit() else 10**9)
    df_full = df_full.sort_values(by=["_status_rank", "_books_sn_sort"]).drop(columns=["_status_rank", "_books_sn_sort"])

    # Apply output column names (for the Excel workbook).
    df_full_out = df_full.rename(columns={k: v for k, v in _FULL_RECO_COL_RENAME.items() if k in df_full.columns})
    # Place Notes next to Status (for manual eyeballing edits).
    if "Status" in df_full_out.columns and "Notes" in df_full_out.columns:
        cols = list(df_full_out.columns)
        cols.remove("Notes")
        status_idx = cols.index("Status")
        cols.insert(status_idx + 1, "Notes")
        df_full_out = df_full_out[cols]

    # Keep source in front of 2B fields.
    if "Src" in df_full_out.columns:
        cols = [c for c in df_full_out.columns if c != "Src"]
        insert_at = cols.index("2B GSTIN") if "2B GSTIN" in cols else min(len(cols), 10)
        cols.insert(insert_at, "Src")
        df_full_out = df_full_out[cols]

    # Summary
    summary_rows: List[Dict[str, object]] = []

    for status in STATUS_ORDER:
        summary_rows.append(
            {
                "Status": status,
                "Count": 0,
                "% Taxable Value": 0.0,
                "IGST": 0.0,
                "CGST": 0.0,
                "SGST": 0.0,
            }
        )

    df_summary = pd.DataFrame(summary_rows)
    df_books_export = pr_df.drop(columns=["_pr_row_id", "_inv_norm", "_inv_norm_loose"], errors="ignore").copy()
    df_2b_conso_export = b2_df.drop(columns=["_2b_row_id", "_inv_norm", "_inv_norm_loose"], errors="ignore").copy()

    def _is_all_zero(series: pd.Series) -> bool:
        try:
            return bool(series.apply(lambda v: abs(_round2(v)) <= 0.0).all())
        except Exception:
            return False

    hide_cess_cols = bool(hide_cess_when_all_zero) and (
        _is_all_zero(df_full.get("Books Cess", pd.Series(dtype=float)))
        and _is_all_zero(df_full.get("2B Cess", pd.Series(dtype=float)))
        and _is_all_zero(df_full.get("Difference Cess", pd.Series(dtype=float)))
    )
    hide_igst_cols = bool(hide_igst_when_all_zero) and (
        _is_all_zero(df_full.get("Books IGST", pd.Series(dtype=float)))
        and _is_all_zero(df_full.get("2B IGST", pd.Series(dtype=float)))
        and _is_all_zero(df_full.get("Difference IGST", pd.Series(dtype=float)))
    )

    # Output path
    from Application.processing.exporters.returns.shared import filename_fy_tag, next_export_path, period_sort_key

    sorted_periods = sorted(periods, key=period_sort_key)
    fy_tag = filename_fy_tag(sorted_periods)
    date_tag = datetime.now().strftime("%d%m%Y")

    effective_out_dir = Path(out_dir) if out_dir else recos_dir(base_dir, gstin_folder)
    effective_out_dir.mkdir(parents=True, exist_ok=True)

    out_path = next_export_path(effective_out_dir, "GSTR2B_PurchaseReco", fy_tag, date_tag)

    report(f"2B Purchase Reco: Writing workbook {out_path.name}...")

    with excel_writer(out_path, 'reco', metadata=dict(periods=periods, folder=gstin_folder, base_dir=base_dir), engine="openpyxl") as writer:
        # Write Summary first so it becomes the first sheet.
        df_summary.to_excel(writer, sheet_name="Summary", index=False)
        df_full_out.to_excel(writer, sheet_name="full_reco", index=False)
        df_2b_conso_export.to_excel(writer, sheet_name="2b_conso", index=False)
        df_books_export.to_excel(writer, sheet_name="books", index=False)

        wb = writer.book
        ws_sum = wb["Summary"]
        ws_full = wb["full_reco"]
        ws_2b_conso = wb["2b_conso"]
        ws_books = wb["books"]

        def _safe_set(ws, r: int, c: int, value: object) -> None:
            try:
                ws.cell(row=r, column=c).value = value
            except Exception:
                # MergedCell / read-only cell edge cases.
                pass

        status_row_map: Dict[str, int] = {}
        try:
            from openpyxl.utils import get_column_letter

            full_header = {
                str(ws_full.cell(row=1, column=c).value or "").strip(): c
                for c in range(1, ws_full.max_column + 1)
            }

            c_status = full_header.get("Status")
            c_books_taxable = full_header.get("Books Taxbl. Val.")
            c_2b_taxable = full_header.get("2B Taxable. Val.")
            c_books_igst = full_header.get("Books IGST")
            c_2b_igst = full_header.get("2B IGST")
            c_books_cgst = full_header.get("Books CGST")
            c_2b_cgst = full_header.get("2B CGST")
            c_books_sgst = full_header.get("Books SGST")
            c_2b_sgst = full_header.get("2B SGST")
            c_3b_taxable = full_header.get("3B Taxbl. Val.")
            c_3b_igst = full_header.get("3B IGST")
            c_3b_cgst = full_header.get("3B CGST")
            c_3b_sgst = full_header.get("3B SGST")

            if c_status:
                status_col = get_column_letter(c_status)
                data_start = 2
                data_end = max(2, ws_full.max_row)
                status_rng = f"full_reco!${status_col}${data_start}:${status_col}${data_end}"

                def _col_rng(cidx: Optional[int]) -> Optional[str]:
                    if not cidx:
                        return None
                    letter = get_column_letter(cidx)
                    return f"full_reco!${letter}${data_start}:${letter}${data_end}"

                def _formula_for_source(*, status_ref: str, threeb_rng: Optional[str]) -> str:
                    if not threeb_rng:
                        return "=0"
                    return f"=SUMIFS({threeb_rng},{status_rng},{status_ref})"

                taxable_books_rng = _col_rng(c_books_taxable)
                taxable_2b_rng = _col_rng(c_2b_taxable)
                igst_books_rng = _col_rng(c_books_igst)
                igst_2b_rng = _col_rng(c_2b_igst)
                cgst_books_rng = _col_rng(c_books_cgst)
                cgst_2b_rng = _col_rng(c_2b_cgst)
                sgst_books_rng = _col_rng(c_books_sgst)
                sgst_2b_rng = _col_rng(c_2b_sgst)
                taxable_3b_rng = _col_rng(c_3b_taxable)
                igst_3b_rng = _col_rng(c_3b_igst)
                cgst_3b_rng = _col_rng(c_3b_cgst)
                sgst_3b_rng = _col_rng(c_3b_sgst)

                for i, status in enumerate(STATUS_ORDER, start=2):
                    status_row_map[status] = i
                    status_ref = f"$A{i}"
                    _safe_set(ws_sum, i, 2, f"=COUNTIFS({status_rng},{status_ref})")
                    _safe_set(
                        ws_sum,
                        i,
                        3,
                        _formula_for_source(
                            status_ref=status_ref,
                            threeb_rng=taxable_3b_rng,
                        ),
                    )
                    _safe_set(
                        ws_sum,
                        i,
                        4,
                        _formula_for_source(
                            status_ref=status_ref,
                            threeb_rng=igst_3b_rng,
                        ),
                    )
                    _safe_set(
                        ws_sum,
                        i,
                        5,
                        _formula_for_source(
                            status_ref=status_ref,
                            threeb_rng=cgst_3b_rng,
                        ),
                    )
                    _safe_set(
                        ws_sum,
                        i,
                        6,
                        _formula_for_source(
                            status_ref=status_ref,
                            threeb_rng=sgst_3b_rng,
                        ),
                    )
        except Exception:
            pass

        # ITC summary footer section.
        itc_title = "ITC suggested to be claimed(before rules, blocked, etc)"
        itc_note = "(Total of matches and match tolerable)"

        footer_blank_row = ws_sum.max_row + 1
        footer_title_row = footer_blank_row + 1
        footer_note_row = footer_title_row + 1

        _safe_set(ws_sum, footer_title_row, 1, itc_title)
        match_row = int(status_row_map.get(STATUS_EXACT_MATCH, 2))
        minor_row = int(status_row_map.get(STATUS_MINOR_MISMATCH, 4))
        _safe_set(ws_sum, footer_title_row, 2, f"=SUM(B{match_row},B{minor_row})")
        _safe_set(ws_sum, footer_title_row, 3, f"=SUM(C{match_row},C{minor_row})")
        _safe_set(ws_sum, footer_title_row, 4, f"=SUM(D{match_row},D{minor_row})")
        _safe_set(ws_sum, footer_title_row, 5, f"=SUM(E{match_row},E{minor_row})")
        _safe_set(ws_sum, footer_title_row, 6, f"=SUM(F{match_row},F{minor_row})")
        _safe_set(ws_sum, footer_note_row, 1, itc_note)
        try:
            from openpyxl.styles import Font

            ws_sum.cell(row=footer_note_row, column=1).font = Font(italic=True)
        except Exception:
            pass

        # Excel Table on full_reco (enables slicer/pivot friendly workflows).
        try:
            from openpyxl.worksheet.table import Table, TableStyleInfo

            if ws_full.max_row >= 2 and ws_full.max_column >= 1:
                table_ref = f"A1:{ws_full.cell(row=ws_full.max_row, column=ws_full.max_column).coordinate}"
                tab = Table(displayName="FullReco", ref=table_ref)
                tab.tableStyleInfo = TableStyleInfo(
                    name="TableStyleMedium9",
                    showFirstColumn=False,
                    showLastColumn=False,
                    showRowStripes=True,
                    showColumnStripes=False,
                )
                ws_full.add_table(tab)
        except Exception:
            pass

        # Freeze panes
        ws_sum.freeze_panes = "A2"
        ws_full.freeze_panes = "A2"
        ws_2b_conso.freeze_panes = "A2"
        ws_books.freeze_panes = "A2"

        # Option: hide Cess/IGST columns when all values are zero.
        if hide_cess_cols or hide_igst_cols:
            full_header = {
                str(ws_full.cell(row=1, column=c).value or "").strip(): c
                for c in range(1, ws_full.max_column + 1)
            }
            names_full: List[str] = []
            if hide_cess_cols:
                names_full.extend(("Books Cess", "2B Cess", "Diff. Cess"))
            if hide_igst_cols:
                names_full.extend(("Books IGST", "2B IGST", "Diff. IGST"))
            for name in names_full:
                cidx = full_header.get(name)
                if cidx:
                    ws_full.column_dimensions[ws_full.cell(row=1, column=cidx).column_letter].hidden = True

            sum_header = {
                str(ws_sum.cell(row=1, column=c).value or "").strip(): c
                for c in range(1, ws_sum.max_column + 1)
            }
            names_sum: List[str] = []
            if hide_cess_cols:
                names_sum.extend(("Books Cess", "2B Cess", "Diff Cess"))
            if hide_igst_cols:
                names_sum.extend(("Books IGST", "2B IGST", "Diff IGST"))
            for name in names_sum:
                cidx = sum_header.get(name)
                if cidx:
                    ws_sum.column_dimensions[ws_sum.cell(row=1, column=cidx).column_letter].hidden = True

        # Auto-fit columns.
        try:
            from Application.processing.exporters.returns.shared import autofit_columns, apply_standard_header_alignment

            autofit_columns(
                ws_full,
                fixed_widths={},
                apply_layout_overrides=False,
            )
            autofit_columns(ws_sum, fixed_widths={})
            autofit_columns(ws_2b_conso, fixed_widths={})
            autofit_columns(ws_books, fixed_widths={})
            apply_standard_header_alignment(ws_full)
            apply_standard_header_alignment(ws_sum)
            apply_standard_header_alignment(ws_2b_conso)
            apply_standard_header_alignment(ws_books)
        except Exception:
            pass

        # Light conditional formatting by Status (pastel fills)
        try:
            from openpyxl.styles import PatternFill

            full_header = {
                str(ws_full.cell(row=1, column=c).value or "").strip(): c
                for c in range(1, ws_full.max_column + 1)
            }
            c_status_full = full_header.get("Status")
            if c_status_full:
                fills = {
                    # Keep the same light/pastel feel, but switch hues as requested.
                    STATUS_EXACT_MATCH: PatternFill("solid", fgColor="E9F7EF"),  # light green
                    STATUS_MINOR_MISMATCH: PatternFill("solid", fgColor="FCE5CD"),  # light brown
                    STATUS_MISMATCH: PatternFill("solid", fgColor="E2E3E5"),  # light grey
                    STATUS_FUZZY: PatternFill("solid", fgColor="FFF2CC"),  # light saffron
                    STATUS_IN_BOOKS_NOT_IN_2B: PatternFill("solid", fgColor="F8D7DA"),  # light red
                    STATUS_IN_2B_NOT_IN_BOOKS: PatternFill("solid", fgColor="D1ECF1"),  # light blue
                }

                for r in range(2, ws_full.max_row + 1):
                    st = str(ws_full.cell(row=r, column=c_status_full).value or "").strip()
                    fill = fills.get(st)
                    if not fill:
                        continue
                    for c in range(1, ws_full.max_column + 1):
                        ws_full.cell(row=r, column=c).fill = fill
        except Exception:
            pass

    total_matched = int(len(matches))

    report(
        f"2B Purchase Reco: Saved {out_path.name} | matched={total_matched} | "
        f"unmatched_purchase={len(unmatched_pr)} | unmatched_2b={len(unmatched_b2)}"
    )

    return RecoResult(
        out_path=out_path,
        matched_rows=total_matched,
        unmatched_purchase_rows=int(len(unmatched_pr)),
        unmatched_2b_rows=int(len(unmatched_b2)),
        counts_by_step=dict(counts_by_step),
    )
