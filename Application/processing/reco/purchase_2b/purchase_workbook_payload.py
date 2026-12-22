"""Purchase reconciliation workbook-payload assembly."""

from __future__ import annotations

from collections import Counter

import pandas as pd

from Application.processing.algo.v2.prologue import (
    PROLOGUE_NOTE_COLUMN,
    PROLOGUE_SOURCE_ROWS_COLUMN,
    RECO_ROW_ID_COLUMN,
    finalize_prologue_dataframe,
)
from Application.processing.algo.v2.prologue_tax_basis import should_show_total_tax_columns
from Application.processing.algo.v2.prologue_models import TOTAL_TAX_IN_SOURCE_ATTR, TOTAL_TAX_SUPPLIED_COLUMN
from Application.processing.algo.v2.progress import RecoProgressReporter
from Application.processing.algo.v2.records import ReconcileResult, RecoRow, TraceBuckets

from .full_reco_rows import (
    TAX_BASIS_AUDIT_COLUMNS,
    STATUS_BOOKS_ONLY,
    STATUS_MISMATCH,
    STATUS_ORDER,
    STATUS_PROBABLE,
    STATUS_TWO_B_ONLY,
    build_matched_row,
    build_summary,
    build_unmatched_row,
    get_full_reco_columns,
    match_step_sort_key,
)
from .import_matching import IMPORT_MATCH_STEP, import_status_detail
from .doc_types import books_doc_type, two_b_doc_type, types_differ
from .prep_purchase import (
    PurchaseRecoWorkbookPayload,
    _apply_mismatch_overrides,
    _normalise_two_b_flags,
    _tax_diff_heads_from_dicts,
    _with_total_tax_columns,
)
from .row_audit_fields import IDENTICAL_TWO_B_NOTE
from .trace_formatter import DISPLAY_TIER_ORDER
from .doc_type_matching import finalize_effective_result
from .supplier_gstin_mapping import APPROVED_SUPPLIER_GSTIN, MATCHING_SUPPLIER_GSTIN, UNRESOLVED_SUPPLIER_GSTIN


