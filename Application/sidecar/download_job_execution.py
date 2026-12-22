from __future__ import annotations

import asyncio
import shutil
import uuid
from dataclasses import replace
from pathlib import Path
from typing import Any, Callable

from fastapi import HTTPException

from Application.downloads.redownload import (
    delete_corrupt_existing_files,
    refresh_selected_files,
)
from Application.orchestrator import DownloadJob, DownloadResult, run_downloads
from Application.downloads.item_tracking import API_COLUMN_BY_RETURN_TYPE, DOWNLOAD_COLUMN_BY_BROWSER_TARGET, item_key
from Application.business_rules.period_rules import browser_period_to_mmyyyy
from Application.resource_coordination import (
    ResourceKey,
    local_resource_coordinator,
    resource_busy_detail,
)
from Application.downloads.request_execution import PendingDownload, UNRESOLVED_API_INTEGRATION
from Application.sidecar.download_job_files import index_download_result, promote_download_files
from Application.sidecar.download_progress import active_download_summary
from Application.sidecar.models import DownloadStartRequest, JobStatusResponse
from Application.sidecar.session_store import get_session, get_session_registration, get_session_target
from Application.browser_core.auth_conditions import (
    PASSWORD_EXPIRED_USER_MESSAGE,
    PortalAuthCondition,
    PortalAuthRequiredError,
)

MIN_REPLACEMENT_FREE_BYTES = 256 * 1024 * 1024


