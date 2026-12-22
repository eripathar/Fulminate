from __future__ import annotations

import asyncio
import shutil
from Application.storage_cleanup import remove_tree
import time
import uuid
from pathlib import Path
from typing import Any, Awaitable, Callable

from fastapi import HTTPException

from Application.business_rules.gstin_validation import normalize_gstin
from Application.processing.clients.identity import resolve_client_identity
from Application.resource_coordination import ResourceKey, local_resource_coordinator, resource_busy_detail
from Application.sidecar.activity_service import activity_service
from Application.sidecar.config import resolve_app_root, resolve_default_download_dir
from Application.sidecar.session_store import get_session
from Application.browser_core.auth_conditions import (
    PASSWORD_EXPIRED_USER_MESSAGE,
    PortalAuthCondition,
    PortalAuthRequiredError,
)
from Application.browser_core.login_common import WrongPasswordError

JOB_RETENTION_SECONDS = 2 * 60 * 60
MAX_TERMINAL_JOBS = 50
TERMINAL_STATUSES = {"done", "error", "ended", "stopped"}
WRONG_PASSWORD_USER_MESSAGE = (
    "GST password is incorrect. Find that article who didnt update it, Get the password, update it in the client record, then try again."
)
DetailedRunner = Callable[..., Awaitable[dict[str, Any]]]
_DETAILED_RUNNER: DetailedRunner | None = None


def register_detailed_runner(runner: DetailedRunner) -> None:
    """Register the Detailed module's capture implementation for this app run."""

    global _DETAILED_RUNNER
    _DETAILED_RUNNER = runner


def _prune_jobs(jobs: dict[str, dict[str, Any]]) -> None:
    now = time.monotonic()
    terminal = sorted(((key, item) for key, item in jobs.items() if item.get("status") in TERMINAL_STATUSES), key=lambda pair: float(pair[1].get("completed_monotonic", 0)), reverse=True)
    for key, item in terminal:
        if now - float(item.get("completed_monotonic", now)) > JOB_RETENTION_SECONDS:
            jobs.pop(key, None)
    for key, _item in terminal[MAX_TERMINAL_JOBS:]:
        jobs.pop(key, None)


def _message(job: dict[str, Any], message: str) -> None:
    job["messages"] = [*job.get("messages", []), message][-100:]
    status = {
        "done": "succeeded",
        "error": "failed",
        "ended": "cancelled",
        "stopped": "cancelled",
    }.get(str(job["status"]), str(job["status"]))
    activity_service.publish(source_type="notice_sync", source_job_id=job["job_id"], client_id=job["client_id"], portal_type="GST", safe_client_label=job["safe_client_label"], source_label=str(job.get("source_label") or ""), title="Notice portal sync", status=status, message=message)


def _cleanup_abandoned_staging(root: Path, folder: str, jobs: dict[str, dict[str, Any]]) -> None:
    staging = root / folder / "Notices" / ".staging"
    if not staging.is_dir():
        return
    live = {str(item.get("staging_root", "")) for item in jobs.values() if item.get("status") not in TERMINAL_STATUSES}
    for child in staging.iterdir():
        if child.is_dir() and str(child) not in live:
            remove_tree(child, boundary=staging, ignore_errors=True)


async def _connect(req: Any, job: dict[str, Any] | None = None) -> tuple[Any, str, Any, str, Path, str]:
    from Application.browser_core.gst_session_identity import GstSessionIdentityError, verify_active_gst_identity
    from Application.business_workflows.gst_portal_session_workflow import connect_saved_gst_client
    from Application.tool_runtime.client_directory import ClientDirectory, ClientResolutionError

    client_id = job["client_id"] if job else req.client_id
    try:
        client = await ClientDirectory().by_id(client_id)
    except ClientResolutionError as exc:
        raise HTTPException(status_code=404, detail="Saved client was not found.") from exc
    if not client.gst_login_id:
        raise HTTPException(status_code=409, detail="The saved client has no active GST login.")
    gstin = normalize_gstin(client.gstin)
    root = resolve_default_download_dir(resolve_app_root())
    folder = resolve_client_identity(root, gstin=gstin).gstin_folder or gstin
    session_id = str(getattr(req, "session_id", "") or "")
    downloader = get_session(session_id) if session_id else None
    if downloader is None:
        try:
            connected = await connect_saved_gst_client(login_id=client.gst_login_id, expected_client_id=client.client_id, expected_gstin=gstin, gstin_folder=folder)
        except WrongPasswordError as exc:
            raise HTTPException(status_code=409, detail=WRONG_PASSWORD_USER_MESSAGE) from exc
        except GstSessionIdentityError as exc:
            raise HTTPException(status_code=409, detail="The active GST registration does not match the selected client.") from exc
        except RuntimeError as exc:
            raise HTTPException(status_code=409, detail="Open the GST portal browser and complete login first.") from exc
        downloader, session_id = connected.downloader, connected.session_id
        if str(getattr(connected, "auth_condition", "authenticated")) == "password_expired":
            raise HTTPException(status_code=409, detail={
                "code": "password_expired",
                "message": "GST password expired. Change it in GST, save it in the client record, then start login again.",
            })
    if not downloader.is_browser_running() or await downloader.check_login_status():
        raise HTTPException(status_code=401, detail="GST portal session is logged out.")
    try:
        await verify_active_gst_identity(downloader, gstin)
    except GstSessionIdentityError as exc:
        raise HTTPException(status_code=409, detail="The active GST registration does not match the selected client.") from exc
    downloader.download_dir, downloader.gstin_folder = root, folder
    return downloader, session_id, client, gstin, root, folder


