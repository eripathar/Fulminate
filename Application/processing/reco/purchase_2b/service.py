from __future__ import annotations

import asyncio
from dataclasses import replace
from Application.processing.source_files.read_files import raw_file_run
from pathlib import Path
from typing import Callable

from loguru import logger

from Application.mdlog import log_md, log_timed_phase
from Application.processing.core import ArtifactRef, RecoRequest, RecoResult, RunCard, ServiceResult, StageEnum, StatusEnum
from Application.processing.reco.common import build_tier_summary, matched_tier_total

from .adapter import resolve_request_two_b_source, resolve_two_b_source, serialize_missing_period_plan
from .amendment_matching import final_rows_for_matching
from .conservation import books_source_members, validate_two_b_coverage
from .purchase_workbook import resolve_output_path, resolve_purchase_identity, write_purchase_workbook
from .purchase_input import PreparedSuppliedPurchase, _load_purchase_for_prologue, _purchase_input_label, _purchase_input_origin, _resolve_periods
from .review_state import apply_purchase_review_state, build_purchase_review_state
from .runtime import build_purchase_reco_audit, build_purchase_reco_details, run_purchase_2b_v2_pure
from .tally_vouchers import get_sheet_names
from Application.processing.conso.gstr2b_amendment_trace import build_amendment_trace_items

_MATCHED_ALGO_TIER_ORDER = ("Exact", "Strong", "Probable")


@raw_file_run
def prepare_purchase_vs_2b_service(
    request: RecoRequest,
    *,
    supplied_only: bool = False,
    prepared_inputs: PreparedSuppliedPurchase | None = None,
    progress_callback: Callable[[str], None] | None = None,
    stop_callback: Callable[[], bool] | None = None,
) -> ServiceResult[RecoResult]:
    _raise_if_cancelled(stop_callback)
    periods = _resolve_periods(request)
    _report(
        progress_callback,
        f"2B Purchase Reco V2: Preparing reco | months={len(periods)} | input={_purchase_input_label(request)}",
    )
    _report(progress_callback, "2B Purchase Reco V2: Loading purchase data...")
    with log_timed_phase("Purchase vs 2B | load purchase data"):
        purchase_df = prepared_inputs.books if prepared_inputs is not None else _load_purchase_for_prologue(request, supplied_only=supplied_only)
    _raise_if_cancelled(stop_callback)
    _report(progress_callback, f"2B Purchase Reco V2: Resolving 2B source rows | months={len(periods)}")
    with log_timed_phase("Purchase vs 2B | resolve 2B source"):
        source_resolution = prepared_inputs.two_b if prepared_inputs is not None else resolve_request_two_b_source(
            request, periods, progress_callback=progress_callback,
            allow_missing_periods=supplied_only, supplied_only=supplied_only,
        )
    prepared_amendments = final_rows_for_matching(source_resolution.rows, searched_periods=periods, check_supplier_gstin=True)
    _report(progress_callback, "2B Purchase Reco V2: Checking review requirements...")
    with log_timed_phase("Purchase vs 2B | build review state"):
        input_origin = _purchase_input_origin(request, supplied_only=supplied_only)
        review_state = build_purchase_review_state(
            purchase_df=purchase_df,
            missing_period_plan=source_resolution.missing_period_plan,
            allow_missing_periods_default=bool(request.allow_missing_periods),
            input_origin=input_origin,
            two_b_rows=prepared_amendments.match_rows,
        )
        trace_items = build_amendment_trace_items(source_resolution.rows, periods)
        review_state["amendment_trace_rows"] = [item.to_payload() for item in trace_items]
        review_state["amendment_trace_action"] = "continue_untraced"
        # TODO: Decide how to surface any invoices rejected by the 2B numeric validator before workbook export.
        review_state["source_diagnostics"] = list(source_resolution.diagnostics or []) + prepared_amendments.review_diagnostics
        review_state["requires_input"] = bool(review_state.get("requires_input") or trace_items)
    _report(
        progress_callback,
        (
            "2B Purchase Reco V2: Prologue ready | "
            f"missing_months={len(list((source_resolution.missing_period_plan.missing_periods if source_resolution.missing_period_plan else []) or []))} | "
            f"missing_invoice_values={len(list(review_state.get('missing_invoice_value_rows') or []))} | "
            f"negative_rows={len(list(review_state.get('negative_rows') or []))} | "
            f"split_groups={len(list(review_state.get('split_groups_without_date') or []))} | "
            f"2b_diagnostics={len(list(review_state.get('source_diagnostics') or []))}"
        ),
    )
    result = RecoResult(
        reco_kind=request.reco_kind,
        periods=periods,
        present_sources=_present_sources(source_resolution.rows, confirmed_nil=source_resolution.confirmed_nil),
        missing_sources=["gstr2b"] if source_resolution.missing_period_plan else [],
        summary={
            "purchase_row_count": int(len(purchase_df.index)),
            "two_b_row_count": int(len(source_resolution.rows)),
            "two_b_diagnostic_count": int(len(source_resolution.diagnostics or [])),
            "requires_input": int(bool(review_state.get("requires_input"))),
        },
        review_state=review_state,
        details={
            "algo_version": "v2",
            "source_description": source_resolution.source_description,
            "counts_by_status": {},
            "counts_by_match_step": {},
            "missing_period_plan": serialize_missing_period_plan(source_resolution.missing_period_plan),
            "matched_rows": [],
            "mismatched_rows": [],
            "unmatched_books_rows": [],
            "unmatched_2b_rows": [],
            "trace_rows": [],
        },
    )
    return ServiceResult(
        stage=StageEnum.RECO,
        status=StatusEnum.AWAITING_INPUT if bool(review_state.get("requires_input")) else StatusEnum.SUCCESS,
        data=result,
        run_card=RunCard(stage=StageEnum.RECO, status=StatusEnum.AWAITING_INPUT if bool(review_state.get("requires_input")) else StatusEnum.SUCCESS),
        message="Purchase vs 2B review required" if bool(review_state.get("requires_input")) else "Purchase vs 2B ready to run",
    )


