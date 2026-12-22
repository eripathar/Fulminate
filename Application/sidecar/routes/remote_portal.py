"""Explicit private portal intents; no session IDs or credential payloads."""
from typing import Literal
from pathlib import Path

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, ConfigDict, Field

from Application.sidecar.remote_services import remote_services
from Application.sidecar.remote_portal import portal_operations, login_projection, require_module
from Application.sidecar.remote_download import start_download, download_status, answer_download_filing
from Application.sidecar.models import DownloadFilingReply
from Application.sidecar.remote_ledger import start_ledger, ledger_status

router = APIRouter(prefix="/portal")


class StrictRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")


class LoginRequest(StrictRequest):
    client_id: str
    login_id: str


class DownloadSelection(StrictRequest):
    period: str
    column_key: str
    state: str = "missing"


class DownloadRequest(StrictRequest):
    client_id: str
    portal_id: str
    periods: list[str]
    browser_downloads: list[list[str]]
    api_return_types: list[str]
    selected_items: list[DownloadSelection] = Field(default_factory=list)
    conflict_action: Literal["skip", "overwrite"] = "skip"
    background_mode: Literal["wait", "detach"] = "wait"
    gstr1_browser_generation: Literal["wait", "defer", "recheck"] = "wait"
    review_gstr3b_filing: bool = False


class LedgerRequest(StrictRequest):
    client_id: str
    ledger_kind: Literal["ECL", "ECRL", "ECRR"]
    periods: list[str]
    hide_full_zero_columns: bool = False
    hide_total_columns: bool = False
    colorful: bool = False


def context(request, client_id):
    services = remote_services(request)
    return services, services.context(request, client_id, operation_group="portal")


def unavailable() -> HTTPException:
    return HTTPException(409, "The portal operation is unavailable. Review login or files on the runtime machine.")


@router.post("/login")
async def login(payload: LoginRequest, request: Request) -> dict:
    from Application.credentials.login_jobs import login_job_manager
    from Application.credentials.service import get_credential_service
    services, ctx = context(request, payload.client_id)
    try:
        customer = get_credential_service().get_client(payload.client_id)
        saved = next(item for item in customer["logins"] if item["login_id"] == payload.login_id)
        if customer.get("status") != "active" or saved.get("portal_type") != "GST" or saved.get("status") != "active":
            raise ValueError()
        job = login_job_manager.create(payload.login_id, caller_type="remote_browser", initiator_type="react_ui")
        key = portal_operations(services).bind(ctx, "login", job["job_id"])
        return login_projection(ctx, services, key, login_job_manager)
    except (KeyError, ValueError, StopIteration, RuntimeError):
        raise unavailable() from None


@router.get("/login/{job_id}")
async def login_status(job_id: str, request: Request, client_id: str) -> dict:
    from Application.credentials.login_jobs import login_job_manager
    services, ctx = context(request, client_id)
    try:
        return login_projection(ctx, services, job_id, login_job_manager)
    except (KeyError, ValueError, RuntimeError):
        raise unavailable() from None


async def login_action(job_id, action, request, client_id):
    from Application.credentials.login_jobs import login_job_manager
    services, ctx = context(request, client_id)
    try:
        owned = portal_operations(services).resolve(ctx, job_id, "login")
        await getattr(login_job_manager, action)(owned)
        return login_projection(ctx, services, job_id, login_job_manager)
    except (KeyError, ValueError, RuntimeError):
        raise unavailable() from None


@router.post("/login/{job_id}/continue")
async def login_continue(job_id: str, request: Request, client_id: str):
    return await login_action(job_id, "continue_job", request, client_id)


@router.post("/login/{job_id}/retry")
async def login_retry(job_id: str, request: Request, client_id: str):
    return await login_action(job_id, "retry", request, client_id)


@router.post("/login/{job_id}/cancel")
async def login_cancel(job_id: str, request: Request, client_id: str):
    return await login_action(job_id, "cancel", request, client_id)


@router.post("/downloads")
async def download_start(payload: DownloadRequest, request: Request):
    services, ctx = context(request, payload.client_id)
    try:
        return await start_download(request, services, ctx, payload.model_dump())
    except HTTPException as exc:
        if exc.status_code in {401, 403}:
            raise
        raise unavailable() from None
    except (ValueError, KeyError, RuntimeError):
        raise unavailable() from None


@router.get("/downloads/{job_id}")
async def download_get(job_id: str, request: Request, client_id: str):
    services, ctx = context(request, client_id)
    try:
        require_module(request, "download-pw")
        return download_status(ctx, services, job_id)
    except (ValueError, KeyError, RuntimeError):
        raise unavailable() from None


