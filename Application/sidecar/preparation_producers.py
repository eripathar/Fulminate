"""Adapters from package steps to established download/export jobs."""
import asyncio
from pathlib import Path
from typing import Literal

from Application.business_rules.period_rules import format_period_segments, get_fy_periods
from Application.downloads.availability_catalog import (
    DOWNLOAD_MATRIX_COLUMNS_BY_KEY, requires_direct_api, resolve_download_request_parts,
)
from Application.modules.registry import has_module
from Application.sidecar.preparation_files import collect, identity
from Application.sidecar.preparation_jobs import prompt, check_stop, StopRequested, verify_binding
from Application.sidecar.preparation_sources import source_snapshot, valid_paths

JOB_OBSERVATION_SECONDS = 0.9


async def stop_conso(job: dict, child: dict) -> None:
    from Application.sidecar.conso_jobs import stop_conso_job
    while True:
        try:
            await stop_conso_job(child["id"])
            return
        except Exception:
            job["message"] = "Stopping package. Waiting for consolidation cleanup; retrying."
            await asyncio.sleep(JOB_OBSERVATION_SECONDS)


async def settle_children(job: dict) -> None:
    """Do not publish a stopped package while any accepted child is active."""
    for key, child in list(job["children"].items()):
        while True:
            try:
                child_id = child.get("id")
                if not child_id:
                    if child.get("dispatching"):
                        raise RuntimeError("Child dispatch is unresolved")
                    break
                if key in {"raw", "raw_recheck"}:
                    from Application.sidecar.routes.download import stop_job, job_status
                    await stop_job(child_id)
                    state = await job_status(child_id)
                    if state.status in {"running", "background"} or not state.resource_released:
                        await asyncio.sleep(JOB_OBSERVATION_SECONDS)
                        continue
                    child["terminal"] = True
                elif key.startswith("conso:"):
                    await stop_conso(job, child)
                elif key in {"annual", "annual_8a_input"}:
                    from Application.sidecar.routes.gstr9 import status, _JOBS
                    state = await status(child_id, user=job["user"])
                    task = _JOBS[child_id].get("task")
                    if state["status"] == "running" or not task:
                        await asyncio.sleep(JOB_OBSERVATION_SECONDS)
                        continue
                    await asyncio.gather(task, return_exceptions=True)
                    for item in state["outcomes"]:
                        output_key = "portal:" + item["key"]
                        if item.get("status") == "ready" and output_key in job["rows"] and job["rows"][output_key]["status"] != "ready":
                            try:
                                await asyncio.to_thread(collect, job, output_key, [(Path(item["path"]), tuple(item["identity"]))], "Portal Generated")
                            except (OSError, ValueError, KeyError):
                                job["rows"][output_key]["message"] = "Annual export could not be collected; retry this output."
                break
            except Exception:
                job["message"] = "Stopping package. Waiting for the current operation; retrying."
                await asyncio.sleep(JOB_OBSERVATION_SECONDS)


PORTAL_SKIPPED = "Skipped because this run is continuing with available files."


async def session(job: dict, purpose: str) -> str | None:
    if job.get("available_files_only") or job.get("skip_portal_downloads"):
        return None
    from Application.sidecar.models import DownloadsConnectRequest
    from Application.sidecar.routes.downloads import connect_downloads
    client = job["client"]
    while True:
        try:
            connected = await connect_downloads(DownloadsConnectRequest(
                client_id=client.client_id, login_id=client.gst_login_id, gstin=client.gstin,
                gstin_folder=job["gstin_folder"],
            ))
            check_stop(job)
            if connected.gstin_folder != job["gstin_folder"] or connected.gstin != client.gstin:
                raise ValueError("The GST client binding changed.")
            job["session_id"] = connected.session_id
            return connected.session_id
        except StopRequested:
            raise
        except Exception:
            action = await prompt(job, {"kind": "login", "available_actions": ["retry_login", "skip_portal", "cancel"],
                                      "message": f"GST login is required for {purpose}. Retry or skip the remaining portal downloads."})
            if action == "skip_portal":
                job["skip_portal_downloads"] = True
                return None
            if action == "cancel":
                raise ValueError("GST login cancelled.")


