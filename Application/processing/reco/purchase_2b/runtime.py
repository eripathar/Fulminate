from __future__ import annotations

import asyncio
from dataclasses import dataclass, field, replace
from math import fsum
from typing import Callable, Mapping

import pandas as pd
from loguru import logger

from Application.mdlog import log_md, log_timed_phase
from Application.processing.algo.v2 import RecoConfig, ReconcileRequest, reconcile
from Application.processing.algo.v2.candidate_safety import PURCHASE_CANDIDATE_PAIR_LIMIT, CandidateBudget
from Application.processing.algo.v2.defaults import DEFAULT_TAX_AMOUNT_TOL
from Application.processing.algo.v2.prologue import PROLOGUE_EXCLUDED_PREFIX, PROLOGUE_NOTE_COLUMN
from Application.processing.algo.v2.prologue_tax_basis import round2
from Application.processing.algo.v2.progress import RecoProgressReporter
from Application.processing.reco.common.minimal_register import get_minimal_profile
from Application.processing.reco.common.minimal_result import build_minimal_reconcile_result
from Application.processing.reco.common.two_way_reco_defaults import RECO_EXCEL_OPTIONS, RecoExcelFormatting
from Application.processing.reco.common.two_way_reco_settings_profile import normalize_partywise_reco_mode

from .adapter import serialize_missing_period_plan
from .amendment_matching import AmendmentMatchingRows
from .config import build_purchase_reco_engine_config, normalize_purchase_reco_algo_config
from .conservation import validate_purchase_workbook
from .doc_type_matching import reconcile_with_document_types
from .full_reco_rows import STATUS_BOOKS_ONLY, STATUS_EXACT, STATUS_PROBABLE, STATUS_STRONG, STATUS_TWO_B_ONLY, sum_column
from .prep_purchase import (
    PurchaseRecoWorkbookPayload,
    build_purchase_dataset,
    build_purchase_workbook_payload,
    build_two_b_dataset,
    prepare_purchase_dataframe,
    prepare_two_b_dataframe,
)
from .two_b_flags import TWO_B_TAX_COLUMNS, two_b_flagged_tax, unclassified_tax_warning


@dataclass(frozen=True)
class PurchaseRecoV2PureResult:
    algo_result: object
    workbook_payload: PurchaseRecoWorkbookPayload
    purchase_df: pd.DataFrame
    two_b_df: pd.DataFrame
    counts_by_status: dict[str, int] = field(default_factory=dict)
    counts_by_algo_tier: dict[str, int] = field(default_factory=dict)
    counts_by_match_step: dict[str, int] = field(default_factory=dict)
    source_description: str = ""


