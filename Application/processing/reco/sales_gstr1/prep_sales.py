"""Sales-specific adapters between generic algo v2 and workbook outputs."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

import pandas as pd

from Application.processing.algo.v2.prologue import (
    PROLOGUE_NOTE_COLUMN,
    RECO_ROW_ID_COLUMN,
    DatasetColumnMap,
    PrologueSchema,
    build_reco_dataset,
    finalize_prologue_dataframe,
    prepare_prologue_dataframe,
)
from Application.processing.algo.v2.records import ReconcileResult
from Application.processing.reco.common.two_way_reco_defaults import RecoExcelFormatting

from .full_reco_rows import (
    TAX_BASIS_AUDIT_COLUMNS,
    DISPLAY_TIER_ORDER,
    FULL_RECO_COLUMNS,
    STATUS_BOOKS_ONLY,
    STATUS_GSTR1_ONLY,
    STATUS_ORDER,
    TRACE_COLUMN_BEYOND_TOL,
    TRACE_COLUMN_EXACT,
    TRACE_COLUMN_WITHIN_TOL,
    build_matched_row,
    build_summary,
    build_unmatched_row,
    get_full_reco_columns,
    match_step_sort_key,
)
from .salesprologue import finalize_sales_prologue_dataframe, load_sales_source_dataframe, prepare_sales_prologue_dataframe
from Application.processing.algo.v2.prologue_tax_basis import should_show_total_tax_columns

_SALES_NUMERIC_COLUMNS = ("Taxable value", "IGST", "CGST", "SGST", "Cess", "Invoice Value")


def _with_total_tax_columns(columns: list[str]) -> list[str]:
    result = list(columns)
    for cess, total in (("Books Cess", "Books Total Tax"), ("GSTR1 Cess", "GSTR1 Total Tax")):
        if total not in result and cess in result:
            result.insert(result.index(cess) + 1, total)
    return result
_GSTR1_SCHEMA = PrologueSchema(
    label="GSTR1 Raw",
    required_columns=("Recipient GSTIN", "Invoice number", "Invoice Date", "Document type", "Taxable value", "IGST", "CGST", "SGST", "Cess", "section", "source_file"),
    numeric_columns=_SALES_NUMERIC_COLUMNS,
    text_columns=("Recipient name", "section", "source_file", "note_type", "place_of_supply", "export_type", "period"),
    gstin_column="Recipient GSTIN",
    defaults={
        "Recipient name": "",
        "Invoice Value": 0.0,
        "note_type": "",
        "place_of_supply": "",
        "export_type": "",
        PROLOGUE_NOTE_COLUMN: "",
    },
)


@dataclass(frozen=True)
class SalesRecoWorkbookPayload:
    full_reco: pd.DataFrame
    summary_status: pd.DataFrame
    summary_tier: pd.DataFrame
    books: pd.DataFrame
    gstr1_raw: pd.DataFrame
    trace_rows: pd.DataFrame
    source_files: pd.DataFrame
    counts_by_status: dict[str, int]
    counts_by_algo_tier: dict[str, int]
    books_only: pd.DataFrame | None = None
    gstr1_only: pd.DataFrame | None = None
    show_match_step: bool = False
    show_algo_score: bool = False
    excel_formatting: RecoExcelFormatting = RecoExcelFormatting()


def load_sales_dataframe(path: Path) -> pd.DataFrame:
    return load_sales_source_dataframe(Path(path))


def prepare_sales_dataframe(df: pd.DataFrame) -> pd.DataFrame:
    return prepare_sales_prologue_dataframe(df)


def prepare_gstr1_dataframe(rows: list[dict[str, object]]) -> pd.DataFrame:
    mapped_rows = [_map_gstr1_row(row) for row in rows]
    if not mapped_rows:
        return prepare_prologue_dataframe(pd.DataFrame(columns=list(_GSTR1_SCHEMA.required_columns)), schema=_GSTR1_SCHEMA)
    prepared = prepare_prologue_dataframe(pd.DataFrame(mapped_rows), schema=_GSTR1_SCHEMA)
    invoice_like = prepared["Document type"].astype(str).str.upper().eq("B2B")
    prepared.loc[invoice_like & prepared["Recipient GSTIN"].astype(str).str.strip().eq(""), "Recipient GSTIN"] = "URP"
    return prepared


def build_sales_dataset(
    df: pd.DataFrame,
    *,
    period: str = "",
    strip_leading_zeros: bool = True,
    strip_fy_suffix: bool = True,
):
    working = df.copy()
    working[RECO_ROW_ID_COLUMN] = working["_prologue_row_id"].apply(lambda value: f"books:{int(value)}")
    return working, build_reco_dataset(
        working,
        dataset_id="books",
        role="anchor",
        period=period,
        columns=DatasetColumnMap(
            gstin="Recipient GSTIN",
            supplier_name="Recipient name",
        ),
        strip_leading_zeros=strip_leading_zeros,
        strip_fy_suffix=strip_fy_suffix,
    )


def build_gstr1_dataset(
    df: pd.DataFrame,
    *,
    period: str = "",
    strip_leading_zeros: bool = True,
    strip_fy_suffix: bool = True,
):
    working = df.copy()
    working[RECO_ROW_ID_COLUMN] = working["_prologue_row_id"].apply(lambda value: f"gstr1:{int(value)}")
    return working, build_reco_dataset(
        working,
        dataset_id="gstr1",
        role="satellite",
        period=period,
        columns=DatasetColumnMap(
            gstin="Recipient GSTIN",
            supplier_name="Recipient name",
        ),
        strip_leading_zeros=strip_leading_zeros,
        strip_fy_suffix=strip_fy_suffix,
    )


def build_sales_workbook_payload(
    *,
    sales_df: pd.DataFrame,
    gstr1_df: pd.DataFrame,
    result: ReconcileResult,
    party_name_source: str = "books",
    include_source_only_sheets: bool = True,
) -> SalesRecoWorkbookPayload:
    books_map = sales_df.set_index(RECO_ROW_ID_COLUMN, drop=False).to_dict("index")
    gstr1_map = gstr1_df.set_index(RECO_ROW_ID_COLUMN, drop=False).to_dict("index")
    full_rows: list[dict[str, object]] = []
    used_books: set[str] = set()
    used_gstr1: set[str] = set()

    for pair in result.matched_pairs:
        detail = pair.dataset_matches.get("gstr1")
        if not detail:
            continue
        used_books.add(pair.anchor_row_id)
        used_gstr1.add(detail.row_id)
        full_rows.append(
            build_matched_row(
                books_map[pair.anchor_row_id],
                gstr1_map[detail.row_id],
                pair.tier,
                pair.score,
                detail.match_step,
                detail.tier_cap_reasons,
                detail.signals,
                detail.trace_buckets,
                party_name_source,
            )
        )

    for item in result.unmatched.get("books", []):
        if item.row_id not in used_books:
            full_rows.append(build_unmatched_row(books_map[item.row_id], None, STATUS_BOOKS_ONLY, item.best_score, party_name_source))
    for item in result.unmatched.get("gstr1", []):
        if item.row_id not in used_gstr1:
            full_rows.append(build_unmatched_row(None, gstr1_map[item.row_id], STATUS_GSTR1_ONLY, item.best_score, party_name_source))

    full_reco_columns = get_full_reco_columns(party_name_source)
    if should_show_total_tax_columns(sales_df):
        full_reco_columns = _with_total_tax_columns(full_reco_columns)
    if "Total Tax" in sales_df.columns and sales_df["Total Tax"].fillna(0).astype(float).ne(0).any():
        full_reco_columns = [*full_reco_columns, *TAX_BASIS_AUDIT_COLUMNS]
    df_full = pd.DataFrame(full_rows or [], columns=full_reco_columns)
    if not df_full.empty:
        df_full["_match_step_rank"] = df_full["Match Step"].apply(match_step_sort_key)
        df_full["_status_rank"] = df_full["Status"].apply(lambda value: STATUS_ORDER.index(value) if value in STATUS_ORDER else 999)
        df_full["_books_sn_sort"] = df_full["Books_S.No."].apply(lambda value: int(str(value)) if str(value).isdigit() else 10**9)
        df_full = df_full.sort_values(["_match_step_rank", "_status_rank", "_books_sn_sort"]).drop(
            columns=["_match_step_rank", "_status_rank", "_books_sn_sort"]
        )
    df_full = df_full.reindex(columns=full_reco_columns)

    trace_rows = _build_trace_rows(df_full)
    books_export = finalize_sales_prologue_dataframe(sales_df).drop(columns=[RECO_ROW_ID_COLUMN], errors="ignore")
    gstr1_export = finalize_prologue_dataframe(gstr1_df).drop(columns=[RECO_ROW_ID_COLUMN], errors="ignore")
    books_ids = {item.row_id for item in result.unmatched.get("books", []) if item.row_id not in used_books}
    gstr1_ids = {item.row_id for item in result.unmatched.get("gstr1", []) if item.row_id not in used_gstr1}
    books_only = finalize_sales_prologue_dataframe(sales_df.loc[sales_df[RECO_ROW_ID_COLUMN].isin(books_ids)]).drop(columns=[RECO_ROW_ID_COLUMN], errors="ignore") if include_source_only_sheets else None
    gstr1_only = finalize_prologue_dataframe(gstr1_df.loc[gstr1_df[RECO_ROW_ID_COLUMN].isin(gstr1_ids)]).drop(columns=[RECO_ROW_ID_COLUMN], errors="ignore") if include_source_only_sheets else None
    source_files = _build_source_file_rows(gstr1_export)
    counts = {status: int((df_full["Status"] == status).sum()) for status in STATUS_ORDER} if not df_full.empty else {status: 0 for status in STATUS_ORDER}
    summary_status = build_summary(df_full, "Status", STATUS_ORDER)
    summary_tier = build_summary(df_full, "ALGO TIER", DISPLAY_TIER_ORDER)
    counts_by_algo_tier = {str(row["ALGO TIER"]): int(row["Count"]) for row in summary_tier.to_dict("records")}
    return SalesRecoWorkbookPayload(
        full_reco=df_full,
        summary_status=summary_status,
        summary_tier=summary_tier,
        books=books_export,
        gstr1_raw=gstr1_export,
        trace_rows=trace_rows,
        source_files=source_files,
        counts_by_status=counts,
        counts_by_algo_tier=counts_by_algo_tier,
        books_only=books_only,
        gstr1_only=gstr1_only,
    )


def _map_gstr1_row(row: dict[str, object]) -> dict[str, object]:
    section = str(row.get("section") or "").strip().upper()
    note_type = str(row.get("note_type") or "").strip().upper()
    recipient_gstin = str(row.get("recipient_gstin") or "").strip().upper()
    if not recipient_gstin and section in {"B2CL", "EXP", "CDNUR"}:
        recipient_gstin = "URP"
    return {
        "section": section,
        "period": str(row.get("period") or "").strip(),
        "Recipient GSTIN": recipient_gstin,
        "Recipient name": "",
        "Invoice number": str(row.get("document_no") or "").strip(),
        "Invoice Date": row.get("document_date"),
        "Invoice Value": row.get("document_value"),
        "Taxable value": row.get("taxable_value"),
        "IGST": row.get("igst"),
        "CGST": row.get("cgst"),
        "SGST": row.get("sgst"),
        "Cess": row.get("cess"),
        "Document type": _map_gstr1_document_type(section, note_type),
        "note_type": note_type,
        "place_of_supply": str(row.get("place_of_supply") or "").strip(),
        "export_type": str(row.get("export_type") or "").strip(),
        "source_file": str(row.get("source_file") or "").strip(),
    }


def _map_gstr1_document_type(section: str, note_type: str) -> str:
    if section in {"B2B", "B2CL", "EXP"}:
        return "B2B"
    if note_type.startswith("D"):
        return "DEBIT NOTE"
    return "CREDIT NOTE"


def _build_trace_rows(df_full: pd.DataFrame) -> pd.DataFrame:
    if df_full.empty:
        return pd.DataFrame(
            columns=[
                "Status",
                "ALGO TIER",
                "Books GSTIN",
                "Books Inv. No.",
                "GSTR1 GSTIN",
                "GSTR1 Inv. No.",
                TRACE_COLUMN_EXACT,
                TRACE_COLUMN_WITHIN_TOL,
                TRACE_COLUMN_BEYOND_TOL,
            ]
        )
    mask = (
        df_full[TRACE_COLUMN_EXACT].astype(str).str.strip().ne("")
        | df_full[TRACE_COLUMN_WITHIN_TOL].astype(str).str.strip().ne("")
        | df_full[TRACE_COLUMN_BEYOND_TOL].astype(str).str.strip().ne("")
    )
    return df_full.loc[
        mask,
        [
            "Status",
            "ALGO TIER",
            "Books GSTIN",
            "Books Inv. No.",
            "GSTR1 GSTIN",
            "GSTR1 Inv. No.",
            TRACE_COLUMN_EXACT,
            TRACE_COLUMN_WITHIN_TOL,
            TRACE_COLUMN_BEYOND_TOL,
        ],
    ].reset_index(drop=True)


def _build_source_file_rows(gstr1_export: pd.DataFrame) -> pd.DataFrame:
    if gstr1_export.empty or "source_file" not in gstr1_export.columns:
        return pd.DataFrame(columns=["source_file", "period_count", "row_count"])
    grouped = (
        gstr1_export.groupby("source_file", dropna=False)
        .agg(
            period_count=("period", "nunique") if "period" in gstr1_export.columns else ("section", "size"),
            row_count=("section", "size"),
        )
        .reset_index()
    )
    grouped["source_file"] = grouped["source_file"].astype(str)
    return grouped
