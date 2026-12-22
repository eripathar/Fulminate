"""Typed reconciliation service entrypoints."""

from __future__ import annotations

import asyncio
from contextlib import nullcontext
from pathlib import Path
from typing import Callable

from loguru import logger

from Application.processing.source_files.pdf_validation import pdf_validation_scope
from Application.processing.source_files.read_files import raw_file_run
from Application.mdlog import log_md, log_timed_phase
from Application.processing.core import ArtifactRef, RecoRequest, RecoResult, RunCard, ServiceResult, StageEnum, StatusEnum
from Application.processing.ingestion.periods import get_fy_periods
from Application.processing.reco.gstr3b_2b import run_gstr3b_vs_two_b
from Application.processing.reco.gstr3b_gstr1.pdf_workflow import run_pdf_reco
from Application.processing.reco.three_b_sources import missing_payload, resolve_three_b_reco_sources
from Application.processing.reco.purchase_2b.service import prepare_purchase_vs_2b_service, run_purchase_vs_2b_service
from Application.processing.reco.random_reco.service import prepare_random_reco_service, run_random_reco_service
from Application.processing.reco.sales_gstr1.service import prepare_sales_vs_gstr1_service, run_sales_vs_gstr1_service
from Application.processing.reco.gstr1_ewb_einv.service import prepare_outward_reco_service, run_outward_reco_service
from Application.processing.reco.gstr1_ewb_einv.models import RecoInputError
from Application.processing.reco.annual_8a_2b.service import prepare_8a_vs_2b_service, run_8a_vs_2b_service


@raw_file_run
def prepare_reco_service(
    request: RecoRequest,
    *,
    progress_callback: Callable[[str], None] | None = None,
    stop_callback: Callable[[], bool] | None = None,
) -> ServiceResult[RecoResult]:
    try:
        reco_kind = str(request.reco_kind or "").strip().lower()
        with log_timed_phase(f"Reco prepare | kind={reco_kind or 'unknown'}"):
            if reco_kind == "random_reco":
                return prepare_random_reco_service(request, progress_callback=progress_callback, stop_callback=stop_callback)
            if reco_kind == "gstr8a_vs_2b":
                return prepare_8a_vs_2b_service(request, progress_callback=progress_callback, stop_callback=stop_callback)
            if reco_kind == "purchase_vs_2b":
                return prepare_purchase_vs_2b_service(request, progress_callback=progress_callback, stop_callback=stop_callback)
            if reco_kind == "sales_vs_gstr1":
                return prepare_sales_vs_gstr1_service(request, progress_callback=progress_callback, stop_callback=stop_callback)
            if reco_kind == "outward_vs_ewb_einv":
                return prepare_outward_reco_service(request, progress_callback=progress_callback, stop_callback=stop_callback)
            if reco_kind in {"gstr1_vs_3b", "gstr1_3b"}:
                _raise_if_cancelled(stop_callback)
                return _prepare_three_b_reco(request, "gstr1_vs_3b")
            if reco_kind in {"gstr3b_vs_2b", "gstr3b_2b"}:
                _raise_if_cancelled(stop_callback)
                return _prepare_three_b_reco(request, "gstr3b_vs_2b")
            return _unsupported_result(request, f"Unsupported reco_kind for prepare: {request.reco_kind}")
    except Exception as exc:
        return _failed_result(request, exc)


@raw_file_run
def run_reco_service(
    request: RecoRequest,
    *,
    progress_callback: Callable[[str], None] | None = None,
    stop_callback: Callable[[], bool] | None = None,
    output_path_callback: Callable[[Path], None] | None = None,
) -> ServiceResult[RecoResult]:
    try:
        reco_kind = str(request.reco_kind or "").strip().lower()
        with log_timed_phase(f"Reco run | kind={reco_kind or 'unknown'}"):
            if reco_kind == "random_reco":
                return run_random_reco_service(
                    request,
                    progress_callback=progress_callback,
                    stop_callback=stop_callback,
                    output_path_callback=output_path_callback,
                )
            if reco_kind == "gstr8a_vs_2b":
                return run_8a_vs_2b_service(request, progress_callback=progress_callback, stop_callback=stop_callback, output_path_callback=output_path_callback)
            if reco_kind == "purchase_vs_2b":
                return run_purchase_vs_2b_service(
                    request,
                    progress_callback=progress_callback,
                    stop_callback=stop_callback,
                    output_path_callback=output_path_callback,
                )
            if reco_kind == "sales_vs_gstr1":
                return run_sales_vs_gstr1_service(
                    request,
                    progress_callback=progress_callback,
                    stop_callback=stop_callback,
                    output_path_callback=output_path_callback,
                )
            if reco_kind == "outward_vs_ewb_einv":
                return run_outward_reco_service(
                    request,
                    progress_callback=progress_callback,
                    stop_callback=stop_callback,
                    output_path_callback=output_path_callback,
                )
            if reco_kind in {"gstr1_vs_3b", "gstr1_3b"}:
                return run_gstr1_vs_3b_service(
                    request,
                    progress_callback=progress_callback,
                    stop_callback=stop_callback,
                    output_path_callback=output_path_callback,
                )
            if reco_kind in {"gstr3b_vs_2b", "gstr3b_2b"}:
                return run_gstr3b_vs_2b_service(
                    request,
                    progress_callback=progress_callback,
                    stop_callback=stop_callback,
                    output_path_callback=output_path_callback,
                )
            return _unsupported_result(request, f"Unsupported reco_kind for run: {request.reco_kind}")
    except Exception as exc:
        return _failed_result(request, exc)