def downloadable_raw_cells(cells: list[tuple[str, str]]) -> list[tuple[str, str]]:
    if not has_module("download-pw"):
        return []
    if has_module("download-api"):
        return cells
    return [cell for cell in cells if not requires_direct_api(DOWNLOAD_MATRIX_COLUMNS_BY_KEY[cell[1]].api_return_type)]


async def acquire_raw(job: dict, cells: list[tuple[str, str]]) -> list[tuple[str, str]]:
    direct_api = has_module("download-api")
    pending = await _acquire_raw_batch(job, "raw", cells, generation="wait" if direct_api else "defer")
    if pending:
        return await _acquire_raw_batch(job, "raw_recheck", pending, generation="recheck")
    return pending


async def _acquire_raw_batch(
    job: dict, slot: str, cells: list[tuple[str, str]], *, generation: Literal["wait", "defer", "recheck"], find_missing=None,
) -> list[tuple[str, str]]:
    from Application.sidecar.models import DownloadStartRequest, DownloadSelectionItemRequest
    from Application.sidecar.routes.download import start_prepared_download, job_status
    from Application.sidecar.preparation_sources import missing_cells
    # Recheck before dispatch, including when a prior request lost its response.
    available = set(downloadable_raw_cells(cells))
    cells = [cell for cell in await asyncio.to_thread(find_missing or missing_cells, job["selection"], job["root"], job["gstin_folder"]) if cell in available]
    check_stop(job)
    if not cells:
        return []
    child = job["children"].get(slot)
    if not child or child.get("terminal"):
        sid = await session(job, "missing returns")
        if sid is None:
            return []
        check_stop(job)
        if generation == "recheck":
            browser, api = [["GSTR1", "zip"]], []
        else:
            browser, api = resolve_download_request_parts(dict.fromkeys(key for _, key in cells))
        job["children"][slot] = child = {"dispatching": True}
        try:
            started = await start_prepared_download(DownloadStartRequest(
            session_id=sid, periods=list(dict.fromkeys(period for period, _ in cells)),
            browser_downloads=browser, api_return_types=api,
            selected_items=[DownloadSelectionItemRequest(period=period, column_key=key, state="missing") for period, key in cells],
            conflict_action="overwrite", background_mode="wait", gstr1_browser_generation=generation,
            ), on_started=lambda value: child.update(id=value, dispatching=False))
        except Exception:
            if not child.get("id"):
                child["dispatching"] = False
                raise
            started = None
        if started:
            child.update(id=started.job_id, dispatching=False)
    if not child.get("id"):
        raise ValueError("Download dispatch needs reconciliation before retrying.")
    while True:
        try:
            if job.get("stop_requested"):
                from Application.sidecar.routes.download import stop_job
                await stop_job(child["id"])
            status = await job_status(child["id"])
        except Exception:
            job["message"] = "Waiting for download status; retrying."
            await asyncio.sleep(JOB_OBSERVATION_SECONDS)
            continue
        if not job.get("stop_requested"):
            job["message"] = status.message or "Downloading missing returns…"
        if status.status not in {"running", "background"} and status.resource_released:
            child["terminal"] = True
            break
        await asyncio.sleep(JOB_OBSERVATION_SECONDS)
    check_stop(job)
    # Child errors do not discard available files. Conso retains its own recovery.
    return [(item.period, item.column_key) for item in status.item_results.values()
            if item.status == "pending" and item.column_key == "GSTR1_zip" and item.source == "browser_fallback"]