async def start_download_job(
    req: DownloadStartRequest,
    *,
    jobs: dict[str, dict[str, Any]],
    selected_cells_from_request: Callable[[DownloadStartRequest], list[Any]],
    item_specs_from_request: Callable[[DownloadStartRequest], list[Any]],
    build_stats: Callable[..., dict[str, int]],
    is_user_stopped_result: Callable[[Any], bool],
    is_user_stop_text: Callable[[str], bool],
    on_started: Callable[[str], None] | None = None,
    module_registry=None,
    api_integration=UNRESOLVED_API_INTEGRATION,
) -> JobStatusResponse:
    from Application.modules.registry import get_module_registry

    # A download can require an expired portal login. Begin loading the
    # optional solver as soon as its request arrives, before job setup runs.
    interaction = get_module_registry().load_interaction("captcha-interaction")
    if interaction is not None:
        asyncio.create_task(
            asyncio.to_thread(interaction.warm),
            name="captcha-worker-download-warmup",
        )
    downloader = get_session(req.session_id)
    if not downloader:
        raise HTTPException(status_code=404, detail="Session not found")
    if not downloader.is_browser_running():
        raise HTTPException(status_code=409, detail="Portal browser is closed. Click GST Portal to reopen.")
    session = getattr(downloader, "_session", None)
    live_mode = getattr(session, "browser_mode", None) or getattr(downloader, "browser_mode", "headed_automated")
    if live_mode == "headed_manual":
        raise HTTPException(status_code=409, detail="headed_manual_active")
    target = get_session_target(req.session_id)
    if target is None:
        raise HTTPException(status_code=409, detail="Unable to bind GST session for this client.")
    client_id, login_id, portal_type = target
    expected_registration = get_session_registration(req.session_id)
    verified_context = None
    if getattr(downloader, "_gst_identity_verified", False) and (
        not getattr(session, "_cdp_adopted", False) or getattr(downloader, "_cdp_identity_verified", False)
    ):
        verified_context = getattr(session, "context", None)
    if api_integration is UNRESOLVED_API_INTEGRATION:
        registry = get_module_registry() if module_registry is None else module_registry
        api_integration = registry.load_interaction("download-api") if req.api_return_types else None
    resource_key = ResourceKey.portal(login_id, portal_type)
    resource = await local_resource_coordinator.try_acquire(resource_key)
    if resource is None:
        detail = resource_busy_detail(resource_key)
        active_download = active_download_summary(
            jobs,
            client_id=client_id,
            login_id=login_id,
            portal_type=portal_type,
        )
        if active_download is not None:
            detail["active_download"] = active_download
        raise HTTPException(status_code=409, detail=detail)

    job_id = str(uuid.uuid4())
    stop_flag = {"stop": False}
    resource_released = False
    task_started = asyncio.Event()
    started = False

    async def release_resource() -> None:
        nonlocal resource_released
        if not resource_released:
            await resource.release()
            resource_released = True
            jobs[job_id]["resource_released"] = True

    async def run() -> None:
        nonlocal started
        started = True
        task_started.set()
        session._automation_active_count += 1
        browser_active = True
        continuation: PendingDownload | None = None
        continuation_started = False

        def release_browser() -> None:
            nonlocal browser_active
            if browser_active:
                session._automation_active_count = max(0, session._automation_active_count - 1)
                browser_active = False

        def begin_background(payload) -> None:
            nonlocal continuation
            continuation = payload["continuation"]
            jobs[job_id].update(status="background", background_message=str(payload.get("message") or "").strip())

        async def settle(awaitable):
            # Drain indexing threads and cooperative polling before releasing the portal on shutdown.
            task = asyncio.create_task(awaitable)
            while not task.done():
                try:
                    return await asyncio.shield(task)
                except asyncio.CancelledError:
                    stop_flag["stop"] = True
            return task.result()

        try:
            selected_items = selected_cells_from_request(req)
            item_specs = item_specs_from_request(req)
            conflict_action = str(req.conflict_action or "skip").strip().lower()
            if conflict_action not in {"skip", "overwrite"}:
                conflict_action = "skip"
            review_filing = req.review_gstr3b_filing and "GSTR3B" in req.api_return_types and api_integration is not None
            if review_filing:
                from Application.direct_api.download_filing_review import (
                    cleanup_replaced_gstr3b, confirm_unfiled_gstr3b, promote_filing_download,
                )
            defer_generation_polling = str(req.background_mode or "wait").strip().lower() == "detach"
            browser_downloads = [
                (str(item[0]), str(item[1]))
                for item in req.browser_downloads
                if isinstance(item, list) and len(item) >= 2
            ]
            gstin_folder = str(getattr(downloader, "gstin_folder", "") or "").strip()
            if gstin_folder:
                selected_items = refresh_selected_files(Path(downloader.download_dir), gstin_folder,
                    selected_items, conflict_action=conflict_action)

            skipped_keys = {item_key(item.period, item.column_key) for item in selected_items
                            if conflict_action == "skip" and item.state == "available"}

            download_root = Path(downloader.download_dir).expanduser().resolve()
            client_root = download_root / gstin_folder if gstin_folder else download_root
            from Application.processing.download_io import require_download_space

            if download_root.is_dir():
                require_download_space(download_root)
            deleted = delete_corrupt_existing_files(client_root, [
                item for item in selected_items if not review_filing or item.column_key != "GSTR3B_json"
            ])
            if deleted:
                jobs[job_id]["messages"].append(f"Deleted {deleted} corrupt file(s) before re-download.")

            session_download_dir = getattr(session, "download_dir", None)
            base_download_dir = Path(getattr(downloader, "_base_download_dir", download_root)).expanduser().resolve()
            staging_download_dir = download_root
            should_stage = conflict_action == "overwrite" and any(
                any(existing.health_state == "available" for existing in item.existing_files) for item in selected_items
            )
            if should_stage:
                defer_generation_polling = False
            if should_stage and gstin_folder:
                if shutil.disk_usage(client_root).free < MIN_REPLACEMENT_FREE_BYTES:
                    raise RuntimeError("Replacement requires at least 256 MB of free disk space for staging and backup.")
                staging_download_dir = (download_root / ".download_staging" / job_id).resolve()
                staging_download_dir.mkdir(parents=True, exist_ok=True)
                downloader.download_dir = staging_download_dir
                downloader._base_download_dir = staging_download_dir
                if getattr(downloader, "_session", None) is not None:
                    downloader._session.download_dir = staging_download_dir
                try:
                    await downloader._restore_default_download_dir()
                except Exception:
                    pass

            async def publish_and_index(result) -> None:
                items = result.item_results or jobs[job_id]["item_results"]
                result.item_results = items
                jobs[job_id].update(item_results=items, result=result, stats=None)
                stats = None
                try:
                    stats = build_stats(selected_items=selected_items, conflict_action=conflict_action, item_results=items)
                    jobs[job_id]["stats"] = stats
                finally:
                    await index_download_result(
                        result, job=jobs[job_id], stats=stats, download_root=download_root, client_root=client_root,
                        gstin_folder=gstin_folder, selected_items=selected_items,
                        filing_cleanup=cleanup_replaced_gstr3b if review_filing else None,
                    )

            job = DownloadJob(
                periods=req.periods,
                browser_downloads=browser_downloads,
                api_return_types=req.api_return_types,
                download_dir=Path(downloader.download_dir),
                gstin_folder=getattr(downloader, "gstin_folder", None),
                item_specs=item_specs,
                progress_callback=lambda message: jobs[job_id]["messages"].append(str(message)),
                item_status_callback=lambda results: jobs[job_id].update({"item_results": results}),
                stop_flag=lambda: bool(stop_flag["stop"]),
                defer_generation_polling=defer_generation_polling,
                gstr1_browser_generation=req.gstr1_browser_generation,
                on_background_wait_started=begin_background,
                expected_portal_registration=expected_registration,
                expected_portal_session=session,
                verified_portal_context=verified_context,
                confirm_unfiled_gstr3b=(lambda period, retry_save=False: confirm_unfiled_gstr3b(jobs[job_id], period, retry_save)) if review_filing else None,
            )
            try:
                if skipped_keys or (item_specs and len(item_specs) < len(req.periods) * (len(browser_downloads) + len(req.api_return_types))):
                    # The downloader executes a period/return cross product. Regroup the
                    # remaining cells so a skipped cell cannot be dispatched indirectly.
                    groups = {}
                    for period in req.periods:
                        normalized = browser_period_to_mmyyyy(period) or period
                        allowed = {spec.column_key for spec in item_specs
                                   if spec.period == normalized and spec.key not in skipped_keys}
                        browser = tuple(target for target in browser_downloads
                                        if DOWNLOAD_COLUMN_BY_BROWSER_TARGET.get(target) in allowed)
                        api = tuple(rt for rt in req.api_return_types
                                    if API_COLUMN_BY_RETURN_TYPE.get(str(rt).upper()) in allowed)
                        if browser or api:
                            groups.setdefault((browser, api), []).append(period)
                    skipped_results = {key: {**jobs[job_id]["item_results"].get(key, {}),
                                             "status": "skipped", "message": "Existing file skipped."}
                                       for key in skipped_keys}
                    combined = dict(skipped_results)
                    result = DownloadResult(success=True, files=[], skipped_periods=[], errors=[],
                                            message="Existing files skipped.", item_results=combined)
                    for (browser, api), periods in groups.items():
                        normalized_periods = {browser_period_to_mmyyyy(period) or period for period in periods}
                        specs = [spec for spec in item_specs if spec.period in normalized_periods and spec.key not in skipped_keys]
                        def update_items(items):
                            combined.update(items)
                            jobs[job_id]["item_results"] = dict(combined)
                        part = await run_downloads(downloader, replace(job, periods=periods,
                            browser_downloads=list(browser), api_return_types=list(api), item_specs=specs,
                            item_status_callback=update_items, defer_generation_polling=False),
                            api_integration=api_integration)
                        combined.update(part.item_results)
                        result.success = result.success and part.success
                        result.files.extend(part.files)
                        result.errors.extend(part.errors)
                        result.skipped_periods.extend(part.skipped_periods)
                        result.completed_labels.extend(part.completed_labels)
                        result.message = part.message or result.message
                        item_errors_only = getattr(part, "completed_with_item_errors", False)
                        if stop_flag["stop"] or not (part.success or item_errors_only):
                            result.completed_with_item_errors = False
                            break
                        result.completed_with_item_errors |= item_errors_only
                    jobs[job_id]["item_results"] = dict(combined)
                else:
                    result = await run_downloads(downloader, job, api_integration=api_integration)
            except asyncio.CancelledError:
                if continuation is None:
                    raise
                stop_flag["stop"] = True
                result = continuation.result
            finally:
                if should_stage:
                    downloader.download_dir = download_root
                    downloader._base_download_dir = base_download_dir
                    if getattr(downloader, "_session", None) is not None and session_download_dir is not None:
                        downloader._session.download_dir = session_download_dir
                    try:
                        await downloader._restore_default_download_dir()
                    except Exception:
                        pass

            if should_stage and gstin_folder:
                selected_items = await promote_download_files(
                    result, job=jobs[job_id], staging_download_dir=staging_download_dir,
                    download_root=download_root, client_root=client_root, gstin_folder=gstin_folder,
                    selected_items=selected_items, filing_promote=promote_filing_download if review_filing else None,
                )

            if continuation is not None:
                release_browser()
            await settle(publish_and_index(result))
            if continuation is not None:
                continuation_started = True
                result = await settle(continuation.finish(stop_flag["stop"]))
                await settle(publish_and_index(result))
                jobs[job_id]["status"] = (
                    "error" if jobs[job_id].get("index_error") else
                    "stopped" if is_user_stopped_result(result) else "done" if result.success else "error"
                )
                return
            unfinished = not result.item_results or any(
                item["status"] in {"queued", "pending", "running"} for item in result.item_results.values()
            )
            stopped = stop_flag["stop"] and (is_user_stopped_result(result) or (result.success and unfinished))
            jobs[job_id]["status"] = (
                "error" if jobs[job_id].get("index_error") else "stopped" if stopped else "done" if result.success else "error"
            )
        except asyncio.CancelledError:
            jobs[job_id]["status"] = "stopped"
            raise
        except PortalAuthRequiredError as exc:
            if exc.condition == PortalAuthCondition.PASSWORD_EXPIRED:
                downloader._portal_login_state = "password_expired"
                downloader._portal_login_message = PASSWORD_EXPIRED_USER_MESSAGE
                jobs[job_id]["status"] = "stopped"
                jobs[job_id]["errors"].append("GST password expired. Download stopped safely; restart after GST login.")
            else:
                jobs[job_id]["status"] = "error"
                jobs[job_id]["errors"].append(str(exc))
        except Exception as exc:
            if stop_flag["stop"] and is_user_stop_text(str(exc)):
                jobs[job_id]["status"] = "stopped"
            else:
                jobs[job_id]["status"] = "error"
                jobs[job_id]["errors"].append(str(exc))
        finally:
            release_browser()
            try:
                if continuation is not None and not continuation_started:
                    final = await settle(continuation.finish(True))
                    jobs[job_id]["result"] = final
                    if final.item_results:
                        jobs[job_id]["item_results"] = final.item_results
            finally:
                await release_resource()

    specs = item_specs_from_request(req)
    jobs[job_id] = {
        "status": "running",
        "session_id": req.session_id,
        "client_id": client_id,
        "login_id": login_id,
        "portal_type": portal_type,
        "messages": [],
        "result": None,
        "errors": [],
        "stop": stop_flag,
        "task": None,
        "stats": None,
        "background_message": "",
        "resource_released": False,
        "periods": [str(period) for period in req.periods if str(period).strip()],
        "return_keys": sorted({
            str(item.column_key).strip()
            for item in req.selected_items
            if str(item.column_key).strip()
        } or {
            spec.column_key for spec in specs if spec.column_key
        }),
        "item_results": {
            spec.key: {
                "item": spec.key, "period": spec.period, "column_key": spec.column_key,
                "status": "queued", "attempt": 0, "source": "", "message": "", "error": "",
            }
            for spec in specs
        },
    }
    response = JobStatusResponse(job_id=job_id, status="running", files_downloaded=0, message="",
                                 item_results=jobs[job_id]["item_results"])
    try:
        if on_started is not None:
            on_started(job_id)
        task = asyncio.create_task(run())
    except Exception:
        jobs[job_id]["status"] = "error"
        await release_resource()
        raise
    jobs[job_id]["task"] = task
    task.add_done_callback(lambda _: task_started.set())
    try:
        await task_started.wait()
    except asyncio.CancelledError:
        # A caller that disconnects after the job began leaves the download running.
        if not started:
            task.cancel()
            await asyncio.gather(task, return_exceptions=True)
        raise
    finally:
        if not started:
            jobs[job_id]["status"] = "stopped"
            await release_resource()
    if not started:
        return response.model_copy(update={"status": "stopped", "resource_released": True})
    return response