@raw_file_run
def run_gstr3b_vs_2b_service(
    request: RecoRequest,
    *,
    progress_callback: Callable[[str], None] | None = None,
    stop_callback: Callable[[], bool] | None = None,
    output_path_callback: Callable[[Path], None] | None = None,
) -> ServiceResult[RecoResult]:
    try:
        periods, sources, runnable, missing = _resolve_three_b_request(request, "gstr3b_vs_2b")
        if missing and not request.allow_missing_periods:
            return _missing_three_b_result(request, periods, runnable, missing)
        if not runnable:
            return _failed_result(request, "No periods have both GSTR-2B and GSTR-3B sources available.")
        _raise_if_cancelled(stop_callback)
        with log_timed_phase("GSTR3B vs 2B | reconcile"):
            output = run_gstr3b_vs_two_b(base_dir=Path(request.base_dir), gstin_folder=request.gstin_folder, periods=runnable, sources=sources, progress_callback=progress_callback, output_path_callback=output_path_callback, stop_callback=stop_callback)
        _raise_if_cancelled(stop_callback)
        return _three_b_success(request, "gstr3b_vs_2b", output.output_path, runnable, output.mismatch_periods, missing)
    except Exception as exc:
        return _failed_result(request, str(exc))


@raw_file_run
def run_gstr1_vs_3b_service(
    request: RecoRequest,
    *,
    progress_callback: Callable[[str], None] | None = None,
    stop_callback: Callable[[], bool] | None = None,
    output_path_callback: Callable[[Path], None] | None = None,
) -> ServiceResult[RecoResult]:
    try:
        periods, sources, runnable, missing = _resolve_three_b_request(request, "gstr1_vs_3b")
        if missing and not request.allow_missing_periods:
            return _missing_three_b_result(request, periods, runnable, missing)
        if not runnable:
            return _failed_result(request, "No periods have both GSTR-1 and GSTR-3B sources available.")
        _raise_if_cancelled(stop_callback)
        with log_timed_phase("GSTR3B vs GSTR1 | reconcile"):
            output = run_pdf_reco(base_dir=Path(request.base_dir), gstin_folder=request.gstin_folder, periods=periods, sources=sources, progress_callback=progress_callback, output_path_callback=output_path_callback, stop_callback=stop_callback)
        _raise_if_cancelled(stop_callback)
        result = _three_b_success(request, "gstr1_vs_3b", output.output_path, runnable, output.mismatch_periods, missing)
        result.data.details["unavailable_periods"] = output.unavailable_periods
        if output.unavailable_periods:
            result.message = "Reconciliation complete with unavailable data; review #N/A cells in the workbook."
        return result
    except Exception as exc:
        return _failed_result(request, str(exc))


def _prepare_three_b_reco(request: RecoRequest, kind: str) -> ServiceResult[RecoResult]:
    periods, _sources, runnable, missing = _resolve_three_b_request(request, kind)
    return _missing_three_b_result(request, periods, runnable, missing) if missing else _ready_result(request, f"{kind} ready to run")


def _resolve_three_b_request(request: RecoRequest, kind: str):
    periods = [str(period).strip() for period in request.periods if str(period).strip()] or list(get_fy_periods(str(request.fy or "").strip()))
    prefer_sysgen_pdf = kind == "gstr3b_vs_2b"
    with pdf_validation_scope() if prefer_sysgen_pdf else nullcontext():
        sources = resolve_three_b_reco_sources(
            base_dir=Path(request.base_dir), gstin_folder=request.gstin_folder, periods=periods,
            gstr1_paths=list(request.gstr1_paths), gstr1_pdf_paths=list(request.gstr1_pdf_paths),
            gstr2b_paths=list(request.gstr2b_paths), gstr3b_paths=list(request.gstr3b_paths),
            prefer_sysgen_pdf=prefer_sysgen_pdf, require_filed_pdf=kind == "gstr1_vs_3b",
        )
    runnable, missing = missing_payload(kind, periods, sources)
    return periods, sources, runnable, missing