def run_purchase_2b_v2_pure(
    *,
    purchase_df: pd.DataFrame,
    two_b_rows: list[dict[str, object]],
    periods: list[str],
    progress_callback: Callable[[str], None] | None = None,
    source_description: str = "",
    algo_config: Mapping[str, object] | None = None,
    match_tolerance: float = 0.05,
    taxable_tolerance: float = 5.0,
    date_tolerance_days: int = 0,
    fuzzy_threshold: float = 0.90,
    strip_leading_zeros: bool = True,
    party_name_source: str = "books",
    stop_callback: Callable[[], bool] | None = None,
    include_extra_sheets: bool = False,
    include_books_raw: bool = False,
    include_source_only_sheets: bool = True,
    exclude_rcm: bool = False,
    exclude_ineligible: bool = False,
    review_state: Mapping[str, object] | None = None,
    manual_satellite_import: bool = False,
    amendment_audit_rows: list[dict[str, object]] | None = None,
    confirmed_nil: bool = False,
    include_source_ids: bool = False,
    purchase_source_rules: bool = True,
) -> PurchaseRecoV2PureResult:
    if "_prologue_row_id" not in purchase_df.columns:
        purchase_df = prepare_purchase_dataframe(purchase_df)
    if purchase_df.empty:
        raise ValueError("Purchase Register: No rows found")
    if not two_b_rows and not amendment_audit_rows and not confirmed_nil:
        raise ValueError("2B_Conso: No rows found")
    apply_purchase_source_rules = purchase_source_rules and not manual_satellite_import

    _report(progress_callback, "Creating engine rows")
    _report(progress_callback, "2B Purchase Reco V2: Preparing datasets for algo...")
    with log_timed_phase("Purchase vs 2B | prepare algo datasets"):
        _raise_if_cancelled(stop_callback)
        # Random Reco supplies a second user import here.  It must keep its
        # import-only Total Tax authority instead of taking the portal 2B path.
        two_b_df = (
            prepare_purchase_dataframe(pd.DataFrame(two_b_rows))
            if manual_satellite_import
            else prepare_two_b_dataframe(list(two_b_rows))
        )
        normalized_algo_config = normalize_purchase_reco_algo_config(
            {key: value for key, value in dict(algo_config or {}).items() if key not in RECO_EXCEL_OPTIONS and key not in {"show_match_step", "show_algo_score", "show_suggested_3b", "hide_empty_amendment_columns", "unmatched_sheets_mode"}}
            or {
                "pass1_tax_probable_tol": match_tolerance if match_tolerance is not None else DEFAULT_TAX_AMOUNT_TOL,
                "pass1_taxable_probable_tol": taxable_tolerance,
                "pass1_date_probable_tol_days": date_tolerance_days,
                "pass1_inv_no_probable_percent": fuzzy_threshold * 100,
                "cleanup_ignore_leading_zeros": strip_leading_zeros,
            }
        )
        mismatch_tax_diff_cutoff = _resolve_mismatch_tax_diff_cutoff(algo_config)
        engine_config = build_purchase_reco_engine_config(normalized_algo_config)
        purchase_prepped, purchase_dataset = build_purchase_dataset(
            purchase_df,
            period=_first_period(periods),
            strip_leading_zeros=bool(engine_config["strip_leading_zeros"]),
            strip_fy_suffix=bool(engine_config["strip_fy_suffix"]),
            check_supplier_gstin=apply_purchase_source_rules,
        )
        two_b_prepped, two_b_dataset = build_two_b_dataset(
            two_b_df,
            period=_first_period(periods),
            strip_leading_zeros=bool(engine_config["strip_leading_zeros"]),
            strip_fy_suffix=bool(engine_config["strip_fy_suffix"]),
            exclude_rcm=exclude_rcm,
            exclude_ineligible=exclude_ineligible,
            check_supplier_gstin=apply_purchase_source_rules,
        )

    if not manual_satellite_import:
        engine_config["stage_b_pair_limit"] = PURCHASE_CANDIDATE_PAIR_LIMIT
    config = RecoConfig(anchor_dataset_id="books", tax_head_mismatch_cutoff=mismatch_tax_diff_cutoff, **engine_config)

    _report(
        progress_callback,
        f"2B Purchase Reco V2: Matching | purchase_rows={len(purchase_prepped)} | 2b_rows={len(two_b_prepped)} | source={source_description}",
    )
    _raise_if_cancelled(stop_callback)
    safety_reporter = RecoProgressReporter(None, stop_callback=stop_callback)
    with log_timed_phase("Purchase vs 2B | reconcile datasets"):
        if get_minimal_profile(purchase_df) is not None:
            algo_result, _ = build_minimal_reconcile_result(
                books_df=purchase_prepped,
                portal_df=two_b_prepped,
                books_dataset=purchase_dataset,
                portal_dataset=two_b_dataset,
                review_state=dict(review_state or {}),
                progress_callback=progress_callback,
                candidate_budget=CandidateBudget("Sparse register matching", safety_reporter) if not manual_satellite_import else None,
            )
        else:
            algo_result = reconcile_with_document_types(
                books_dataset=purchase_dataset,
                two_b_dataset=two_b_dataset,
            config=config,
            progress_callback=progress_callback,
            stop_callback=stop_callback,
        )
    _raise_if_cancelled(stop_callback)
    _report(
        progress_callback,
        (
            "2B Purchase Reco V2: Engine done | "
            f"pass1={_count_pass_steps(algo_result, 'pass1_')} | "
            f"pass2={_count_pass_steps(algo_result, 'pass2_')} | "
            f"pass3={_count_step_value(algo_result, 'pass3_reranked')}"
        ),
    )
    _report(progress_callback, "Building Full Reco, summaries, and unmatched output")
    with log_timed_phase("Purchase vs 2B | build workbook payload"):
        workbook_payload = build_purchase_workbook_payload(
            purchase_df=purchase_prepped,
            two_b_df=two_b_prepped,
            result=algo_result,
            party_name_source=party_name_source,
            mismatch_tax_diff_cutoff=mismatch_tax_diff_cutoff,
            partywise_reco_mode=_resolve_partywise_reco_mode(algo_config),
            variance_color_mode=_resolve_variance_color_mode(algo_config),
            include_extra_sheets=include_extra_sheets if manual_satellite_import else False,
            include_books_raw=include_books_raw,
            exclude_rcm=exclude_rcm,
            exclude_ineligible=exclude_ineligible,
            progress=safety_reporter,
            include_source_ids=include_source_ids, two_b_from_portal=not manual_satellite_import,
            preserve_books_source_tax=apply_purchase_source_rules,
        )
        workbook_payload = replace(
            workbook_payload,
            excel_formatting=RecoExcelFormatting.from_settings(algo_config),
            show_match_step=bool(dict(algo_config or {}).get("show_match_step", False)),
            show_algo_score=bool(dict(algo_config or {}).get("show_algo_score", False)),
            show_suggested_3b=bool(dict(algo_config or {}).get("show_suggested_3b", False)),
            hide_empty_amendment_columns=bool(dict(algo_config or {}).get("hide_empty_amendment_columns", True)),
            include_source_only_sheets=include_source_only_sheets and not manual_satellite_import and bool(
                dict(algo_config or {}).get("purchase_reco_include_source_only_sheets", True)
            ),
            unmatched_sheets_mode=(str(dict(algo_config or {}).get("unmatched_sheets_mode", "separate" if dict(algo_config or {}).get("purchase_reco_include_source_only_sheets", True) else "none")) if include_source_only_sheets and not manual_satellite_import else None),
        )
        if amendment_audit_rows:
            workbook_payload = replace(workbook_payload, amendment_audit_rows=list(amendment_audit_rows))
        if not manual_satellite_import:
            workbook_payload = replace(workbook_payload, two_b_tax_warning=unclassified_tax_warning(workbook_payload.two_b_conso))
            validate_purchase_workbook(algo_result, workbook_payload, purchase_prepped, two_b_prepped)
    if progress_callback:
        _report(progress_callback, (
            f"Final reconciliation counts\nAccepted pairings: {len(algo_result.matched_pairs):,}\n"
            f"Unresolved anchor rows: {len(algo_result.unmatched.get('books', ())):,}\n"
            f"Unresolved comparison rows: {len(algo_result.unmatched.get('gstr2b', ())):,}"
        ))
    return PurchaseRecoV2PureResult(
        algo_result=algo_result,
        workbook_payload=workbook_payload,
        purchase_df=purchase_prepped,
        two_b_df=two_b_prepped,
        counts_by_status=dict(workbook_payload.counts_by_status),
        counts_by_algo_tier=dict(workbook_payload.counts_by_algo_tier),
        counts_by_match_step=_count_match_steps(workbook_payload.full_reco),
        source_description=str(source_description or ""),
    )


