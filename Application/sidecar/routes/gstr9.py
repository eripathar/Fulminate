"""Managed annual GSTR-9 browser-download job."""
from __future__ import annotations

import asyncio
import uuid
from typing import Any, Literal

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, field_validator

from Application.resource_coordination import ResourceKey, local_resource_coordinator, resource_busy_detail
from Application.sidecar.security import require_any_scope
from Application.sidecar.session_store import get_session, get_session_target
from Application.security.authentication.routes import UserIdentity, current_user
from Application.sidecar.client_access import require_owned
from Application.security.authorization.service import require_client_access

router = APIRouter(prefix="/gstr9", tags=["gstr9"], dependencies=[Depends(require_any_scope("ui:ordinary", "downloads:trigger"))])
_JOBS: dict[str, dict[str, Any]] = {}
_RUNNING_TASKS: set[asyncio.Task] = set()


class Gstr9StartRequest(BaseModel):
    session_id: str
    artifacts: list[str] | None = None
    client_id: str | None = None
    conflict_action: Literal["skip", "overwrite", "keep"] = "keep"

    @field_validator("artifacts")
    @classmethod
    def valid_artifacts(cls, value):
        from Application.returns.gstr9_browser import select_gstr9_downloads
        select_gstr9_downloads(value)
        return value


@router.post("/start")
async def start(request: Gstr9StartRequest, user: UserIdentity = Depends(current_user)) -> dict[str, str]:
    return await start_gstr9_job(request, user)


async def start_gstr9_job(request: Gstr9StartRequest, user: UserIdentity, *, on_started=None) -> dict[str, str]:
    target = get_session_target(request.session_id)
    if target is None:
        raise HTTPException(status_code=409, detail="Unable to bind GST session for this client.")
    client_id, login_id, portal_type = target
    require_client_access(user, client_id)
    if request.client_id is not None and request.client_id != client_id:
        raise HTTPException(status_code=409, detail="Select this client's GST session.")
    from Application.tool_runtime.client_directory import ClientDirectory
    client = await ClientDirectory().by_id(client_id)
    login = next((item for item in client.logins if item.login_id == login_id and item.portal_type == "GST"), None)
    if portal_type != "GST" or login is None or login.status != "active" or login_id != client.gst_login_id or login.identifier_value != client.gstin:
        raise HTTPException(status_code=409, detail="The saved GST login is unavailable.")
    downloader = get_session(request.session_id)
    if not downloader or not downloader.is_browser_running():
        raise HTTPException(status_code=409, detail="Portal browser is closed. Click GST Portal to reopen.")
    resource_key = ResourceKey.portal(login_id, portal_type)
    lease = await local_resource_coordinator.try_acquire(resource_key)
    if lease is None:
        raise HTTPException(status_code=409, detail=resource_busy_detail(resource_key))
    job_id = str(uuid.uuid4())
    _JOBS[job_id] = {"client_id": client_id, "owner": user.user_id, "status": "running", "message": "Opening GSTR-9 annual return for FY 2025-26.", "files": [], "errors": [], "outcomes": []}
    if on_started is not None:
        on_started(job_id)
    entered = False

    async def run() -> None:
        nonlocal entered
        entered = True
        session = downloader._session
        session._automation_active_count += 1
        try:
            from Application.returns.gstr9_browser import Gstr9DownloadIncomplete, Gstr9SessionUnavailable, select_gstr9_downloads
            try:
                files = await downloader.download_gstr9_files(
                    artifacts=request.artifacts,
                    expected_gstin=login.identifier_value, outcomes=_JOBS[job_id]["outcomes"],
                    conflict_action=request.conflict_action,
                )
                _JOBS[job_id].update({"status": "done", "message": "GSTR-9 downloads complete.", "files": files})
            except Gstr9DownloadIncomplete as exc:
                _JOBS[job_id].update(status="error", message="GSTR-9 downloads incomplete.", files=exc.files, errors=exc.errors, outcomes=exc.outcomes)
            except Gstr9SessionUnavailable as exc:
                message = str(exc)
                outcomes = [{"key": item.key, "status": "blocked", "message": message}
                            for item in select_gstr9_downloads(request.artifacts)]
                _JOBS[job_id].update(status="error", message="GSTR-9 navigation could not continue.", errors=[message], outcomes=outcomes)
        except asyncio.CancelledError:
            _JOBS[job_id].update(status="error", message="GSTR-9 download interrupted.", errors=["Reconnect to GST and retry the unfinished exports."])
            raise
        except Exception:
            _JOBS[job_id].update({"status": "error", "message": "GSTR-9 download failed.", "errors": ["The portal operation could not complete. Check GST login and retry."]})
        finally:
            session._automation_active_count = max(0, session._automation_active_count - 1)
            await lease.release()

    task = asyncio.create_task(run(), name=f"gstr9-download-{job_id}")
    _JOBS[job_id]["task"] = task
    _RUNNING_TASKS.add(task)

    def finished(completed: asyncio.Task) -> None:
        _RUNNING_TASKS.discard(completed)
        if not entered:
            _JOBS[job_id].update(status="error", message="GSTR-9 download interrupted.", errors=["Reconnect to GST and retry."])
            cleanup = asyncio.create_task(lease.release())
            _RUNNING_TASKS.add(cleanup)
            cleanup.add_done_callback(_RUNNING_TASKS.discard)

    task.add_done_callback(finished)
    return {"job_id": job_id, "status": "running"}


@router.get("/status/{job_id}")
async def status(job_id: str, user: UserIdentity = Depends(current_user)) -> dict[str, Any]:
    job = _JOBS.get(job_id)
    if job is None:
        raise HTTPException(status_code=404, detail="Job not found")
    require_owned(user, job, not_found="Job not found")
    return {key: job[key] for key in ("status", "message", "files", "errors", "outcomes")}