def _missing_three_b_result(request: RecoRequest, periods: list[str], runnable: list[str], missing: dict[str, list[str]]) -> ServiceResult[RecoResult]:
    missing_periods = sorted({period for values in missing.values() for period in values})
    plan = {"periods": missing_periods, "missing_periods": missing_periods, "labels": ", ".join(missing), "payload": missing, "return_label": "GST returns", "available_periods": runnable}
    result = RecoResult(reco_kind=request.reco_kind, periods=periods, missing_sources=list(missing), review_state={"missing_period_plan": plan}, details={"missing_period_plan": plan})
    message = ("Missing or conflicting return PDFs require review before reconciliation"
               if request.reco_kind in {"gstr1_vs_3b", "gstr1_3b"}
               else "Missing return data requires review before reconciliation")
    return ServiceResult(stage=StageEnum.RECO, status=StatusEnum.AWAITING_INPUT, data=result, run_card=RunCard(stage=StageEnum.RECO, status=StatusEnum.AWAITING_INPUT), message=message)


def _three_b_success(request: RecoRequest, kind: str, output_path: Path, periods: list[str], mismatches: list[str], missing: dict[str, list[str]]) -> ServiceResult[RecoResult]:
    artifact = ArtifactRef(ref_id=f"{kind}:{request.gstin_folder}:{output_path.name}", kind="workbook", label=output_path.name, path=output_path)
    result = RecoResult(reco_kind=kind, output_path=output_path, output_artifact=artifact, periods=periods, present_sources=["gstr3b", "gstr1" if kind == "gstr1_vs_3b" else "gstr2b"], missing_sources=list(missing), summary={"period_count": len(periods), "mismatch_period_count": len(mismatches), "missing_period_count": len({period for values in missing.values() for period in values})}, details={"mismatch_periods": mismatches, "missing": missing})
    return ServiceResult(stage=StageEnum.RECO, status=StatusEnum.SUCCESS, data=result, run_card=RunCard(stage=StageEnum.RECO, status=StatusEnum.SUCCESS), message=f"Reconciliation complete: {output_path.name}", artifacts=[artifact])


def _ready_result(request: RecoRequest, message: str) -> ServiceResult[RecoResult]:
    return ServiceResult(
        stage=StageEnum.RECO,
        status=StatusEnum.SUCCESS,
        data=RecoResult(reco_kind=request.reco_kind, periods=list(request.periods or [])),
        run_card=RunCard(stage=StageEnum.RECO, status=StatusEnum.SUCCESS),
        message=message,
    )


def _unsupported_result(request: RecoRequest, message: str) -> ServiceResult[RecoResult]:
    return ServiceResult(
        stage=StageEnum.RECO,
        status=StatusEnum.FAILED,
        data=RecoResult(reco_kind=request.reco_kind, periods=list(request.periods or [])),
        run_card=RunCard(stage=StageEnum.RECO, status=StatusEnum.FAILED),
        message=message,
        reason_codes=["unsupported_reco_kind"],
        errors=[message],
    )


def _failed_result(request: RecoRequest, message: str | Exception) -> ServiceResult[RecoResult]:
    input_error = message if isinstance(message, RecoInputError) else None
    text = str(message)
    details = {"input_error": input_error.diagnostic()} if input_error else {}
    return ServiceResult(
        stage=StageEnum.RECO,
        status=StatusEnum.FAILED,
        data=RecoResult(reco_kind=request.reco_kind, periods=list(request.periods or []), details=details),
        run_card=RunCard(stage=StageEnum.RECO, status=StatusEnum.FAILED),
        message=text,
        reason_codes=["reco_input_invalid"] if input_error else ["reco_failed"],
        errors=[text],
        diagnostics=[input_error.diagnostic()] if input_error else [],
    )


def _raise_if_cancelled(stop_callback: Callable[[], bool] | None) -> None:
    if stop_callback and stop_callback():
        raise asyncio.CancelledError("Reco cancelled by user")


def _report(progress_callback: Callable[[str], None] | None, message: str) -> None:
    logger.info(message)
    log_md("info", message)
    if progress_callback:
        progress_callback(message)


__all__ = ["prepare_reco_service", "run_reco_service"]