def build_purchase_workbook_payload(
    *,
    purchase_df: pd.DataFrame,
    two_b_df: pd.DataFrame,
    result: ReconcileResult,
    party_name_source: str = "books",
    mismatch_tax_diff_cutoff: float = 10.0,
    partywise_reco_mode: str = "full_formulas",
    variance_color_mode: str = "default_colors",
    include_extra_sheets: bool = False,
    include_books_raw: bool = False,
    exclude_rcm: bool = False,
    exclude_ineligible: bool = False,
    progress: RecoProgressReporter | None = None,
    include_source_ids: bool = False,
    two_b_from_portal: bool = False,
    preserve_books_source_tax: bool = False,
) -> PurchaseRecoWorkbookPayload:
    books_map = purchase_df.set_index(RECO_ROW_ID_COLUMN, drop=False).to_dict("index")
    two_b_map = two_b_df.set_index(RECO_ROW_ID_COLUMN, drop=False).to_dict("index")
    _normalise_two_b_flags(two_b_map)
    full_rows: list[dict[str, object]] = []
    two_b_source_order = {row_id: index for index, row_id in enumerate(two_b_map)}
    books_source_order = {row_id: index for index, row_id in enumerate(books_map)}
    full_row_source_order: list[int] = []
    partywise_source_names: list[tuple[object, object]] = []
    audit_rows_by_books_id: dict[str, tuple[dict[str, object], dict[str, object] | None]] = {}
    used_books: set[str] = set()
    used_two_b: set[str] = set()
    cutoff = max(0.0, float(mismatch_tax_diff_cutoff or 0.0))
    minimal_mode = any(str(column).startswith("_minimal_has_") for column in purchase_df.columns)
    finalize_effective_result(result, books_map, two_b_map, cutoff, minimal_mode=minimal_mode, progress=progress)
    identical_two_b = _picked_from_identical_two_b(result)
    for pair in result.matched_pairs:
        detail = pair.dataset_matches.get("gstr2b")
        if not detail or pair.anchor_row_id not in books_map or detail.row_id not in two_b_map:
            continue
        used_books.add(pair.anchor_row_id)
        used_two_b.add(detail.row_id)
        row = build_matched_row(
            books_map[pair.anchor_row_id],
            two_b_map[detail.row_id],
            pair.tier,
            getattr(detail, "tier", pair.tier),
            pair.score,
            getattr(detail, "match_step", ""),
            getattr(detail, "tier_cap_reasons", []),
            getattr(detail, "signals", []),
            getattr(detail, "trace_buckets", TraceBuckets()),
            getattr(detail, "invoice_marker_band", ""),
            getattr(detail, "invoice_match_basis", ""),
            getattr(detail, "inv_value_marker_band", ""),
            getattr(detail, "taxable_marker_band", ""),
            getattr(detail, "tax_marker_band", ""),
            getattr(detail, "date_marker_band", ""),
            party_name_source,
        )
        mismatch_heads = () if minimal_mode else _tax_diff_heads_from_dicts(books_map[pair.anchor_row_id], two_b_map[detail.row_id], cutoff)
        if mismatch_heads:
            _apply_mismatch_overrides(
                row=row,
                books_row=books_map[pair.anchor_row_id],
                two_b_row=two_b_map[detail.row_id],
                cutoff=cutoff,
                mismatch_heads=mismatch_heads,
            )
        if types_differ(books_map[pair.anchor_row_id], two_b_map[detail.row_id]):
            _apply_document_type_mismatch(
                row,
                books_map[pair.anchor_row_id],
                two_b_map[detail.row_id],
            )
        if pair.match_step == IMPORT_MATCH_STEP:
            gap = abs((pair.anchor_row.invoice_date - detail.row.invoice_date).days)
            row["Status Detail"] = f"{import_status_detail(date_gap_days=gap)} | {row['Status Detail']}"
        if detail.row_id in identical_two_b:
            row["Status Detail"] = f"{row['Status Detail']} | 2B: {IDENTICAL_TWO_B_NOTE}"
        full_rows.append(row)
        if include_source_ids:
            row["_books_row_id"] = pair.anchor_row_id
            row["_two_b_row_id"] = detail.row_id
        full_row_source_order.append(two_b_source_order[detail.row_id])
        if partywise_reco_mode == "static_values":
            partywise_source_names.append((books_map[pair.anchor_row_id].get("Supplier name"),
                                           two_b_map[detail.row_id].get("Supplier name")))
        audit_rows_by_books_id[pair.anchor_row_id] = (row, two_b_map[detail.row_id])

    for item in result.unmatched.get("books", []):
        if item.row_id not in used_books:
            row = build_unmatched_row(books_map[item.row_id], None, STATUS_BOOKS_ONLY, item.best_score, party_name_source)
            full_rows.append(row)
            if include_source_ids:
                row["_books_row_id"] = item.row_id
            full_row_source_order.append(books_source_order[item.row_id])
            if partywise_reco_mode == "static_values":
                partywise_source_names.append((books_map[item.row_id].get("Supplier name"), None))
            audit_rows_by_books_id[item.row_id] = (row, None)
    for item in result.unmatched.get("gstr2b", []):
        if item.row_id not in used_two_b:
            row = build_unmatched_row(None, two_b_map[item.row_id], STATUS_TWO_B_ONLY, item.best_score, party_name_source)
            if include_source_ids:
                row["_two_b_row_id"] = item.row_id
            full_rows.append(row)
            full_row_source_order.append(two_b_source_order[item.row_id])
            if partywise_reco_mode == "static_values":
                partywise_source_names.append((None, two_b_map[item.row_id].get("Supplier name")))

    # Build lookup dicts for Match Status and Matched To columns (for source sheet annotations)
    books_match_info: dict[str, tuple[str, str]] = {}
    two_b_match_info: dict[str, tuple[str, str]] = {}

    # Matched pairs: annotate with tier and counterpart invoice
    for pair in result.matched_pairs:
        detail = pair.dataset_matches.get("gstr2b")
        if not detail or pair.anchor_row_id not in books_map or detail.row_id not in two_b_map:
            continue
        books_row = books_map[pair.anchor_row_id]
        two_b_row = two_b_map[detail.row_id]
        two_b_gstin = str(two_b_row.get("Supplier GSTIN") or "").strip().upper()
        two_b_inv = str(two_b_row.get("Invoice number") or "").strip()
        books_gstin = str(books_row.get("Supplier GSTIN") or "").strip().upper()
        books_inv = str(books_row.get("Invoice number") or "").strip()
        matched_to_2b = f"{two_b_gstin} | {two_b_inv}" if (two_b_gstin or two_b_inv) else ""
        matched_to_books = f"{books_gstin} | {books_inv}" if (books_gstin or books_inv) else ""
        status = pair.tier
        books_match_info[pair.anchor_row_id] = (status, matched_to_2b)
        two_b_match_info[detail.row_id] = (status, matched_to_books)

    # Unmatched rows: mark as such
    for item in result.unmatched.get("books", []):
        if item.row_id not in used_books:
            books_match_info[item.row_id] = (STATUS_BOOKS_ONLY, "")
    for item in result.unmatched.get("gstr2b", []):
        if item.row_id not in used_two_b:
            two_b_match_info[item.row_id] = (STATUS_TWO_B_ONLY, "")

    full_reco_columns = get_full_reco_columns(party_name_source)
    if should_show_total_tax_columns(purchase_df):
        full_reco_columns = _with_total_tax_columns(full_reco_columns)
    if "Total Tax" in purchase_df.columns and purchase_df["Total Tax"].fillna(0).astype(float).ne(0).any():
        full_reco_columns = [*full_reco_columns, *TAX_BASIS_AUDIT_COLUMNS]
    if include_source_ids:
        full_reco_columns = [*full_reco_columns, "_books_row_id", "_two_b_row_id"]
    df_full = pd.DataFrame(full_rows or [], columns=full_reco_columns)
    if not df_full.empty:
        df_full["_match_step_rank"] = df_full["Match Step"].apply(match_step_sort_key)
        df_full["_status_rank"] = df_full["Status"].apply(lambda value: STATUS_ORDER.index(value) if value in STATUS_ORDER else 999)
        df_full["_books_sn_sort"] = df_full["Books_S.No."].apply(lambda value: int(str(value)) if str(value).isdigit() else 10**9)
        # Break display ties using original source order (Books order for Books-only rows),
        # independently of hash-set iteration.
        df_full["_two_b_source_order"] = full_row_source_order
        df_full = df_full.sort_values(["_match_step_rank", "_status_rank", "_books_sn_sort", "_two_b_source_order"], kind="stable").drop(columns=["_match_step_rank", "_status_rank", "_books_sn_sort", "_two_b_source_order"])
    df_full = df_full.reindex(columns=full_reco_columns)

    # Annotate source sheets with match visibility before export
    internal_gstin_columns = [APPROVED_SUPPLIER_GSTIN, MATCHING_SUPPLIER_GSTIN, UNRESOLVED_SUPPLIER_GSTIN]
    books_export = finalize_prologue_dataframe(purchase_df).drop(columns=internal_gstin_columns, errors="ignore")
    two_b_export = finalize_prologue_dataframe(two_b_df).drop(columns=internal_gstin_columns, errors="ignore")
    if two_b_from_portal:
        # Portal 2B supplies tax heads only; the prologue adds a zero Total Tax for tax-basis checks.
        two_b_export = two_b_export.drop(columns=["Total Tax"], errors="ignore")
    if preserve_books_source_tax:
        if purchase_df.attrs.get(TOTAL_TAX_IN_SOURCE_ATTR) is False:
            books_export = books_export.drop(columns=["Total Tax"], errors="ignore")
        elif TOTAL_TAX_SUPPLIED_COLUMN in purchase_df and "Total Tax" in books_export:
            books_export["Total Tax"] = books_export["Total Tax"].where(purchase_df[TOTAL_TAX_SUPPLIED_COLUMN])
    if "_2b_month" in two_b_export.columns:
        two_b_export.rename(columns={"_2b_month": "2B Month"}, inplace=True)

    if RECO_ROW_ID_COLUMN in books_export.columns:
        books_export["Match Status"] = books_export[RECO_ROW_ID_COLUMN].map(
            lambda row_id: books_match_info.get(row_id, ("", ""))[0] if row_id in books_match_info else ""
        )
        books_export["Matched To"] = books_export[RECO_ROW_ID_COLUMN].map(
            lambda row_id: books_match_info.get(row_id, ("", ""))[1] if row_id in books_match_info else ""
        )
        if not include_source_ids:
            books_export = books_export.drop(columns=[RECO_ROW_ID_COLUMN], errors="ignore")
    if RECO_ROW_ID_COLUMN in two_b_export.columns:
        two_b_export["Match Status"] = two_b_export[RECO_ROW_ID_COLUMN].map(
            lambda row_id: two_b_match_info.get(row_id, ("", ""))[0] if row_id in two_b_match_info else ""
        )
        two_b_export["Matched To"] = two_b_export[RECO_ROW_ID_COLUMN].map(
            lambda row_id: two_b_match_info.get(row_id, ("", ""))[1] if row_id in two_b_match_info else ""
        )
        if not include_source_ids:
            two_b_export = two_b_export.drop(columns=[RECO_ROW_ID_COLUMN], errors="ignore")
    books_raw_audit = _build_books_raw_audit(books_map, audit_rows_by_books_id) if include_books_raw else None
    counts = {status: int((df_full["Status"] == status).sum()) for status in STATUS_ORDER} if not df_full.empty else {status: 0 for status in STATUS_ORDER}
    summary_status = build_summary(df_full, "Status", STATUS_ORDER)
    summary_tier = build_summary(df_full, "ALGO TIER", DISPLAY_TIER_ORDER)
    counts_by_algo_tier = {
        str(row["ALGO TIER"]): int(row["Count"])
        for row in summary_tier.to_dict("records")
    }
    unmatched = None
    if include_extra_sheets:
        from .extra_sheets_builder import build_unmatched_df
        unmatched = build_unmatched_df(result, books_map, two_b_map, excluded_books_ids=used_books, excluded_two_b_ids=used_two_b)

    return PurchaseRecoWorkbookPayload(
        df_full,
        summary_status,
        summary_tier,
        books_export,
        two_b_export,
        counts,
        counts_by_algo_tier,
        str(partywise_reco_mode or "full_formulas"),
        variance_color_mode=str(variance_color_mode or "default_colors"),
        unmatched=unmatched,
        books_raw_audit_by_row=books_raw_audit,
        partywise_source_names=tuple(partywise_source_names[index] for index in df_full.index) if partywise_source_names else (),
    )