@router.post("/downloads/{job_id}/stop")
async def download_stop(job_id: str, request: Request, client_id: str):
    services, ctx = context(request, client_id)
    try:
        require_module(request, "download-pw")
        return download_status(ctx, services, job_id, stop=True)
    except (ValueError, KeyError, RuntimeError):
        raise unavailable() from None


@router.post("/downloads/{job_id}/filing-decision")
async def download_filing_decision(job_id: str, reply: DownloadFilingReply, request: Request, client_id: str):
    services, ctx = context(request, client_id)
    try:
        require_module(request, "download-pw")
        require_module(request, "download-api")
        accepted = answer_download_filing(ctx, services, job_id, reply)
    except (ValueError, KeyError, RuntimeError):
        raise unavailable() from None
    if not accepted:
        raise HTTPException(status_code=409, detail="This filing decision is no longer pending.")
    return {"status": "accepted"}


@router.post("/ledgers/export")
async def ledger_start(payload: LedgerRequest, request: Request):
    services, ctx = context(request, payload.client_id)
    try:
        return await start_ledger(request, services, ctx, payload.model_dump())
    except HTTPException as exc:
        if exc.status_code in {401, 403}:
            raise
        raise unavailable() from None
    except (ValueError, KeyError, RuntimeError):
        raise unavailable() from None


@router.get("/ledgers/export/{job_id}")
async def ledger_get(job_id: str, request: Request, client_id: str):
    services, ctx = context(request, client_id)
    try:
        require_module(request, "ledgers")
        return ledger_status(ctx, services, job_id)
    except (ValueError, KeyError, RuntimeError):
        raise unavailable() from None


@router.get("/sessions/{portal_id}/status")
async def session_status(portal_id: str, request: Request, client_id: str):
    from Application.sidecar.remote_portal import resolve_portal
    from Application.sidecar.session_store import get_session
    from Application.sidecar.session_auth import is_portal_authenticated
    services, ctx = context(request, client_id)
    try:
        session_id = resolve_portal(ctx, services, portal_id)
        running, logged_in, _raw_message = await is_portal_authenticated(get_session(session_id))
        return {"portal_id": portal_id, "browser_running": running, "logged_in": logged_in,
                "runtime_attention": running and not logged_in,
                "message": "Portal is live." if logged_in else "Complete GST login on the runtime machine."
                if running else "Portal browser is closed on the runtime machine."}
    except (KeyError, ValueError, RuntimeError):
        raise unavailable() from None


@router.get("/sessions/{portal_id}/profile-requirement")
async def profile_requirement(portal_id: str, request: Request, client_id: str):
    from Application.sidecar.remote_portal import resolve_portal
    from Application.sidecar.session_store import get_session
    from Application.sidecar.profile_sync_service import get_profile_requirement
    services, ctx = context(request, client_id)
    try:
        downloader = get_session(resolve_portal(ctx, services, portal_id))
        if downloader is None:
            raise ValueError()
        requirement, _message = get_profile_requirement(
            download_dir=Path(downloader.download_dir), gstin_folder=str(downloader.gstin_folder or ""),
            gstin=str(downloader.gstin or ""))
        return {"portal_id": portal_id, "requirement": requirement,
                "message": "Review the GST profile on the runtime machine." if requirement != "ready" else "GST profile is ready."}
    except (KeyError, ValueError, RuntimeError, OSError):
        raise unavailable() from None


@router.post("/sessions/{portal_id}/profile-sync")
async def profile_sync_start(portal_id: str, request: Request, client_id: str):
    return await profile_sync_response(portal_id, request, client_id, start=True)


@router.get("/sessions/{portal_id}/profile-sync")
async def profile_sync_get(portal_id: str, request: Request, client_id: str):
    return await profile_sync_response(portal_id, request, client_id)


async def profile_sync_response(portal_id, request, client_id, *, start=False):
    from Application.sidecar.remote_portal import resolve_portal
    from Application.sidecar.session_store import get_session
    from Application.sidecar.routes.session_workflow_state import start_profile_sync_task
    services, ctx = context(request, client_id)
    try:
        downloader = get_session(resolve_portal(ctx, services, portal_id))
        if downloader is None:
            raise ValueError()
        if start:
            start_profile_sync_task(downloader)
            task = getattr(downloader, "_profile_sync_task", None)
            if task is not None:
                portal_operations(services).track(task)
        state = str(getattr(downloader, "_profile_sync_state", "idle") or "idle")
        return {"portal_id": portal_id, "state": state,
                "message": "GST profile sync " + state.replace("_", " ") + ".",
                "warning": "Profile sync finished with warnings. Review the runtime machine."
                if getattr(downloader, "_profile_sync_warning", "") else "",
                "error": "Profile sync failed. Review GST login on the runtime machine."
                if getattr(downloader, "_profile_sync_error", "") else ""}
    except (KeyError, ValueError, RuntimeError, OSError):
        raise unavailable() from None