async def start_notice_sync(req: Any, *, jobs: dict[str, dict[str, Any]], source_label: str = "") -> dict[str, Any]:
    _prune_jobs(jobs)
    mode = str(getattr(req, "mode", "detailed") or "detailed")
    if mode not in {"basic", "detailed"}:
        raise HTTPException(status_code=422, detail="Notice sync mode must be basic or detailed.")
    downloader, session_id, client, gstin, root, folder = await _connect(req)
    if any(item.get("client_id") == client.client_id and item.get("status") not in TERMINAL_STATUSES for item in jobs.values()):
        raise HTTPException(status_code=409, detail="Resume or end the existing notice sync for this client first.")
    resource_key = ResourceKey.portal(client.gst_login_id, "GST")
    resource = await local_resource_coordinator.try_acquire(resource_key)
    if resource is None:
        raise HTTPException(status_code=409, detail=resource_busy_detail(resource_key))
    _cleanup_abandoned_staging(root, folder, jobs)
    job_id = str(uuid.uuid4())
    job = {"job_id": job_id, "status": "running", "mode": mode, "messages": [], "pct": 0, "client_id": client.client_id, "login_id": client.gst_login_id, "portal_type": "GST", "safe_client_label": client.name or "Saved client", "source_label": str(source_label or ""), "expected_gstin": gstin, "session_id": session_id, "completed_case_ids": [], "resolved_notice_ids": [], "remaining_notice_ids": [], "pause_reason": "", "request": ""}
    jobs[job_id] = job
    _message(job, f"{mode.title()} notice synchronization started.")
    job["task"] = asyncio.create_task(run_notice_sync(job_id, downloader, jobs=jobs, resource=resource))
    return {"job_id": job_id, "status": "started", "session_id": session_id}


async def _pause_or_end(job: dict[str, Any]) -> None:
    requested = job.get("request")
    job["request"] = ""
    job["status"] = "paused" if requested == "pause" else ("stopped" if job["mode"] == "basic" else "ended")
    if job["status"] == "paused":
        job["pause_reason"] = "Paused at a safe boundary."
        _message(job, job["pause_reason"])
    else:
        job["completed_monotonic"] = time.monotonic()
        _message(job, "Notice synchronization ended safely.")


