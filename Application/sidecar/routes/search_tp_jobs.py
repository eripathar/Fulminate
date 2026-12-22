from __future__ import annotations

import asyncio
import threading
import uuid
from datetime import datetime
from pathlib import Path
from typing import Any, Literal

from fastapi import APIRouter, Depends, HTTPException, Request

from Application.business_rules.gstin_rules import review_gstin_inputs
from Application.security.authentication.routes import current_user
from Application.sidecar import client_access
from Application.sidecar.config import resolve_default_download_dir
from Application.sidecar.folder_open import open_file_with_default, open_path_in_front
from Application.sidecar.search_tp_sidecar import SearchTpJobStatusResponse, SearchTpResultResponse, SearchTpStartRequest
from Application.sidecar.session_store import get_active_session, get_session
from Application.sidecar.session_store import get_session_target
from Application.resource_coordination import ResourceKey, local_resource_coordinator
from Application.sidecar.operation_tasks import await_thread
from Application.storage_paths import checked_path
from .search_tp_runtime import resolve_search_tp_browser_choice

router = APIRouter()
_JOBS: dict[str, dict[str, Any]] = {}


def _append_message(job_id: str, message: str) -> None:
    job = _JOBS[job_id]
    timestamped = f"[{datetime.now().strftime('%H:%M:%S')}] {message}"
    job["message"] = timestamped
    job["last_message"] = timestamped
    job["messages"].append(timestamped)


def _job_response(job_id: str) -> SearchTpJobStatusResponse:
    job = _JOBS[job_id]
    return SearchTpJobStatusResponse(
        job_id=job_id,
        status=str(job.get("status", "running")),
        message=str(job.get("message", "")),
        last_message=str(job.get("last_message", "")),
        messages=list(job.get("messages", [])),
        completed=int(job.get("completed") or 0),
        total=int(job.get("total") or 0),
        current_gstin=str(job.get("current_gstin") or ""),
        output_path=job.get("output_path"),
        output_name=job.get("output_name"),
        result=job.get("result"),
        errors=list(job.get("errors", [])),
    )


def _single_result(records: list[Any]) -> SearchTpResultResponse | None:
    if len(records) != 1:
        return None
    record = records[0]
    if not (record.legal_name or record.trade_name or record.status):
        return None
    return SearchTpResultResponse(
        gstin=record.gstin,
        legal_name=record.legal_name,
        trade_name=record.trade_name,
        registration_date=record.registration_date,
        constitution=record.constitution,
        status=record.status,
        taxpayer_type=record.taxpayer_type,
        centre_jurisdiction=record.centre_jurisdiction,
        state_jurisdiction=record.state_jurisdiction,
        principal_address=record.principal_address,
        core_business_activity=record.core_business_activity,
        business_activities=record.business_activities,
        filing_rows=record.filing_rows or [],
    )


@router.post("/start", response_model=SearchTpJobStatusResponse)
async def start_search_tp(req: SearchTpStartRequest, user=Depends(current_user)) -> SearchTpJobStatusResponse:
    return await start_search_operation(req, owner=user.user_id)