@raw_file_run
def run_purchase_vs_2b_service(
    request: RecoRequest,
    *,
    supplied_only: bool = False,
    prepared_inputs: PreparedSuppliedPurchase | None = None,
    include_audit: bool = False,
    include_detail_rows: bool = True,
    destination: Path | None = None,
    progress_callback: Callable[[str], None] | None = None,
    stop_callback: Callable[[], bool] | None = None,
    output_path_callback: Callable[[Path], None] | None = None,
) -> ServiceResult[RecoResult]:
    _raise_if_cancelled(stop_callback)
    periods = _resolve_periods(request)
    _report(
        progress_callback,
        f"2B Purchase Reco V2: Loading purchase data | months={len(periods)} | input={_purchase_input_label(request)}",
    )
    with log_timed_phase("Purchase vs 2B | load purchase data"):
        prepared_purchase_df = prepared_inputs.books if prepared_inputs is not None else _load_purchase_for_prologue(request, supplied_only=supplied_only)
    _raise_if_cancelled(stop_callback)
    input_origin = _purchase_input_origin(request, supplied_only=supplied_only)
    submitted_review_state = dict(request.review_state or {})
    allow_missing_periods = bool(submitted_review_state.get("allow_missing_periods", request.allow_missing_periods))
    with log_timed_phase("Purchase vs 2B | resolve 2B source"):
        source_resolution = prepared_inputs.two_b if prepared_inputs is not None else resolve_request_two_b_source(
            request, periods, progress_callback=progress_callback,
            allow_missing_periods=allow_missing_periods, supplied_only=supplied_only,
        )
    trace_items = build_amendment_trace_items(source_resolution.rows, periods)
    if source_resolution.missing_period_plan is not None and not allow_missing_periods:
        prepare_result = prepare_purchase_vs_2b_service(request, supplied_only=supplied_only, prepared_inputs=prepared_inputs, progress_callback=progress_callback, stop_callback=stop_callback)
        prepare_result.message = "Purchase vs 2B missing periods require review before run"
        return prepare_result

    trace_rows: list[dict[str, object]] = []
    searched_periods = list(periods)
    if str(submitted_review_state.get("amendment_trace_action") or "").strip() == "trace_amendments":
        trace_periods = [item.original_period for item in trace_items]
        trace_periods = sorted({period for period in trace_periods if period and period not in set(periods)})
        if trace_periods:
            traced = resolve_two_b_source(
                base_dir=request.base_dir, gstin_folder=request.gstin_folder, periods=trace_periods,
                progress_callback=progress_callback, source_mode=request.execution_mode.value,
                allow_missing_periods=True, source_paths=list(request.gstr2b_paths) if supplied_only else [],
                supplied_only=supplied_only, preserve_document_identity=True,
            )
            trace_rows = list(traced.rows)
            missing_trace = traced.missing_period_plan.missing_periods if supplied_only and traced.missing_period_plan else ()
            searched_periods.extend(period for period in trace_periods if period not in missing_trace)
    amendment_rows = final_rows_for_matching(
        source_resolution.rows, trace_rows=trace_rows, searched_periods=searched_periods, export_amendment_fields=True, check_supplier_gstin=True,
    )
    if not request.review_state:
        with log_timed_phase("Purchase vs 2B | build pending review state"):
            pending = build_purchase_review_state(
                purchase_df=prepared_purchase_df, missing_period_plan=None,
                allow_missing_periods_default=bool(request.allow_missing_periods), input_origin=input_origin,
                two_b_rows=amendment_rows.match_rows,
            )
        if pending.get("requires_input") or trace_items:
            prepare_result = prepare_purchase_vs_2b_service(request, supplied_only=supplied_only, prepared_inputs=prepared_inputs, progress_callback=progress_callback, stop_callback=stop_callback)
            prepare_result.message = "Purchase vs 2B requires review before run"
            return prepare_result
    validate_two_b_coverage(len(source_resolution.rows), amendment_rows)
    with log_timed_phase("Purchase vs 2B | apply review state"):
        accepted_books = books_source_members(prepared_purchase_df)
        purchase_ready_df = apply_purchase_review_state(
            prepared_purchase_df,
            submitted_review_state,
            input_origin=input_origin,
            two_b_rows=amendment_rows.match_rows,
        )
        if books_source_members(purchase_ready_df) != accepted_books:
            raise RuntimeError("Purchase review did not preserve the accepted Books source rows.")
    mapping_application = dict(purchase_ready_df.attrs.get("supplier_gstin_mapping_application") or {})
    if mapping_application:
        _report(
            progress_callback,
            "2B Purchase Reco V2: Approved supplier GSTIN mappings applied: "
            f"{mapping_application.get('approved_mappings_applied', 0)}; "
            f"books rows enriched: {mapping_application.get('books_rows_enriched', 0)}; "
            f"skipped: {mapping_application.get('stale_or_invalid_mappings_skipped', 0)}",
        )
    _raise_if_cancelled(stop_callback)
    _report(
        progress_callback,
        (
            "2B Purchase Reco V2: Starting match engine | "
            f"months={len(periods)} | "
            f"purchase_rows={len(purchase_ready_df)} | "
            f"2b_rows={len(amendment_rows.match_rows)}"
        ),
    )
    _cfg = dict(request.algo_config or {})
    include_extra_sheets = bool(_cfg.get("include_extra_sheets", False))
    include_books_raw = (
        bool(_cfg.get("purchase_reco_preserve_original_books_import", False))
        and not str(request.purchase_import_ref or "").strip()
    )
    exclude_rcm = bool(_cfg.get("exclude_rcm", False))
    exclude_ineligible = bool(_cfg.get("exclude_ineligible", False))
    validate_with_sysgen = str(_cfg.get("purchase_sysgen_validation_source", "none") or "").strip().lower() == "sysgen_gstr3b"
    with log_timed_phase("Purchase vs 2B | run match engine"):
        pure_result = run_purchase_2b_v2_pure(
            purchase_df=purchase_ready_df,
            two_b_rows=amendment_rows.match_rows,
            periods=periods,
            progress_callback=progress_callback,
            source_description=source_resolution.source_description,
            algo_config=request.algo_config,
            match_tolerance=request.match_tolerance,
            taxable_tolerance=request.taxable_tolerance,
            date_tolerance_days=request.date_tolerance_days,
            fuzzy_threshold=request.fuzzy_threshold,
            strip_leading_zeros=request.strip_leading_zeros,
            party_name_source=request.party_name_source,
            stop_callback=stop_callback,
            include_extra_sheets=include_extra_sheets,
            include_books_raw=include_books_raw,
            exclude_rcm=exclude_rcm,
            exclude_ineligible=exclude_ineligible,
            review_state=dict(request.review_state or {}),
            amendment_audit_rows=amendment_rows.amendment_audit_rows,
            confirmed_nil=source_resolution.confirmed_nil,
        )
    books_raw_source_path = request.purchase_source_path or request.purchase_register_xlsx
    if supplied_only and source_resolution.missing_period_plan:
        pure_result = replace(pure_result, workbook_payload=replace(
            pure_result.workbook_payload,
            missing_coverage_periods=tuple(source_resolution.missing_period_plan.missing_periods),
        ))
    if include_books_raw and books_raw_source_path is not None:
        pure_result = replace(
            pure_result,
            workbook_payload=replace(
                pure_result.workbook_payload,
                books_raw_source_path=Path(books_raw_source_path),
                books_raw_sheet_name=request.purchase_sheet_name,
                books_raw_header_row=int(request.purchase_header_row or 1),
            ),
        )
    _raise_if_cancelled(stop_callback)
    validation_details: dict[str, object] = {}
    if validate_with_sysgen:
        _report(progress_callback, "2B Purchase Reco: Building SysGen GSTR-3B validation...")
        from .sysgen_validation import build_purchase_sysgen_validation

        validation_rows, validation_details = build_purchase_sysgen_validation(
            base_dir=Path(request.base_dir), gstin_folder=request.gstin_folder, periods=periods,
            two_b_rows=list(source_resolution.rows),
            gstr2b_paths=list(request.gstr2b_paths), gstr3b_paths=list(request.gstr3b_paths), progress_callback=progress_callback,
        )
        pure_result = replace(
            pure_result,
            workbook_payload=replace(pure_result.workbook_payload, validation_rows=validation_rows),
        )
    _report(
        progress_callback,
        (
            "2B Purchase Reco V2: Match complete | "
            f"matched_rows={_matched_algo_tier_total(pure_result.counts_by_algo_tier)} | "
            "building workbook..."
        ),
    )
    identity = resolve_purchase_identity(Path(request.base_dir), request.gstin_folder, supplied_only=supplied_only)
    out_path = destination or resolve_output_path(
        base_dir=Path(request.base_dir),
        gstin_folder=request.gstin_folder,
        periods=periods,
        identity=identity,
    )
    if output_path_callback:
        output_path_callback(Path(out_path))
    _raise_if_cancelled(stop_callback)
    with log_timed_phase("Purchase vs 2B | write workbook"):
        write_purchase_workbook(
            payload=pure_result.workbook_payload,
            out_path=out_path,
            progress_callback=progress_callback,
            stop_callback=stop_callback,
            purchase_identity=identity,
            export_metadata=dict(periods=periods) if supplied_only else
            dict(base_dir=request.base_dir, folder=request.gstin_folder, periods=periods),
        )
    _raise_if_cancelled(stop_callback)
    sheet_names = _safe_get_sheet_names(Path(out_path))
    result = RecoResult(
        reco_kind=request.reco_kind,
        output_path=Path(out_path),
        output_artifact=ArtifactRef(
            ref_id=f"purchase_vs_2b:{request.gstin_folder}:{Path(out_path).name}",
            kind="workbook",
            label=Path(out_path).name,
            path=Path(out_path),
        ),
        sheet_names=sheet_names,
        periods=periods,
        present_sources=_present_sources(source_resolution.rows, confirmed_nil=source_resolution.confirmed_nil),
        missing_sources=["gstr2b"] if source_resolution.missing_period_plan else [],
        summary=build_tier_summary(pure_result.counts_by_algo_tier, _MATCHED_ALGO_TIER_ORDER),
        review_state={**dict(request.review_state or {}), "source_diagnostics": list(source_resolution.diagnostics or []) + amendment_rows.review_diagnostics},
        details={
            **build_purchase_reco_details(
                result=pure_result,
                review_state=dict(request.review_state or {}),
                missing_period_plan=source_resolution.missing_period_plan,
                supplier_gstin_mapping_application=mapping_application,
                include_detail_rows=include_detail_rows,
            ),
            "sysgen_validation": validation_details,
            **({"audit": build_purchase_reco_audit(
                pure_result.workbook_payload, books_source_rows=len(prepared_purchase_df),
                two_b_source=source_resolution.rows, amendments=amendment_rows,
            )} if include_audit else {}),
        },
    )
    return ServiceResult(
        stage=StageEnum.RECO,
        status=StatusEnum.SUCCESS,
        data=result,
        run_card=RunCard(stage=StageEnum.RECO, status=StatusEnum.SUCCESS),
        message=f"Purchase vs 2B reconciliation complete: {Path(out_path).name}{amendment_rows.review_notice}",
        artifacts=[result.output_artifact] if result.output_artifact is not None else [],
    )


def _present_sources(two_b_rows: list[dict[str, object]], *, confirmed_nil: bool = False) -> list[str]:
    sources = {"purchase_register"}
    if two_b_rows or confirmed_nil:
        sources.add("gstr2b")
    return sorted(sources)


def _matched_algo_tier_total(counts_by_algo_tier: dict[str, int]) -> int:
    return matched_tier_total(counts_by_algo_tier, _MATCHED_ALGO_TIER_ORDER)


def _safe_get_sheet_names(path: Path) -> list[str]:
    try:
        return [str(name) for name in get_sheet_names(path)]
    except Exception:
        return []


def _report(progress_callback: Callable[[str], None] | None, message: str) -> None:
    logger.info(message)
    log_md("info", message)
    if progress_callback:
        progress_callback(message)


def _raise_if_cancelled(stop_callback: Callable[[], bool] | None) -> None:
    if stop_callback and stop_callback():
        raise asyncio.CancelledError("Reco cancelled by user")


__all__ = [
    "apply_purchase_review_state",
    "build_purchase_review_state",
    "prepare_purchase_vs_2b_service",
    "run_purchase_vs_2b_service",
]