def build_purchase_reco_audit(
    payload: PurchaseRecoWorkbookPayload,
    *,
    books_source_rows: int,
    two_b_source: list[dict[str, object]],
    amendments: AmendmentMatchingRows,
) -> dict[str, object]:
    available, unclassified = two_b_flagged_tax(payload.two_b_conso)
    notes = payload.two_b_conso.get(PROLOGUE_NOTE_COLUMN, pd.Series("", index=payload.two_b_conso.index))
    excluded = int(notes.fillna("").str.startswith(PROLOGUE_EXCLUDED_PREFIX).sum())
    full = payload.full_reco
    books_tax = sum_column(full, "Books Total Tax") if "Books Total Tax" in full else sum(
        sum_column(full, f"Books {head}") for head in TWO_B_TAX_COLUMNS
    )
    source_tax = fsum(float(row[head]) for row in two_b_source for head in TWO_B_TAX_COLUMNS)
    return {
        "totals": {
            "books_effective_tax": f"{round2(books_tax):.2f}",
            "two_b_source_tax": f"{round2(source_tax):.2f}",
            "two_b_flagged_available_tax": f"{round2(available.sum()):.2f}",
        },
        "counts": {
            "books_source_rows": books_source_rows,
            "books_effective_rows": len(payload.books),
            "two_b_source_rows": len(two_b_source),
            "two_b_accepted_rows": len(payload.two_b_conso) - excluded,
            "two_b_excluded_rows": excluded,
            "two_b_held_source_rows": sum(len(group) for group in amendments.held_source_members),
            "two_b_unclassified_rows": len(unclassified),
        },
        "correction_warnings": [
            *([payload.two_b_tax_warning] if payload.two_b_tax_warning else []),
            *(item["message"] for item in amendments.review_diagnostics),
        ],
    }


