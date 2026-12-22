"""Purchase-specific adapters between generic algo v2 and workbook outputs."""
from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

import pandas as pd

from Application.processing.algo.v2.candidate_safety import CANDIDATE_CHECK_INTERVAL, CandidateBudget
from Application.processing.algo.v2.cascade_shared import row_source_order
from Application.processing.algo.v2.prologue import (
    INVOICE_VALUE_PROVENANCE_COLUMN,
    PROLOGUE_NOTE_COLUMN,
    RECO_ROW_ID_COLUMN,
    DatasetColumnMap,
    PrologueSchema,
    build_reco_dataset,
    finalize_prologue_dataframe,
    prepare_prologue_dataframe,
    stamp_invoice_value_provenance,
)
from Application.processing.algo.v2.records import RecoConfig, RecoRow, ReconcileResult, TraceBuckets
from Application.processing.algo.v2.progress import RecoProgressReporter
from Application.processing.algo.v2.scorer import score_pair

from .full_reco_rows import (
    TAX_BASIS_AUDIT_COLUMNS,
    FULL_RECO_COLUMNS,
    STATUS_BOOKS_ONLY,
    STATUS_EXACT,
    STATUS_MISMATCH,
    STATUS_ORDER,
    STATUS_PROBABLE,
    STATUS_STRONG,
    STATUS_TWO_B_ONLY,
    build_matched_row,
    build_summary,
    build_unmatched_row,
    get_full_reco_columns,
    match_step_sort_key,
)
from .trace_formatter import DISPLAY_TIER_ORDER
from .supplier_gstin_mapping import APPROVED_SUPPLIER_GSTIN, MATCHING_SUPPLIER_GSTIN, UNRESOLVED_SUPPLIER_GSTIN, stamp_matching_supplier_gstin
from .two_b_flags import normalize_two_b_source_flags, recognized_flag
from .workbook_payload_model import PurchaseRecoWorkbookPayload
from Application.processing.algo.v2.prologue_tax_basis import should_show_total_tax_columns
from Application.processing.reco.common.register_import import (
    PURCHASE_REGISTER_IMPORT,
    load_register_dataframe,
    prepare_register_dataframe,
)

_PORTAL_NUMERIC_COLUMNS = ("Taxable value", "IGST", "CGST", "SGST", "Cess", "Invoice Value")
_PASS2_MISMATCH_REMATCH_STEP = "pass2_mismatch_rematch"
_TAX_HEAD_FIELDS = (("IGST", "igst"), ("CGST", "cgst"), ("SGST", "sgst"), ("Cess", "cess"))


def _with_total_tax_columns(columns: list[str]) -> list[str]:
    """Place side-by-side total-tax audit values directly after Cess columns."""
    result = list(columns)
    for cess, total in (("Books Cess", "Books Total Tax"), ("2B Cess", "2B Total Tax")):
        if total in result or cess not in result:
            continue
        result.insert(result.index(cess) + 1, total)
    return result
_TWO_B_SCHEMA = PrologueSchema(
    label="2B Conso",
    required_columns=("Supplier GSTIN", "Invoice number", "Invoice Date", "Document type", "Taxable value", "IGST", "CGST", "SGST", "Cess", "source"),
    numeric_columns=_PORTAL_NUMERIC_COLUMNS,
    text_columns=("Supplier name", "source", "reverse_charge", "itc_available"),
    defaults={"Supplier name": "", "Invoice Value": 0.0, PROLOGUE_NOTE_COLUMN: ""},
)


@dataclass(frozen=True)
class _RecoveredCandidate:
    books_row_id: str
    two_b_row_id: str
    score_total: float
    score_payload: object
    final_status: str
    mismatch_heads: tuple[str, ...]
    max_tax_diff: float
    date_gap: int


def load_purchase_dataframe(path: Path) -> pd.DataFrame:
    return load_register_dataframe(Path(path), PURCHASE_REGISTER_IMPORT)


def prepare_purchase_dataframe(df: pd.DataFrame) -> pd.DataFrame:
    return prepare_register_dataframe(df, PURCHASE_REGISTER_IMPORT)