__all__ = ["build_purchase_workbook_payload"]


def _build_books_raw_audit(
    books_map: dict[str, dict[str, object]],
    audit_rows_by_books_id: dict[str, tuple[dict[str, object], dict[str, object] | None]],
) -> dict[int, dict[str, str]]:
    aggregated = sorted(
        (
            (row_id, _source_rows(books_row))
            for row_id, books_row in books_map.items()
            if len(_source_rows(books_row)) > 1
        ),
        key=lambda item: min(item[1]),
    )
    group_by_row_id = {row_id: f"GROUP-{index}" for index, (row_id, _) in enumerate(aggregated, start=1)}
    audit_by_source_row: dict[int, dict[str, str]] = {}
    for row_id, books_row in books_map.items():
        source_rows = _source_rows(books_row)
        full_row, two_b_row = audit_rows_by_books_id.get(row_id, ({}, None))
        status = str(full_row.get("Status") or "")
        group = group_by_row_id.get(row_id, "")
        aggregation = f"{group} | {len(source_rows)} Books rows - 1 2B row" if group and two_b_row is not None else ""
        note_parts = [
            str(books_row.get(PROLOGUE_NOTE_COLUMN) or "").strip(),
            str(full_row.get("Status Detail") or "").strip(),
        ]
        audit = {
            "2B Match Status": status,
            "Matched to 2B Ref.": _two_b_reference(two_b_row),
            "Aggregation": aggregation,
            "Reco Note": "\n".join(part for part in note_parts if part),
        }
        for source_row in source_rows:
            audit_by_source_row[int(source_row)] = dict(audit)
    return audit_by_source_row