async def conso(job: dict, key: str) -> None:
    from Application.sidecar.conso_jobs import _CONSO_JOBS, start_conso_job, build_job_response, submit_missing_action
    from Application.sidecar.models import ConsoJobStartRequest, ConsoMissingActionRequest
    kind = key.split(":")[1]
    row = job["rows"][key]
    child = job["children"].get(key)
    if child is None:
        check_stop(job)
        job["children"][key] = child = {"dispatching": True}
        try:
            started = await start_conso_job(ConsoJobStartRequest(
            base_dir=str(job["root"]), gstin_folder=job["gstin_folder"], periods=get_fy_periods("2025-26"),
            return_type=kind, validate=job["selection"].conso_validation[kind], session_id=job["session_id"],
        ), installed_modules={name: has_module(name) for name in ("download-pw", "download-api")}, open_outputs=False,
               settings_snapshot=job["conso_settings"], package_child=True,
               on_started=lambda value: child.update(id=value, dispatching=False))
        except Exception:
            if not child.get("id"):
                child["dispatching"] = False
                raise
            started = None
        if started:
            child.update(id=started.job_id, dispatching=False)
    if not child.get("id"):
        raise ValueError("Conso dispatch needs reconciliation before retrying.")
    while True:
        try:
            state = _CONSO_JOBS[child["id"]]
        except Exception:
            job["message"] = "Waiting for consolidation status; retrying."
            await asyncio.sleep(JOB_OBSERVATION_SECONDS)
            continue
        if job.get("stop_requested"):
            await stop_conso(job, child)
            check_stop(job)
        status = build_job_response(child["id"], state)
        job["message"] = status.last_message or status.message
        if status.status == "awaiting_input":
            original_prompt = status.input_prompt
            original_event = state["awaiting_event"]
            try:
                if (job.get("available_files_only") or job.get("skip_portal_downloads")) and not original_prompt:
                    action = "proceed"
                    if action not in status.available_actions:
                        await stop_conso(job, child)
                        row.update(status="blocked", message="Conso needs additional inputs to continue.")
                        job["children"].pop(key, None)
                        return
                else:
                    action = await prompt(job, {"kind": "conso", "input_prompt": original_prompt,
                                              "missing_payload": status.missing_payload,
                                              "available_actions": status.available_actions, "message": status.message})
            except StopRequested:
                await stop_conso(job, child)
                raise
            if state["awaiting_event"] is not original_event or state["status"] != "awaiting_input":
                raise ValueError("The Conso question changed. Refresh this run.")
            if action.startswith("download_"):
                if await session(job, row["label"]) is None:
                    action = "proceed"
            if original_prompt:
                row["notes"].append("Amendment choice: " + action + "; original periods: " + ", ".join(original_prompt.get("periods", [])))
            await submit_missing_action(child["id"], ConsoMissingActionRequest(action=action, session_id=job["session_id"]),
                                        download_available=has_module("download-pw"))
        elif status.status in {"done", "error"}:
            task = state.get("task")
            if task:
                await asyncio.gather(task, return_exceptions=True)
            check_stop(job)
            result = status.result or {}
            if result.get("cancelled"):
                row.update(status="cancelled", message="Conso cancelled.")
                return
            if status.status == "error" or not result.get("output_path"):
                row.update(status="failed", message="Conso failed or produced no data. Retry to run it again.")
                job["children"].pop(key, None)
                return
            summary = result.get("period_summary") or {}
            mismatch_periods = summary.get("mismatch_periods") or []
            row["issues"] = bool(summary.get("missing_by_source") or mismatch_periods or result.get("periods_with_errors") or result.get("periods_with_mismatches"))
            if mismatch_periods:
                note = "Validation differences: " + format_period_segments(mismatch_periods)
                if note not in row["notes"]:
                    row["notes"].append(note)
            row["notes"].extend("Missing " + label + ": " + ", ".join(values) for label, values in summary.get("missing_by_source", {}).items())
            row["notes"].extend(str(value) for value in (result.get("validation_message"),) if value)
            if kind == "GSTR3B" and job["selection"].conso_validation[kind]:
                row["notes"].append("Sysgen validation is WIP; values may be partial or missing.")
            path = Path(result["output_path"])
            expected = state["completed_output_identity"][str(path)]
            await asyncio.to_thread(collect, job, key, [(path, expected)], "Conso")
            return
        await asyncio.sleep(JOB_OBSERVATION_SECONDS)