def prepare_two_b_dataframe(rows: list[dict[str, object]]) -> pd.DataFrame:
    frame = pd.DataFrame(rows) if rows else pd.DataFrame(columns=_TWO_B_SCHEMA.required_columns)
    frame = frame.drop(columns=[APPROVED_SUPPLIER_GSTIN], errors="ignore")
    normalize_two_b_source_flags(frame)
    stamp_invoice_value_provenance(frame)
    return prepare_prologue_dataframe(frame, schema=_TWO_B_SCHEMA)


def build_purchase_dataset(
    df: pd.DataFrame,
    *,
    period: str = "",
    strip_leading_zeros: bool = True,
    strip_fy_suffix: bool = True,
    check_supplier_gstin: bool = False,
):
    working = df.copy()
    working[RECO_ROW_ID_COLUMN] = working["_prologue_row_id"].apply(lambda value: f"books:{int(value)}")
    if check_supplier_gstin:
        stamp_matching_supplier_gstin(working)
    return working, build_reco_dataset(
        working,
        dataset_id="books",
        role="anchor",
        period=period,
        columns=DatasetColumnMap(
            gstin=MATCHING_SUPPLIER_GSTIN if check_supplier_gstin else "Supplier GSTIN",
            invoice_value_provenance=INVOICE_VALUE_PROVENANCE_COLUMN,
            unresolved_supplier_gstin=UNRESOLVED_SUPPLIER_GSTIN if check_supplier_gstin else None,
        ),
        strip_leading_zeros=strip_leading_zeros,
        strip_fy_suffix=strip_fy_suffix,
    )


def build_two_b_dataset(
    df: pd.DataFrame,
    *,
    period: str = "",
    strip_leading_zeros: bool = True,
    strip_fy_suffix: bool = True,
    exclude_rcm: bool = False,
    exclude_ineligible: bool = False,
    check_supplier_gstin: bool = False,
):
    working = df.copy()
    working[RECO_ROW_ID_COLUMN] = working["_prologue_row_id"].apply(lambda value: f"gstr2b:{int(value)}")
    _stamp_exclusion_notes(working, exclude_rcm, exclude_ineligible)
    if check_supplier_gstin:
        stamp_matching_supplier_gstin(working)
    return working, build_reco_dataset(
        working,
        dataset_id="gstr2b",
        role="satellite",
        period=period,
        columns=DatasetColumnMap(
            gstin=MATCHING_SUPPLIER_GSTIN if check_supplier_gstin else "Supplier GSTIN",
            unresolved_supplier_gstin=UNRESOLVED_SUPPLIER_GSTIN if check_supplier_gstin else None,
            original_inv_ref=_ensure_original_inv_ref_column(working),
            invoice_value_provenance=INVOICE_VALUE_PROVENANCE_COLUMN,
        ),
        strip_leading_zeros=strip_leading_zeros,
        strip_fy_suffix=strip_fy_suffix,
    )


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
    include_source_ids: bool = False, two_b_from_portal: bool = False,
    preserve_books_source_tax: bool = False,
) -> PurchaseRecoWorkbookPayload:
    """Compatibility facade for the dedicated workbook-payload builder."""
    from .purchase_workbook_payload import build_purchase_workbook_payload as _build_payload

    return _build_payload(
        purchase_df=purchase_df,
        two_b_df=two_b_df,
        result=result,
        party_name_source=party_name_source,
        mismatch_tax_diff_cutoff=mismatch_tax_diff_cutoff,
        partywise_reco_mode=partywise_reco_mode,
        variance_color_mode=variance_color_mode,
        include_extra_sheets=include_extra_sheets,
        include_books_raw=include_books_raw,
        exclude_rcm=exclude_rcm,
        exclude_ineligible=exclude_ineligible,
        progress=progress,
        include_source_ids=include_source_ids, two_b_from_portal=two_b_from_portal,
        preserve_books_source_tax=preserve_books_source_tax,
    )