def _picked_from_identical_two_b(result: ReconcileResult) -> set[str]:
    """2B rows picked without bill-number support while another available 2B bill has the same details."""
    picked = [
        (pair.anchor_row, detail.row)
        for pair in result.matched_pairs
        if pair.tier == STATUS_PROBABLE and (detail := pair.dataset_matches.get("gstr2b")) and detail.invoice_marker_band == "mismatch"
    ]
    available = [item.row for item in result.unmatched.get("gstr2b", [])] + [row for _, row in picked]
    same_amounts = Counter(_amount_identity(row) for row in available)
    same_amounts_and_date = Counter((_amount_identity(row), row.invoice_date) for row in available)
    return {
        row.row_id
        for books_row, row in picked
        # A blank Books date cannot separate 2B bills with different dates.
        if (same_amounts[_amount_identity(row)] if books_row.invoice_date is None else same_amounts_and_date[_amount_identity(row), row.invoice_date]) > 1
    }


def _amount_identity(row: RecoRow) -> tuple[object, ...]:
    amounts = (row.taxable_value, row.igst, row.cgst, row.sgst, row.cess, row.total_tax, row.declared_invoice_value or 0.0)
    return (row.gstin.strip().upper(), *(round(amount, 2) for amount in amounts))


def _source_rows(row: dict[str, object]) -> tuple[int, ...]:
    raw = row.get(PROLOGUE_SOURCE_ROWS_COLUMN)
    if isinstance(raw, (tuple, list)) and raw:
        return tuple(int(value) for value in raw)
    return ()


def _two_b_reference(row: dict[str, object] | None) -> str:
    if not row:
        return ""
    values = (
        str(row.get("Supplier GSTIN") or "").strip().upper(),
        str(row.get("Invoice number") or "").strip(),
    )
    return " | ".join(value for value in values if value)


def _apply_document_type_mismatch(
    row: dict[str, object],
    books_row: dict[str, object],
    two_b_row: dict[str, object],
) -> None:
    books_type = books_doc_type(books_row)
    two_b_type = two_b_doc_type(two_b_row)
    existing = str(row.get("Status Detail") or "").strip()
    reason = f"Document type differs: Books {books_type}; 2B {two_b_type}"
    row["Status"] = STATUS_MISMATCH
    row["ALGO TIER"] = STATUS_MISMATCH
    row["Books Document Type"] = books_type
    row["2B Document Type"] = two_b_type
    row["Status Detail"] = f"{existing} | {reason}" if existing else reason
