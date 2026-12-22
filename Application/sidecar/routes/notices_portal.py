from __future__ import annotations

import asyncio
import os
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, ConfigDict, Field

from Application.sidecar.notice_sync_jobs import _prune_jobs, request_notice_pause, resume_notice_sync, start_notice_sync
from Application.modules.registry import get_module_registry
from Application.sidecar.notice_paths import reject_request_controlled_notice_root
from Application.sidecar.security import require_scope
from Application.sidecar.session_store import get_active_session
from Application.security.authentication.routes import current_user
from Application.sidecar.client_access import authorize_client, authorize_session, require_owned
from Application.sidecar.routes.notices import _require_client

router = APIRouter(
    prefix="/api/notices", tags=["notices-portal"],
    dependencies=[Depends(require_scope("ui:ordinary")), Depends(reject_request_controlled_notice_root)],
)
_SYNC_JOBS: dict[str, dict[str, Any]] = {}


def _authorize_job(job_id: str, user) -> dict[str, Any]:
    job = _SYNC_JOBS.get(job_id)
    require_owned(user, job, not_found="Sync job not found")
    return job


class SyncRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    client_id: str = Field(pattern=r"^cl_[0-9a-f]{32}$")
    session_id: str = ""
    mode: str = Field(default="detailed", pattern=r"^(basic|detailed)$")


def _is_pid_running(pid: int) -> bool:
    if pid <= 0:
        return False
    if os.name == "nt":
        import ctypes
        handle = ctypes.windll.kernel32.OpenProcess(0x1000, False, pid)
        if not handle:
            return False
        ctypes.windll.kernel32.CloseHandle(handle)
        return True
    try:
        os.kill(pid, 0)
        return True
    except Exception:
        return False


def _host_app_status() -> tuple[bool, bool]:
    raw_pid = str(os.environ.get("SIDECAR_PARENT_PID", "") or "").strip()
    if not raw_pid.isdigit():
        return False, True
    return True, _is_pid_running(int(raw_pid))


@router.get("/session-info")
async def session_info(user=Depends(current_user)) -> dict[str, Any]:
    host_linked, host_running = _host_app_status()
    active = get_active_session()
    no_session = {
        "has_session": False, "session_id": None, "gstin": "", "gstin_folder": "",
        "logged_in": False, "host_app_linked": host_linked, "host_app_running": host_running,
    }
    if active is None:
        return no_session
    session_id, downloader = active
    try:
        await authorize_session(user, session_id)
    except HTTPException:
        # Do not reveal that a portal is open for a client this user cannot access.
        return no_session
    try:
        logged_in = not await asyncio.wait_for(downloader.check_login_status(), timeout=4.0)
    except Exception:
        logged_in = False
    return {
        "has_session": True, "session_id": session_id,
        "gstin": getattr(downloader, "gstin", "") or "",
        "gstin_folder": getattr(downloader, "gstin_folder", "") or "",
        "logged_in": logged_in, "host_app_linked": host_linked, "host_app_running": host_running,
    }


def _require_detailed_module(registry: Any | None = None) -> None:
    registry = registry or get_module_registry()
    record = registry.get_record("notices-detailed")
    if record is None or not record.available:
        raise HTTPException(status_code=409, detail=(record.message if record and record.message else "Notices Detailed module is unavailable."))


async def start_sync(req: SyncRequest, *, registry: Any | None = None) -> dict[str, Any]:
    if req.mode == "detailed":
        _require_detailed_module(registry)
    return await start_notice_sync(req, jobs=_SYNC_JOBS)


@router.post("/sync")
async def start_sync_endpoint(req: SyncRequest, request: Request, user=Depends(current_user)) -> dict[str, Any]:
    await _require_client(req.client_id)
    await authorize_client(user, req.client_id)
    result = await start_sync(req, registry=getattr(request.app.state, "module_registry", None))
    job = _SYNC_JOBS.get(str(result.get("job_id") or ""))
    if job is not None:
        job.setdefault("owner", user.user_id)
    return result


@router.post("/sync/{job_id}/pause")
async def pause_sync(job_id: str, user=Depends(current_user)) -> dict[str, Any]:
    _authorize_job(job_id, user)
    return _public_job(await request_notice_pause(job_id, jobs=_SYNC_JOBS))


async def resume_sync(job_id: str, req: SyncRequest, *, registry: Any | None = None) -> dict[str, Any]:
    if _SYNC_JOBS.get(job_id, {}).get("mode") == "detailed":
        _require_detailed_module(registry)
    return _public_job(await resume_notice_sync(job_id, req, jobs=_SYNC_JOBS))


@router.post("/sync/{job_id}/resume")
async def resume_sync_endpoint(job_id: str, req: SyncRequest, request: Request, user=Depends(current_user)) -> dict[str, Any]:
    job = _authorize_job(job_id, user)
    if req.client_id != job.get("client_id"):
        raise HTTPException(status_code=409, detail="The client does not match the sync job.")
    return await resume_sync(job_id, req, registry=getattr(request.app.state, "module_registry", None))


@router.post("/sync/{job_id}/end")
async def end_sync(job_id: str, user=Depends(current_user)) -> dict[str, Any]:
    _authorize_job(job_id, user)
    return _public_job(await request_notice_pause(job_id, jobs=_SYNC_JOBS, end=True))


def _public_job(job: dict[str, Any]) -> dict[str, Any]:
    return {
        "job_id": job["job_id"], "status": job["status"], "mode": job.get("mode", "detailed"),
        "pause_reason": job.get("pause_reason", ""), "last_message": (job.get("messages") or [""])[-1],
    }


@router.get("/sync/progress/{job_id}")
async def sync_progress(job_id: str, user=Depends(current_user)) -> dict[str, Any]:
    _prune_jobs(_SYNC_JOBS)
    job = _authorize_job(job_id, user)
    messages = list(job.get("messages", []))
    return {
        "job_id": job_id, "status": job.get("status", "running"), "messages": messages,
        "last_message": messages[-1] if messages else "", "pct": job.get("pct", 0),
        "summary": dict(job.get("summary") or {}), "mode": job.get("mode", "detailed"),
        "pause_reason": job.get("pause_reason", ""), "completed_case_ids": list(job.get("completed_case_ids") or ()),
        "resolved_notice_ids": list(job.get("resolved_notice_ids") or ()),
        "remaining_notice_ids": list(job.get("remaining_notice_ids") or ()),
    }