def _recover_mismatch_rematches(*, books_items: list[object], two_b_items: list[object], config: RecoConfig, cutoff: float, progress: RecoProgressReporter | None = None) -> list[_RecoveredCandidate]:
    buckets: dict[tuple[str, str], list[object]] = {}
    for item in two_b_items:
        row = getattr(item, "row", None)
        key = _rematch_key(row)
        if key is None:
            continue
        buckets.setdefault(key, []).append(item)

    candidates: list[_RecoveredCandidate] = []
    budget = CandidateBudget("Mismatch recovery", progress)
    checked = 0
    for books_item in books_items:
        books_row = getattr(books_item, "row", None)
        key = _rematch_key(books_row)
        if key is None:
            continue
        possible = buckets.get(key, [])
        budget.reserve(len(possible))
        for two_b_item in possible:
            checked += 1
            if checked % CANDIDATE_CHECK_INTERVAL == 0:
                budget.checkpoint()
            two_b_row = getattr(two_b_item, "row", None)
            if not isinstance(books_row, RecoRow) or not isinstance(two_b_row, RecoRow):
                continue
            score = score_pair(books_row, two_b_row, config)
            mismatch_heads = _tax_diff_heads_from_rows(books_row, two_b_row, cutoff)
            if float(score.total) < float(config.probable_score) and not mismatch_heads:
                continue
            candidates.append(
                _RecoveredCandidate(
                    books_row_id=str(getattr(books_item, "row_id", "")),
                    two_b_row_id=str(getattr(two_b_item, "row_id", "")),
                    score_total=float(score.total),
                    score_payload=score,
                    final_status=STATUS_MISMATCH if mismatch_heads else score.tier,
                    mismatch_heads=mismatch_heads,
                    max_tax_diff=_max_tax_diff_from_rows(books_row, two_b_row),
                    date_gap=_date_gap_days(books_row, two_b_row),
                )
            )

    candidates.sort(
        key=lambda item: (
            -{STATUS_MISMATCH: 0, STATUS_PROBABLE: 1, STATUS_STRONG: 2, STATUS_EXACT: 3}[item.final_status],
            -item.score_total,
            item.max_tax_diff,
            item.date_gap,
            row_source_order(item.books_row_id),
            row_source_order(item.two_b_row_id),
        )
    )
    selected: list[_RecoveredCandidate] = []
    used_books: set[str] = set()
    used_two_b: set[str] = set()
    for candidate in candidates:
        if candidate.books_row_id in used_books or candidate.two_b_row_id in used_two_b:
            continue
        used_books.add(candidate.books_row_id)
        used_two_b.add(candidate.two_b_row_id)
        selected.append(candidate)
    return selected


def _rematch_key(row: object) -> tuple[str, str] | None:
    if not isinstance(row, RecoRow):
        return None
    gstin = str(row.gstin or "").strip().upper()
    invoice_no = str(row.invoice_no_norm or "").strip()
    if not gstin or not invoice_no:
        return None
    return gstin, invoice_no


def _tier_from_total(score_total: float, config: RecoConfig) -> str:
    if score_total >= float(config.exact_score):
        return STATUS_EXACT
    if score_total >= float(config.strong_score):
        return STATUS_STRONG
    return STATUS_PROBABLE


def _tax_diff_heads_from_dicts(books_row: dict[str, object], two_b_row: dict[str, object], cutoff: float) -> tuple[str, ...]:
    # A Random Reco import can be either engine side.  If either row has only
    # Total Tax, compare combined tax rather than inventing head-wise variance.
    books_total = _effective_tax_total(books_row)
    two_b_total = _effective_tax_total(two_b_row)
    if books_total is not None or two_b_total is not None:
        left = books_total if books_total is not None else _head_tax_total(books_row)
        right = two_b_total if two_b_total is not None else _head_tax_total(two_b_row)
        if abs(left - right) <= cutoff:
            return ()
        return ("Total Tax",)
    heads: list[str] = []
    for column_name, _ in _TAX_HEAD_FIELDS:
        if abs(_number(books_row.get(column_name)) - _number(two_b_row.get(column_name))) > cutoff:
            heads.append(column_name)
    return tuple(heads)


def _uses_authoritative_total_tax(row: dict[str, object], value: object) -> bool:
    if value is None or str(value).strip() in {"", "<NA>", "nan"}:
        return False
    return bool(row.get("_tax_total_only")) or str(row.get("_tax_basis_type") or "") == "conflict_total_tax"


def _effective_tax_total(row: dict[str, object]) -> float | None:
    value = row.get("_authoritative_total_tax")
    return _number(value) if _uses_authoritative_total_tax(row, value) else None


def _head_tax_total(row: dict[str, object]) -> float:
    return sum(_number(row.get(column_name)) for column_name, _ in _TAX_HEAD_FIELDS)


