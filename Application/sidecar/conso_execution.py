"""Shared consolidation execution; adapters choose whether native output opening is wanted."""
from __future__ import annotations

import asyncio
from pathlib import Path
from typing import Any, Callable, Dict, List

from Application.sidecar.models import ConsoJobStartRequest
from Application.sidecar.operation_tasks import await_thread
from Application.sidecar.conso_missing_downloads import (
    download_missing_returns as _download_missing_returns,
    wait_for_job_action as _wait_for_job_action,
    wait_for_missing_action as _wait_for_missing_action,
)
from Application.sidecar.conso_route_support import (
    build_validation_period_summary as _build_validation_period_summary,
    find_missing_export_periods as _find_missing_export_periods,
    find_missing_validation_periods as _find_missing_validation_periods,
    get_2b_conso_display_settings as _get_2b_conso_display_settings,
    get_conso_export_settings as _get_conso_export_settings,
    get_gstr1_conso_validation_mode as _get_gstr1_conso_validation_mode,
    get_gstr2b_source_mode as _get_gstr2b_source_mode,
    normalize_periods as _normalize_periods,
    open_output_folder as _open_output_folder,
    read_2b_conso_warnings as _read_2b_conso_warnings,
    run_conso_stage as _run_conso_stage,
    summarize_2b_conso_validation as _summarize_2b_conso_validation,
)
async def _execute_conso_job(
    *,
    req: ConsoJobStartRequest,
    download_dir: Path,
    source_dir: Path,
    refresh_sources: Callable[[], None],
    extend_source_periods: Callable[[List[str]], None],
    periods: List[str],
    return_type: str,
    job: Dict[str, Any],
    open_outputs: bool = True,
) -> Dict[str, Any]:
    from Application.processing.conso.gstr1 import export_gstr1_conso
    from Application.processing.conso.gstr2b import MissingTwoBDataError, collect_gstr2b_conso_rows, export_gstr2b_conso
    from Application.processing.conso.sysgen_preflight import preflight_sysgen
    from Application.processing.exporters.returns.returns_export import export_returns
    if req.validate_flag and return_type == "GSTR3B":
        _append_message(job, "GSTR3B SysGen validation is WIP; the exported validation sheet can contain partial or missing values.")

    if req.validate_flag and return_type == "GSTR2B":
        display_settings = dict(job.get("settings_snapshot", {}).get("two_b") or _get_2b_conso_display_settings())
        if display_settings.pop("include_filed_3b", False):
            display_settings["filed_3b_root"] = download_dir
        sysgen_records = {}
        checked_sysgen = set()

        async def check_sysgen(selected):
            unchecked = [period for period in selected if period not in checked_sysgen]
            if unchecked:
                records = await _run_conso_stage(
                    job, "Checking the SysGen extraction cache...", preflight_sysgen,
                    source_dir, req.gstin_folder, unchecked, lambda message: _append_message(job, message),
                )
                for period in unchecked:
                    sysgen_records.pop(period, None)
                sysgen_records.update(records)
                checked_sysgen.update(unchecked)

        await check_sysgen(periods)
        missing = await _run_conso_stage(job, "Checking GSTR 2B and SysGen GSTR 3B files...", _find_missing_validation_periods,
            download_dir=source_dir,
            gstin_folder=req.gstin_folder,
            periods=periods, progress_callback=lambda message: _append_message(job, message), sysgen_records=sysgen_records,
        )
        if missing:
            action = await _wait_for_missing_action(job, missing)
            if action == "cancel":
                job["status"] = "done"
                return {"cancelled": True, "message": "Conso validation cancelled"}
            if action != "proceed":
                try:
                    await _download_missing_returns(
                        session_id=str(job.get("session_id") or req.session_id or ""),
                        download_dir=download_dir,
                        gstin_folder=req.gstin_folder,
                        missing=missing,
                        action=action,
                        report_cb=lambda message: _append_message(job, message),
                    )
                except Exception as exc:
                    next_action = await _wait_for_missing_action(
                        job,
                        missing,
                        prompt_message=f"Missing return download failed: {exc}. Continue with available periods or close.",
                    )
                    if next_action == "cancel":
                        job["status"] = "done"
                        return {"cancelled": True, "message": "Conso validation cancelled"}
                finally:
                    await await_thread(refresh_sources)
                    if action in {"download_3b_sysgen", "download_all"}:
                        checked_sysgen.difference_update(missing.get("GSTR3B SysGen PDF", []))
        source_mode = "json" if source_dir != download_dir else job.get("settings_snapshot", {}).get("source_mode", _get_gstr2b_source_mode())
        allow_missing_periods = bool(missing)
        periods, trace_rows, searched_periods, staging_cancelled = await _stage_gstr2b_amendments(
            req=req, download_dir=download_dir, source_dir=source_dir,
            extend_source_periods=extend_source_periods, periods=periods,
            source_mode=source_mode, job=job, collect_rows=collect_gstr2b_conso_rows,
        )
        job["activity_periods"] = list(periods)
        if staging_cancelled:
            job["status"] = "done"
            return {"cancelled": True, "message": "Conso validation cancelled"}
        await check_sysgen(periods)
        expanded_missing = await _run_conso_stage(job, "Checking files for the selected periods...", _find_missing_validation_periods,
            download_dir=source_dir, gstin_folder=req.gstin_folder, periods=periods,
            progress_callback=lambda message: _append_message(job, message), sysgen_records=sysgen_records,
        )
        new_missing = {
            label: [period for period in values if period not in missing.get(label, [])]
            for label, values in expanded_missing.items()
        }
        new_missing = {label: values for label, values in new_missing.items() if values}
        if new_missing:
            action = await _wait_for_missing_action(job, new_missing)
            if action == "cancel":
                job["status"] = "done"
                return {"cancelled": True, "message": "Conso validation cancelled"}
            if action != "proceed":
                await _download_missing_returns(
                    session_id=str(job.get("session_id") or req.session_id or ""),
                    download_dir=download_dir, gstin_folder=req.gstin_folder,
                    missing=new_missing, action=action,
                    report_cb=lambda message: _append_message(job, message),
                )
                await await_thread(refresh_sources)
                if action in {"download_3b_sysgen", "download_all"}:
                    checked_sysgen.difference_update(new_missing.get("GSTR3B SysGen PDF", []))
            allow_missing_periods = action == "proceed"
        await check_sysgen(periods)
        validation_result = {}
        try:
            job["finishing_workbook"] = True
            created_file, source_desc = await _run_conso_stage(job, "Preparing GSTR 2B and SysGen GSTR 3B validation...",
                export_gstr2b_conso,
                base_dir=source_dir,
                gstin_folder=req.gstin_folder,
                periods=periods,
                progress_callback=lambda message: _append_message(job, message),
                source_mode=source_mode,
                allow_missing_periods=allow_missing_periods,
                amendment_trace_rows=trace_rows,
                searched_amendment_periods=searched_periods,
                sysgen_records=sysgen_records,
                validation_result=validation_result,
                return_source=True,
                **display_settings,
            )
        except MissingTwoBDataError as exc:
            job["finishing_workbook"] = False
            if job.get("status") == "stopping":
                return {"cancelled": True, "message": "Conso cancelled"}
            action = await _wait_for_missing_action(job, {"GSTR2B JSON": list(exc.missing_periods)})
            if action == "cancel":
                job["status"] = "done"
                return {"cancelled": True, "message": "Conso validation cancelled"}
            if action != "proceed":
                try:
                    await _download_missing_returns(
                        session_id=str(job.get("session_id") or req.session_id or ""),
                        download_dir=download_dir,
                        gstin_folder=req.gstin_folder,
                        missing={"GSTR2B JSON": list(exc.missing_periods)},
                        action=action,
                        report_cb=lambda message: _append_message(job, message),
                    )
                except Exception as download_exc:
                    next_action = await _wait_for_missing_action(
                        job,
                        {"GSTR2B JSON": list(exc.missing_periods)},
                        prompt_message=f"Missing return download failed: {download_exc}. Continue with available periods or close.",
                    )
                    if next_action == "cancel":
                        job["status"] = "done"
                        return {"cancelled": True, "message": "Conso validation cancelled"}
                finally:
                    await await_thread(refresh_sources)
            job["finishing_workbook"] = True
            created_file, source_desc = await _run_conso_stage(job, "Preparing GSTR 2B and SysGen GSTR 3B validation...",
                export_gstr2b_conso,
                base_dir=source_dir,
                gstin_folder=req.gstin_folder,
                periods=periods,
                progress_callback=lambda message: _append_message(job, message),
                source_mode=source_mode,
                allow_missing_periods=True,
                amendment_trace_rows=trace_rows,
                searched_amendment_periods=searched_periods,
                sysgen_records=sysgen_records,
                validation_result=validation_result,
                return_source=True,
                **display_settings,
            )

        summary = (validation_result or
                   await _run_conso_stage(job, "Reading the validation results...", _summarize_2b_conso_validation, created_file)) if created_file else None
        final_missing = await _run_conso_stage(job, "Checking the final source coverage...", _find_missing_validation_periods,
            download_dir=source_dir,
            gstin_folder=req.gstin_folder,
            periods=periods, progress_callback=lambda message: _append_message(job, message), sysgen_records=sysgen_records,
        )
        unvalidated = [period for period in (summary or {}).get("not_validated_periods", [])
                       if not any(period in values for values in final_missing.values())]
        if unvalidated:
            final_missing["SysGen validation unavailable"] = unvalidated
        period_summary = _build_validation_period_summary(
            periods,
            mismatch_periods=list((summary or {}).get("mismatch_periods", [])),
            missing_by_source=final_missing,
            review_periods=list((summary or {}).get("review_periods", [])),
        )
        folder_error = _open_output_folder(created_file.parent) if open_outputs and created_file and source_dir == download_dir else ""
        if created_file:
            _append_message(job, f"GSTR2B validation conso complete: {created_file.name} | Source: {source_desc}")
        return {
            "return_type": return_type,
            "validate": True,
            "output_path": str(created_file) if created_file else "",
            "source_desc": source_desc,
            "validation_summary": summary,
            "warnings": await await_thread(_read_2b_conso_warnings, created_file) if created_file else [],
            "period_summary": period_summary,
            "folder_open_error": folder_error,
            "message": "GSTR2B validation conso complete" if created_file else "GSTR2B validation conso: no data found",
        }
    missing_export = await _run_conso_stage(job, "Checking return files...", _find_missing_export_periods,
        download_dir=source_dir,
        gstin_folder=req.gstin_folder,
        periods=periods,
        return_types=[return_type],
    )
    if missing_export:
        action = await _wait_for_missing_action(job, missing_export)
        if action == "cancel":
            job["status"] = "done"
            return {"cancelled": True, "message": "Conso export cancelled"}
        if action != "proceed":
            try:
                await _download_missing_returns(
                    session_id=str(job.get("session_id") or req.session_id or ""),
                    download_dir=download_dir,
                    gstin_folder=req.gstin_folder,
                    missing=missing_export,
                    action=action,
                    report_cb=lambda message: _append_message(job, message),
                )
            except Exception as exc:
                next_action = await _wait_for_missing_action(
                    job,
                    missing_export,
                    prompt_message=f"Missing return download failed: {exc}. Continue with available periods or close.",
                )
                if next_action == "cancel":
                    job["status"] = "done"
                    return {"cancelled": True, "message": "Conso export cancelled"}
            finally:
                await await_thread(refresh_sources)

    if req.validate_flag and return_type == "GSTR1":
        job["finishing_workbook"] = True
        created_file, source_desc, validation_summary = await await_thread(
            export_gstr1_conso,
            base_dir=source_dir,
            gstin_folder=req.gstin_folder,
            periods=periods,
            progress_callback=lambda message: _append_message(job, message),
            return_source=True,
            gstr1_originals_dir=download_dir if source_dir != download_dir else None,
            gstr1_validation_mode=job.get("settings_snapshot", {}).get("gstr1_validation_mode", _get_gstr1_conso_validation_mode()),
            **job.get("settings_snapshot", {}).get("export", _get_conso_export_settings()),
        )
        folder_error = _open_output_folder(created_file.parent) if open_outputs and created_file and source_dir == download_dir else ""
        review_periods = list(getattr(validation_summary, "periods_needing_review", []) or [])
        validation_status = "success"
        validation_message = "GSTR1 export-time validation snapshot: PDF totals match ZIP totals."
        if validation_summary is not None and getattr(validation_summary, "has_errors", False):
            validation_status = "errors"
            validation_message = "GSTR1 export-time validation completed with errors."
        elif validation_summary is not None and getattr(validation_summary, "has_mismatches", False):
            validation_status = "mismatches"
            validation_message = "GSTR1 export-time validation completed with mismatches."
        if review_periods:
            validation_message = "GSTR1 validation: Review needed for Table 10. See the validation sheet."
        if created_file:
            _append_message(job, f"GSTR1 validation conso complete: {created_file.name} | Source: {source_desc}")
        missing_by_source = {
            "GSTR1 PDF": list(getattr(validation_summary, "periods_missing_pdf", []) or []),
            "GSTR1 ZIP": list(getattr(validation_summary, "periods_missing_zip", []) or []),
            "Table 10 — Review needed": review_periods,
        }
        period_summary = _build_validation_period_summary(
            periods,
            mismatch_periods=list(getattr(validation_summary, "periods_with_mismatches", []) or []),
            missing_by_source=missing_by_source,
        )
        return {
            "return_type": return_type,
            "validate": True,
            "output_path": str(created_file) if created_file else "",
            "source_desc": source_desc,
            "validation_status": validation_status,
            "validation_message": validation_message,
            "periods_with_errors": list(getattr(validation_summary, "periods_with_errors", []) or []),
            "periods_with_mismatches": list(getattr(validation_summary, "periods_with_mismatches", []) or []),
            "period_summary": period_summary,
            "folder_open_error": folder_error,
            "message": "GSTR1 validation conso complete" if created_file else "GSTR1 validation conso: no data found",
        }

    job["finishing_workbook"] = True
    created_files, sources = await await_thread(
        export_returns,
        base_dir=source_dir,
        gstin_folder=req.gstin_folder,
        periods=periods,
        return_types=[return_type],
        progress_callback=lambda message: _append_message(job, message),
        return_sources=True,
        include_gstr3b_sysgen_validation=req.validate_flag,
        **job.get("settings_snapshot", {}).get("export", _get_conso_export_settings()),
    )
    created_file = created_files[0] if created_files else None
    folder_error = _open_output_folder(created_file.parent) if open_outputs and created_file and source_dir == download_dir else ""
    if created_file:
        _append_message(job, f"Conso export complete: {created_file.name}")
    return {
        "return_type": return_type,
        "validate": bool(req.validate_flag),
        "output_path": str(created_file) if created_file else "",
        "source_desc": sources.get(return_type, "-"),
        "warnings": await await_thread(_read_2b_conso_warnings, created_file) if created_file and return_type == "GSTR2B" else [],
        "folder_open_error": folder_error,
        "message": "Conso export complete" if created_file else "Conso export: no data found",
    }