def build_purchase_reco_details(
    *,
    result: PurchaseRecoV2PureResult,
    review_state: dict[str, object] | None = None,
    missing_period_plan: object | None = None,
    supplier_gstin_mapping_application: dict[str, int] | None = None,
    include_detail_rows: bool = True,
) -> dict[str, object]:
    with log_timed_phase("Purchase vs 2B | build detail payload"):
        rows = []
        if include_detail_rows and result.workbook_payload is not None:
            rows = [_serialize_full_reco_row(row) for row in result.workbook_payload.full_reco.to_dict("records")]
        warning = result.workbook_payload.two_b_tax_warning if result.workbook_payload is not None else None
        return {
            "algo_version": "v2",
            **({"warnings": [warning]} if warning else {}),
            "source_description": result.source_description,
            "counts_by_status": dict(result.counts_by_status),
            "counts_by_algo_tier": dict(result.counts_by_algo_tier),
            "counts_by_match_step": dict(result.counts_by_match_step),
            "missing_period_plan": serialize_missing_period_plan(missing_period_plan),
            "review_state": dict(review_state or {}),
            "amendment_review_rows": [dict(row) for row in (result.workbook_payload.amendment_audit_rows or []) if row.get("Values") == "Review required"],
            "supplier_gstin_mapping_application": dict(supplier_gstin_mapping_application or {}),
            "matched_rows": [row for row in rows if row["status"] in {STATUS_EXACT, STATUS_STRONG, STATUS_PROBABLE}],
            "mismatched_rows": [row for row in rows if row["status"] == "Mismatch"],
            "unmatched_books_rows": [row for row in rows if row["status"] == STATUS_BOOKS_ONLY],
            "unmatched_2b_rows": [row for row in rows if row["status"] == STATUS_TWO_B_ONLY],
            "trace_rows": [row for row in rows if row["trace_summary"]],
        }


def _count_match_steps(df: pd.DataFrame) -> dict[str, int]:
    if df.empty or "Match Step" not in df.columns:
        return {}
    counts: dict[str, int] = {}
    for value in df["Match Step"].fillna("").astype(str):
        key = value.strip()
        if not key:
            continue
        counts[key] = counts.get(key, 0) + 1
    return counts


def _count_pass_steps(algo_result: object, prefix: str) -> int:
    counts_by_step = getattr(getattr(algo_result, "counts", None), "by_step", {}) or {}
    return int(sum(int(value) for key, value in counts_by_step.items() if str(key).startswith(prefix)))