def _tax_diff_heads_from_rows(books_row: RecoRow, two_b_row: RecoRow, cutoff: float) -> tuple[str, ...]:
    if books_row.combined_tax_override is not None or two_b_row.combined_tax_override is not None:
        if abs(float(books_row.total_tax) - float(two_b_row.total_tax)) <= cutoff:
            return ()
        return ("Total Tax",)
    heads: list[str] = []
    for display_name, attribute_name in _TAX_HEAD_FIELDS:
        if abs(float(getattr(books_row, attribute_name, 0.0) or 0.0) - float(getattr(two_b_row, attribute_name, 0.0) or 0.0)) > cutoff:
            heads.append(display_name)
    return tuple(heads)


def _max_tax_diff_from_rows(books_row: RecoRow, two_b_row: RecoRow) -> float:
    if books_row.combined_tax_override is not None or two_b_row.combined_tax_override is not None:
        return abs(float(books_row.total_tax) - float(two_b_row.total_tax))
    return max(
        abs(float(getattr(books_row, attribute_name, 0.0) or 0.0) - float(getattr(two_b_row, attribute_name, 0.0) or 0.0))
        for _, attribute_name in _TAX_HEAD_FIELDS
    )


def _date_gap_days(books_row: RecoRow, two_b_row: RecoRow) -> int:
    if books_row.invoice_date is None or two_b_row.invoice_date is None:
        return 10**6
    return abs((books_row.invoice_date - two_b_row.invoice_date).days)


def _append_tax_mismatch_reason(base_detail: object, cutoff: float, mismatch_heads: tuple[str, ...]) -> str:
    detail = str(base_detail or "").strip()
    reason = f"Tax diff beyond cutoff (> {cutoff:g}): {', '.join(mismatch_heads)}"
    return reason if not detail else f"{detail} | {reason}"


def _apply_mismatch_overrides(*, row: dict[str, object], books_row: dict[str, object], two_b_row: dict[str, object], cutoff: float, mismatch_heads: tuple[str, ...]) -> None:
    row["Status"] = STATUS_MISMATCH
    row["ALGO TIER"] = STATUS_MISMATCH
    row["Status Detail"] = _append_tax_mismatch_reason(row.get("Status Detail"), cutoff, mismatch_heads)
    row["3B Taxbl. Val."] = min(_number(books_row.get("Taxable value")), _number(two_b_row.get("Taxable value")))
    row["3B IGST"] = min(_number(books_row.get("IGST")), _number(two_b_row.get("IGST")))
    row["3B CGST"] = min(_number(books_row.get("CGST")), _number(two_b_row.get("CGST")))
    row["3B SGST"] = min(_number(books_row.get("SGST")), _number(two_b_row.get("SGST")))


def _number(value: object) -> float:
    try:
        return float(value or 0.0)
    except Exception:
        return 0.0


def _stamp_exclusion_notes(df: pd.DataFrame, exclude_rcm: bool, exclude_ineligible: bool) -> None:
    if not exclude_rcm and not exclude_ineligible:
        return
    rcm_mask = pd.Series(False, index=df.index)
    itc_mask = pd.Series(False, index=df.index)
    if exclude_rcm and "reverse_charge" in df.columns:
        rcm_mask = df["reverse_charge"].eq("Y")
    if exclude_ineligible and "itc_available" in df.columns:
        itc_mask = df["itc_available"].eq("N")
    for idx in df.index[rcm_mask | itc_mask]:
        parts = []
        if rcm_mask.at[idx]:
            parts.append("Excluded: RCM")
        if itc_mask.at[idx]:
            parts.append("Excluded: Ineligible")
        note = "; ".join(parts)
        existing = str(df.at[idx, PROLOGUE_NOTE_COLUMN] or "").strip()
        df.at[idx, PROLOGUE_NOTE_COLUMN] = note if not existing else f"{note}; {existing}"


def _normalise_two_b_flags(two_b_map: dict) -> None:
    for row in two_b_map.values():
        row["2B RCM"] = recognized_flag(row.get("reverse_charge"), "reverse_charge")
        row["2B ITC Avail"] = recognized_flag(row.get("itc_available"), "itc_available")


def _ensure_original_inv_ref_column(df: pd.DataFrame) -> str | None:
    for candidate in ("Original Invoice Ref", "Original Invoice Number", "oinum", "orig_inv_no", "Original Inv. No."):
        if candidate in df.columns:
            return candidate
    return None