async def start_search_operation(req: SearchTpStartRequest, *, owner: str = "", on_output=None, track_task=None) -> SearchTpJobStatusResponse:
    mode = str(req.mode or "").strip()
    if mode not in {"without_login", "with_login"}:
        raise HTTPException(status_code=400, detail="Unknown Search TP mode.")
    review = review_gstin_inputs(req.gstins)
    if not review.valid:
        raise HTTPException(status_code=400, detail="No valid GSTINs to search.")

    job_id = str(uuid.uuid4())
    cancel_event = threading.Event()
    browser_choice = "pw"
    if mode == "without_login":
        try:
            browser_choice = resolve_search_tp_browser_choice()
        except RuntimeError as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc

    def progress_callback(progress: Any) -> None:
        job = _JOBS[job_id]
        job["completed"] = progress.completed
        job["total"] = progress.total
        job["current_gstin"] = progress.gstin
        _append_message(job_id, progress.message)

    loop = asyncio.get_running_loop()

    async def publish_output(output_path: Path, records: list[Any]) -> None:
        if on_output is not None:
            await await_thread(on_output, job_id, Path(output_path))
        _JOBS[job_id].update(
            status="done", completed=len(review.valid), total=len(review.valid),
            output_path=str(output_path), output_name=Path(output_path).name,
            result=_single_result(records),
        )
        _append_message(job_id, "Report workbook saved")

    def result_callback(output_path: Path, records: list[Any]) -> None:
        asyncio.run_coroutine_threadsafe(publish_output(output_path, records), loop).result()

    async def run_job() -> None:
        resource = None
        downloader = None
        try:
            from Application.utilities.search_tp import run_search_tp
            from Application.utilities.search_tp.logged_in_service import run_search_tp_with_login
            from Application.utilities.search_tp.recovery_models import RecoveryAudit

            if mode == "with_login":
                # TODO(Security #4): Authorize the selected GST session and job owner;
                # prevent unrelated users from controlling or closing borrowed sessions.
                session_id = str(req.session_id or "").strip()
                downloader = get_session(session_id) if session_id else None
                if downloader is None and not session_id:
                    active = get_active_session()
                    if active is not None:
                        session_id, downloader = active
                if downloader is None:
                    raise RuntimeError("GST login is required for with-login Search TP. Choose a client and complete portal login first.")
                target = get_session_target(session_id)
                if target is None:
                    raise RuntimeError("Unable to bind GST session for this client.")
                client_id, login_id, portal_type = target
                resource = await local_resource_coordinator.acquire(
                    ResourceKey.portal(login_id, portal_type)
                )
                _JOBS[job_id]["session_id"] = session_id
                _JOBS[job_id]["client_id"] = client_id
                await downloader.ensure_browser_started()
                if await downloader.check_login_status():
                    raise RuntimeError("GST portal session is not logged in. Complete login and try Search TP again.")
                page = getattr(downloader, "page", None)
                session = getattr(downloader, "_session", None)
                if page is None:
                    raise RuntimeError("GST portal browser page is not available.")
                kwargs = {
                    "page": page,
                    "gstins": review.valid,
                    "download_root": resolve_default_download_dir(),
                    "check_filing_status": bool(req.check_filing_status),
                    "filing_fy_limit": req.filing_fy_limit,
                    "save_screenshots": bool(req.save_screenshots),
                    "recovery_audits": [RecoveryAudit(**item.model_dump()) for item in req.recovery_audits],
                    "progress_callback": progress_callback,
                }
                if session is not None:
                    async with session.automation_scope():
                        output_path, _records = await run_search_tp_with_login(**kwargs)
                else:
                    output_path, _records = await run_search_tp_with_login(**kwargs)
            else:
                output_path, _records = await await_thread(
                    run_search_tp,
                    gstins=review.valid,
                    download_root=resolve_default_download_dir(),
                    headless=bool(req.headless),
                    keep_browser_open=bool(req.keep_browser_open),
                    result_callback=result_callback,
                    browser_choice=browser_choice,
                    check_filing_status=bool(req.check_filing_status),
                    filing_fy_limit=req.filing_fy_limit,
                    save_screenshots=bool(req.save_screenshots),
                    recovery_audits=[RecoveryAudit(**item.model_dump()) for item in req.recovery_audits],
                    cancel_event=cancel_event,
                    progress_callback=progress_callback,
                    on_cancel=cancel_event.set,
                )
            if cancel_event.is_set() and _JOBS[job_id]["status"] != "done":
                _JOBS[job_id]["status"] = "cancelled"
                _append_message(job_id, "Search TP cancelled.")
                return
            if mode == "with_login":
                await publish_output(output_path, _records)
        except asyncio.CancelledError:
            cancel_event.set()
            _JOBS[job_id]["status"] = "cancelled"
            raise
        except Exception as exc:
            if cancel_event.is_set() and _JOBS[job_id]["status"] != "done":
                _JOBS[job_id]["status"] = "cancelled"
                _append_message(job_id, "Search TP cancelled.")
                return
            _JOBS[job_id]["status"] = "error"
            _JOBS[job_id]["errors"].append(str(exc))
            _append_message(job_id, str(exc))
        finally:
            try:
                if downloader is not None and resource is not None and (
                    not req.keep_browser_open or _JOBS[job_id]["status"] != "done"
                ):
                    await downloader.stop()
            finally:
                if resource is not None:
                    await resource.release()

    started_at = f"[{datetime.now().strftime('%H:%M:%S')}] Process initiated"
    _JOBS[job_id] = {
        "status": "running",
        "owner": owner,
        "session_id": str(req.session_id or ""),
        "portal_type": "GST" if str(req.mode or "") == "with_login" else "",
        "message": started_at,
        "last_message": started_at,
        "messages": [started_at],
        "completed": 0,
        "total": len(review.valid),
        "current_gstin": "",
        "output_path": None,
        "output_name": None,
        "result": None,
        "errors": [],
        "cancel_event": cancel_event,
    }
    task = asyncio.create_task(run_job())
    if track_task is not None:
        track_task(task)
    return _job_response(job_id)


@router.get("/job/{job_id}", response_model=SearchTpJobStatusResponse)
async def get_search_tp_job(job_id: str) -> SearchTpJobStatusResponse:
    if job_id not in _JOBS:
        raise HTTPException(status_code=404, detail="Search TP job not found")
    return _job_response(job_id)


@router.post("/job/{job_id}/open/{target}")
async def open_search_tp_output(
    job_id: str, target: Literal["file", "folder"], request: Request, user=Depends(current_user),
) -> dict[str, bool]:
    client_access.require_native_path(request)
    job = _JOBS.get(job_id)
    if not job or not job.get("owner"):
        raise HTTPException(status_code=404, detail="Search TP job not found.")
    await client_access.authorize_owned(user, job)
    if job["status"] != "done" or not job.get("output_path"):
        raise HTTPException(status_code=404, detail="The Search TP workbook is unavailable.")

    saved_path = Path(job["output_path"])
    try:
        workbook = checked_path(resolve_default_download_dir(), "SearchTP", saved_path.name)
        if saved_path != workbook or workbook.suffix.lower() != ".xlsx":
            raise FileNotFoundError
        if target == "file":
            if not workbook.is_file():
                raise FileNotFoundError
            await asyncio.to_thread(open_file_with_default, workbook)
        else:
            await asyncio.to_thread(open_path_in_front, workbook, select_file=True)
    except (FileNotFoundError, ValueError) as exc:
        raise HTTPException(status_code=404, detail="The Search TP workbook is unavailable.") from exc
    except OSError as exc:
        raise HTTPException(status_code=500, detail=f"Could not open the Search TP {target}.") from exc
    return {"opened": True}


@router.post("/job/{job_id}/cancel", response_model=SearchTpJobStatusResponse)
async def cancel_search_tp_job(job_id: str) -> SearchTpJobStatusResponse:
    job = _JOBS.get(job_id)
    if job is None:
        raise HTTPException(status_code=404, detail="Search TP job not found")
    cancel_event = job.get("cancel_event")
    if isinstance(cancel_event, threading.Event):
        cancel_event.set()
    if str(job.get("status")) == "running":
        _append_message(job_id, "Stopping after the current portal step...")
    return _job_response(job_id)