async def annual(job: dict, key: str) -> None:
    if not has_module("download-pw"):
        raise ValueError("Portal Downloads is unavailable.")
    from Application.sidecar.routes.gstr9 import start_gstr9_job, status, Gstr9StartRequest
    row = job["rows"][key]
    child = job["children"].get("annual")
    if child is None:
        if "workings:gstr9" in job["rows"] or job.get("available_files_only") or job.get("skip_portal_downloads"):
            from Application.sidecar.preparation_gstr9_workings import find_pdfs, PDF_KEYS
            found = await asyncio.to_thread(find_pdfs, job)
            for name in PDF_KEYS:
                output_key = "portal:" + name
                if output_key not in job["rows"] or job["rows"][output_key]["status"] == "ready":
                    continue
                if name in found:
                    await asyncio.to_thread(collect, job, output_key, [(found[name], identity(found[name]))], "Portal Generated")
                elif job.get("gstr9_skip_missing"):
                    job["rows"][output_key].update(status="blocked", message="Missing GSTR-9 PDF was skipped.")
            if row["status"] in {"ready", "blocked"}:
                return
        sid = await session(job, row["label"])
        if sid is None:
            row.update(status="blocked", message=PORTAL_SKIPPED)
            return
        check_stop(job)
        selected = [value.split(":")[1] for value, output in job["rows"].items() if value.startswith("portal:") and output["status"] not in {"ready", "blocked"}]
        job["children"]["annual"] = child = {"dispatching": True}
        try:
            started = await start_gstr9_job(Gstr9StartRequest(session_id=sid, artifacts=selected), user=job["user"],
                                            on_started=lambda value: child.update(id=value, dispatching=False))
        except Exception:
            if not child.get("id"):
                child["dispatching"] = False
                raise
            started = None
        if started:
            child.update(id=started["job_id"], dispatching=False)
    if not child.get("id"):
        raise ValueError("Annual dispatch needs reconciliation before retrying.")
    while True:
        try:
            result = await status(child["id"], user=job["user"])
        except Exception:
            job["message"] = "Waiting for annual export status; retrying."
            await asyncio.sleep(JOB_OBSERVATION_SECONDS)
            continue
        if result["status"] != "running":
            break
        await asyncio.sleep(JOB_OBSERVATION_SECONDS)
    from Application.sidecar.routes.gstr9 import _JOBS as annual_jobs
    task = annual_jobs[child["id"]].get("task")
    if task:
        await asyncio.gather(task, return_exceptions=True)
    if job.get("stop_requested"):
        for item in result["outcomes"]:
            output_key = "portal:" + item["key"]
            if item.get("status") == "ready" and output_key in job["rows"] and job["rows"][output_key]["status"] != "ready":
                try:
                    await asyncio.to_thread(collect, job, output_key, [(Path(item["path"]), tuple(item["identity"]))], "Portal Generated")
                except (OSError, ValueError, KeyError):
                    job["rows"][output_key]["message"] = "Annual export could not be collected; retry this output."
        check_stop(job)
    outcome = next((item for item in result["outcomes"] if item["key"] == key.split(":")[1]), {})
    if outcome.get("status") != "ready":
        row.update(status=outcome.get("status", "failed"), message=outcome.get("message", "Annual export did not complete."))
        return
    path = Path(outcome["path"])
    await asyncio.to_thread(collect, job, key, [(path, tuple(outcome["identity"]))], "Portal Generated")