async def _stage_gstr2b_amendments(
    *, req: ConsoJobStartRequest, download_dir: Path, source_dir: Path,
    extend_source_periods: Callable[[List[str]], None], periods: List[str],
    source_mode: str, job: Dict[str, Any], collect_rows: Callable[..., Any],
) -> tuple[List[str], List[dict], List[str], bool]:
    from Application.processing.conso.gstr2b_amendment_trace import build_amendment_trace_items

    selected = list(periods)
    while True:
        rows = await await_thread(
            collect_rows, base_dir=source_dir, gstin_folder=req.gstin_folder, progress_callback=lambda message: _append_message(job, message),
            periods=selected, source_mode=source_mode, allow_missing_periods=True,
        )
        items = build_amendment_trace_items(rows, selected)
        if not items:
            return selected, [], list(selected), False
        payload_items = [item.to_payload() for item in items]
        action = await _wait_for_job_action(
            job, prompt={"kind": "amendment_trace", "items": payload_items},
            actions=["trace_amendments", "continue_untraced", "cancel"],
            message="Amendments found which need original-period tracing.",
        )
        if action == "cancel":
            return selected, [], list(selected), True
        if action == "continue_untraced":
            return selected, [], list(selected), False

        target_periods = _normalize_periods([item.original_period for item in items])
        await await_thread(extend_source_periods, target_periods)
        missing = await _run_conso_stage(job, "Checking files for the original amendment periods...", _find_missing_export_periods,
            download_dir=source_dir, gstin_folder=req.gstin_folder,
            periods=target_periods, return_types=["GSTR2B"],
        )
        if missing:
            missing_action = await _wait_for_missing_action(job, missing)
            if missing_action == "cancel":
                return selected, [], list(selected), True
            if missing_action != "proceed":
                await _download_missing_returns(
                    session_id=str(job.get("session_id") or req.session_id or ""),
                    download_dir=download_dir, gstin_folder=req.gstin_folder,
                    missing=missing, action=missing_action,
                    report_cb=lambda message: _append_message(job, message),
                )
                await await_thread(extend_source_periods, target_periods)
        trace_rows = await await_thread(
            collect_rows, base_dir=source_dir, gstin_folder=req.gstin_folder, progress_callback=lambda message: _append_message(job, message),
            periods=target_periods, source_mode=source_mode, allow_missing_periods=True,
        )
        scope_action = await _wait_for_job_action(
            job, prompt={"kind": "amendment_scope", "items": payload_items, "periods": target_periods},
            actions=["trace_only", "include_trace_periods", "cancel"],
            message="Choose whether traced original periods should be included in this Conso.",
        )
        if scope_action == "cancel":
            return selected, [], list(selected), True
        if scope_action == "trace_only":
            return selected, list(trace_rows), _normalize_periods(selected + target_periods), False
        expanded = _normalize_periods(selected + target_periods)
        if expanded == selected:
            return selected, list(trace_rows), expanded, False
        selected = expanded
        await await_thread(extend_source_periods, selected)
        _append_message(job, "Included traced periods; restarting GSTR2B amendment staging.")


def _append_message(job: Dict[str, Any], message: str) -> None:
    text = str(message or "").strip()
    if text:
        job.setdefault("messages", []).append(text)