async def run_notice_sync(job_id: str, downloader: Any, expected_gstin: str = "", *, jobs: dict[str, dict[str, Any]], resource) -> None:
    from Application.notices.notice_repository import NoticeQuery
    from Application.notices.notice_sync import NoticeSyncCancelled, sync_notices_basic
    from Application.sidecar.notice_paths import create_client_notice_repository

    job = jobs[job_id]
    job.setdefault("job_id", job_id)
    job.setdefault("mode", "detailed")
    job.setdefault("expected_gstin", expected_gstin)
    job.setdefault("completed_case_ids", [])
    job.setdefault("resolved_notice_ids", [])
    job.setdefault("remaining_notice_ids", [])
    job.setdefault("request", "")
    job.setdefault("pause_reason", "")
    store = create_client_notice_repository()
    browser_session = getattr(downloader, "_session", None)
    if browser_session is not None:
        browser_session._automation_active_count += 1

    async def checkpoint() -> None:
        if job.get("request") in {"pause", "end"}:
            raise NoticeSyncCancelled()

    try:
        basic = await sync_notices_basic(downloader=downloader, client_id=job["client_id"], expected_gstin=job["expected_gstin"], repository=store, progress_callback=lambda text: _message(job, text), cancelled=checkpoint)
        committed = await asyncio.to_thread(store.list_notices, job["client_id"], NoticeQuery())
        scan_state = dict(committed.get("scan_state") or {})
        job["summary"] = {
            "checked_at": scan_state.get("last_checked_at", basic.checked_at),
            "scan_status": scan_state.get("last_scan_status", basic.scan_status),
            "total": int(committed.get("total_count", 0)),
            "new_count": basic.new_count,
            "updated_count": basic.updated_count,
            "unchanged_count": basic.unchanged_count,
        }
        job["basic_revision"] = basic.state_revision
        job["remaining_notice_ids"] = [str(row.get("notice_id", "")) for row in getattr(basic.dashboard_scan, "rows", ()) if row.get("notice_id") and row.get("notice_id") not in job["resolved_notice_ids"]]
        if job["mode"] == "basic":
            job.update({"status": "done", "pct": 100, "completed_monotonic": time.monotonic()})
            _message(job, "Basic notice sync complete.")
            return
        runner = _DETAILED_RUNNER
        if runner is None:
            raise RuntimeError("Notices Detailed is unavailable for this app run.")
        captured = await runner(
            downloader=downloader,
            basic=basic,
            job=job,
            store=store,
            checkpoint=checkpoint,
            message=lambda text: _message(job, text),
        )
        failed = captured.get("_failed_notice_ids", [])
        # Retain compatibility with callers that return a completed batch instead of
        # invoking case_callback; normal jobs commit each case above.
        await asyncio.to_thread(store.apply_detailed_capture, job["client_id"], basic.state_revision, {
            "cases": captured.get("_captured_cases", []) if not job["completed_case_ids"] else [],
            "failed_notice_ids": failed,
        })
        job["summary"] = {"dashboard_rows": basic.scanned_count, "cases_checked": len(job["completed_case_ids"]), "new_count": basic.new_count, "updated_count": basic.updated_count, "unchanged_count": basic.unchanged_count, "failed_count": len(failed), "new_file_count": int(captured.get("new_file_count", 0)), "reused_file_count": int(captured.get("reused_file_count", 0)), "partial": bool(captured.get("partial")), "issue_codes": sorted(set(basic.issue_codes) | set(captured.get("issue_codes", [])))}
        job.update({"status": "done", "pct": 100, "completed_monotonic": time.monotonic()})
        _message(job, "Notice synchronization completed.")
    except PortalAuthRequiredError as exc:
        if exc.condition == PortalAuthCondition.PASSWORD_EXPIRED:
            job.update({
                "status": "ended",
                "failure_code": "PASSWORD_EXPIRED",
                "completed_monotonic": time.monotonic(),
            })
            downloader._portal_login_state = "password_expired"
            downloader._portal_login_message = PASSWORD_EXPIRED_USER_MESSAGE
            _message(job, "GST password expired. Notice sync stopped safely; completed cases were kept. Restart sync after GST login.")
        else:
            job.update({"status": "error", "failure_code": "NOTICE_SYNC_FAILED", "completed_monotonic": time.monotonic()})
            _message(job, "Notice synchronization failed; completed cases were kept.")
    except NoticeSyncCancelled:
        await _pause_or_end(job)
    except asyncio.CancelledError:
        job.update({"status": "ended", "completed_monotonic": time.monotonic()})
        _message(job, "Notice synchronization was cancelled; completed cases were kept.")
        raise
    except HTTPException as exc:
        job.update({"status": "paused", "pause_reason": str(exc.detail)})
        _message(job, "Reconnect the GST portal before resuming notice sync.")
    except Exception:
        job.update({"status": "error", "failure_code": "NOTICE_SYNC_FAILED", "completed_monotonic": time.monotonic()})
        _message(job, "Notice synchronization failed; completed cases were kept.")
    finally:
        staging_root = str(job.pop("staging_root", "") or "")
        try:
            if staging_root:
                staging_path = Path(staging_root)
                remove_tree(staging_path, boundary=staging_path.parent, ignore_errors=True)
        finally:
            if browser_session is not None:
                browser_session._automation_active_count = max(0, browser_session._automation_active_count - 1)
            await resource.release()


async def request_notice_pause(job_id: str, *, jobs: dict[str, dict[str, Any]], end: bool = False) -> dict[str, Any]:
    job = jobs.get(job_id)
    if not job or job.get("status") not in {"running", "paused"}:
        raise HTTPException(status_code=409, detail="Notice sync is not active.")
    if job["status"] == "paused" and end:
        job.update({"status": "ended", "completed_monotonic": time.monotonic()})
        _message(job, "Notice synchronization ended safely.")
    elif job["status"] == "running":
        job["request"] = "end" if end else "pause"
        _message(job, "Ending after the current safe boundary." if end else "Pausing after the current safe boundary.")
    return job


async def resume_notice_sync(job_id: str, req: Any, *, jobs: dict[str, dict[str, Any]]) -> dict[str, Any]:
    job = jobs.get(job_id)
    if not job or job.get("status") != "paused":
        raise HTTPException(status_code=409, detail="Notice sync is not paused.")
    downloader, session_id, client, gstin, _root, _folder = await _connect(req, job)
    if gstin != job["expected_gstin"] or client.gst_login_id != job["login_id"]:
        raise HTTPException(status_code=409, detail="The active GST registration does not match the paused notice sync.")
    resource = await local_resource_coordinator.try_acquire(ResourceKey.portal(client.gst_login_id, "GST"))
    if resource is None:
        raise HTTPException(status_code=409, detail=resource_busy_detail(ResourceKey.portal(client.gst_login_id, "GST")))
    job.update({"status": "running", "session_id": session_id, "pause_reason": "", "request": ""})
    job["task"] = asyncio.create_task(run_notice_sync(job_id, downloader, jobs=jobs, resource=resource))
    return job