async def comparison(job: dict, key: str) -> None:
    if not has_module("download-pw"):
        raise ValueError("Portal Downloads is unavailable.")
    from Application.actions.tax_liabilities_itc import run_tax_liab_itc_extraction
    from Application.browser_core.gst_session_identity import verify_active_gst_identity
    from Application.business_workflows.private_destinations import checked_destination
    from Application.resource_coordination import ResourceKey, local_resource_coordinator
    from Application.sidecar.preparation_catalog import PACKAGE_FY
    from Application.sidecar.session_store import get_session, get_session_target
    from Application.tool_runtime.client_directory import ClientDirectory

    sid = await session(job, job["rows"][key]["label"])
    if sid is None:
        job["rows"][key].update(status="blocked", message=PORTAL_SKIPPED)
        return
    check_stop(job); await verify_binding(job)
    client = await ClientDirectory().by_id(job["client"].client_id)
    if get_session_target(sid) != (client.client_id, client.gst_login_id, "GST"):
        raise ValueError("The GST session does not belong to this client.")
    login = next((item for item in client.logins if item.login_id == client.gst_login_id and item.portal_type == "GST"), None)
    if not login or login.status != "active" or login.identifier_value != client.gstin or (client.gstin, client.gst_login_id) != (job["client"].gstin, job["client"].gst_login_id):
        raise ValueError("The saved GST login is unavailable.")
    downloader = get_session(sid)
    if not downloader or not downloader.is_browser_running():
        raise ValueError("GST portal browser is unavailable. Reconnect and retry.")
    lease = await local_resource_coordinator.try_acquire(ResourceKey.portal(client.gst_login_id, "GST"))
    if lease is None:
        raise ValueError("The GST portal is busy. Retry when the current operation finishes.")
    browser_session = downloader._session
    browser_session._automation_active_count += 1
    try:
        await verify_active_gst_identity(downloader, client.gstin)
        check_stop(job)
        directory = checked_destination(job["client_root"], job["client_root"] / PACKAGE_FY / "Tax Liabilities and ITC Comparison")
        result = await downloader._run_with_manual_download_capture_disabled(
            lambda: run_tax_liab_itc_extraction(downloader.page, output_dir=directory, financial_year=PACKAGE_FY,
                                                verify_identity=lambda: verify_active_gst_identity(downloader, client.gstin)))
        if not result.success or not result.output_file:
            raise ValueError("Comparison report could not be downloaded. Check GST login and retry.")
        await verify_active_gst_identity(downloader, client.gstin)
        path = checked_destination(job["client_root"], Path(result.output_file))
        await asyncio.to_thread(collect, job, key, [(path, await asyncio.to_thread(identity, path))], "Portal Generated")
        check_stop(job)
    finally:
        browser_session._automation_active_count = max(0, browser_session._automation_active_count - 1)
        await lease.release()


async def produce(job: dict, key: str) -> None:
    if key == "workings:gstr9":
        from Application.sidecar.preparation_gstr9_workings import produce as produce_workings
        return await produce_workings(job, key)
    if key.startswith("conso:"):
        return await conso(job, key)
    if key == "comparison:tax_itc":
        return await comparison(job, key)
    if key.startswith("portal:"):
        return await annual(job, key)
    if key == "notices:status":
        if not has_module("notices-basic"):
            raise ValueError("Notices is unavailable.")
        from Application.sidecar.notice_paths import create_client_notice_repository
        from Application.notices.notice_repository import NoticeSelection
        from Application.sidecar.notice_export import build_notice_export
        from Application.business_workflows.private_destinations import checked_destination
        records = await asyncio.to_thread(create_client_notice_repository().build_export, job["client"].client_id, NoticeSelection((), "all"))
        content = await asyncio.to_thread(build_notice_export, records)
        target = checked_destination(job["folder"], job["folder"] / "Notices" / "Notices_Status_All_Years.xlsx")
        target.parent.mkdir(parents=True, exist_ok=True)
        temporary = target.with_suffix(".partial")
        temporary.write_bytes(content)
        temporary.replace(target)
        job["rows"][key].update(status="ready", files=[str(target.relative_to(job["folder"]))], message=f"{len(records)} notices; All Years.")
        job["rows"][key]["collected"] = {str(target.relative_to(job["folder"])): identity(target)}
        return
    raw_key = key.split(":")[1]
    snapshot = await asyncio.to_thread(source_snapshot, job["root"], job["gstin_folder"])
    paths, missing = set(), []
    for period in get_fy_periods("2025-26"):
        values = valid_paths(job["root"], job["gstin_folder"], period, raw_key, snapshot)
        if not values:
            missing.append(period)
        paths.update(values)
    row = job["rows"][key]
    if paths:
        await asyncio.to_thread(collect, job, key, [(path, identity(path)) for path in sorted(paths)], "Raw Returns")
    if missing:
        row.update(status="blocked", message="Missing/corrupt periods: " + ", ".join(missing))
        row.pop("sources", None)  # retry must recheck coverage, not only recopy partial sources