def _count_step_value(algo_result: object, step_name: str) -> int:
    counts_by_step = getattr(getattr(algo_result, "counts", None), "by_step", {}) or {}
    return int(counts_by_step.get(step_name, 0) or 0)



def _serialize_full_reco_row(row: dict[str, object]) -> dict[str, object]:
    exact_text = str(row.get("exact matches") or "").strip()
    within_text = str(row.get("within tolerance") or "").strip()
    beyond_text = str(row.get("beyond tolerance") or "").strip()
    return {
        "books_serial_no": str(row.get("Books_S.No.") or "").strip(),
        "books_gstin": str(row.get("Books GSTIN") or "").strip(),
        "books_supplier_name": str(row.get("Books Supplier Name") or row.get("Party Name") or "").strip(),
        "books_invoice_number": str(row.get("Books Inv. No.") or "").strip(),
        "books_invoice_date": str(row.get("Books Inv. Dt.") or "").strip(),
        "two_b_gstin": str(row.get("2B GSTIN") or "").strip(),
        "two_b_supplier_name": str(row.get("2B Supplier Name") or row.get("Party Name") or "").strip(),
        "two_b_invoice_number": str(row.get("2B Inv. No.") or "").strip(),
        "two_b_invoice_date": str(row.get("2B Inv. Dt.") or "").strip(),
        "status": str(row.get("Status") or "").strip(),
        "status_display": str(row.get("Status") or "").strip(),
        "status_detail": str(row.get("Status Detail") or "").strip(),
        "match_step": str(row.get("Match Step") or "").strip(),
        "algo_tier": str(row.get("ALGO TIER") or "").strip(),
        "tier_cap_reason": str(row.get("Tier Cap Reason") or "").strip(),
        "algo_score": _to_float(row.get("ALGO SCORE")),
        "invoice_marker": str(row.get("Invoice Marker") or "").strip(),
        "invoice_match_basis": str(row.get("Invoice Match Basis") or "").strip(),
        "inv_value_marker": str(row.get("Inv. Value Marker") or "").strip(),
        "taxable_marker": str(row.get("Taxable Marker") or "").strip(),
        "tax_marker": str(row.get("Tax Marker") or "").strip(),
        "date_marker": str(row.get("Date Marker") or "").strip(),
        "trace_exact_text": exact_text,
        "trace_within_tolerance_text": within_text,
        "trace_beyond_tolerance_text": beyond_text,
        "trace_summary": " | ".join(part for part in (exact_text, within_text, beyond_text) if part),
    }


def _to_float(value: object) -> float:
    try:
        return float(value or 0.0)
    except Exception:
        return 0.0


def _first_period(periods: list[str]) -> str:
    return str(periods[0]) if periods else ""


def _resolve_mismatch_tax_diff_cutoff(algo_config: Mapping[str, object] | None) -> float:
    try:
        value = dict(algo_config or {}).get("pass2_mismatch_tax_diff_cutoff", 10.0)
        return max(0.0, float(10.0 if value is None else value))
    except Exception:
        return 10.0


def _resolve_partywise_reco_mode(algo_config: Mapping[str, object] | None) -> str:
    return normalize_partywise_reco_mode((algo_config or {}).get("partywise_reco_mode"))


def _resolve_variance_color_mode(algo_config: Mapping[str, object] | None) -> str:
    text = str(dict(algo_config or {}).get("variance_color_mode", "default_colors") or "default_colors").strip().lower()
    return "no_colors" if text == "no_colors" else "default_colors"


def _report(progress_callback: Callable[[str], None] | None, message: str) -> None:
    logger.info(message)
    log_md("info", message)
    if progress_callback:
        progress_callback(message)


def _raise_if_cancelled(stop_callback: Callable[[], bool] | None) -> None:
    if stop_callback and stop_callback():
        raise asyncio.CancelledError("Reco cancelled by user")


__all__ = ["PurchaseRecoV2PureResult", "build_purchase_reco_details", "run_purchase_2b_v2_pure"]
