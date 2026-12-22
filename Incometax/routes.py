from __future__ import annotations

import asyncio

from fastapi import APIRouter, Depends, HTTPException
from loguru import logger

from Incometax.basic_data_jobs import basic_data_jobs
from Incometax.basic_data_plan import create_basic_data_plan
from Application.credentials.service import get_credential_service
from Application.security.authentication.routes import current_user
from Application.sidecar.client_access import authorize_client, require_owned
from Application.sidecar.security import require_scope
from Incometax.credentials import IncomeTaxCredentials
from Incometax.models import (
    IncomeTaxBasicDataJobResponse,
    IncomeTaxBasicDataRequest,
    IncomeTaxBasicDataResponse,
    IncomeTaxContinueRequest,
    IncomeTaxLoginRequest,
    IncomeTaxLoginResponse,
    IncomeTaxSessionStatusRequest,
    IncomeTaxSessionStatusResponse,
)
from Incometax.session import income_tax_login_manager
from Application.portal_session_targets import (
    bind_portal_session,
    get_portal_session_target,
    release_portal_session_target,
)
from Application.resource_coordination import ResourceKey, local_resource_coordinator, resource_busy_detail

router = APIRouter(prefix="/income-tax", tags=["income-tax"], dependencies=[Depends(require_scope("ui:ordinary"))])
_JOB_OWNERS: dict[str, dict[str, str]] = {}


def _client_of_login(credential_login_id: str) -> str:
    from Application.credentials.database import ClientLogin

    with get_credential_service().database.session_factory() as session:
        login = session.get(ClientLogin, str(credential_login_id or ""))
        return str(login.client_id) if login is not None else ""


async def _authorize_credential(user, credential_login_id: str) -> str:
    client_id = await asyncio.to_thread(_client_of_login, credential_login_id)
    if not client_id:
        raise HTTPException(status_code=403, detail="This portal login is not linked to a saved client.")
    return await authorize_client(user, client_id)


async def _authorize_portal_session(user, session_id: str):
    """Resolve an Income Tax browser session to its saved client before acting on it."""
    resource_key = get_portal_session_target(session_id)
    if resource_key is None:
        raise HTTPException(status_code=409, detail="The saved login binding for this portal session is unavailable.")
    await _authorize_credential(user, resource_key.owner_id)
    return resource_key


def _resolve_login(login_id: str, client_username: str, credential_kind: str):
    service = get_credential_service()
    resolved_id = str(login_id or "").strip()
    portal = "TDS" if credential_kind == "tds" else "IT"
    if not resolved_id:
        lookup = str(client_username or "").strip()
        for client in service.list_clients(portal_type=portal):
            login = next(
                (item for item in client["logins"] if item["portal_type"] == portal and item["username"] == lookup),
                None,
            )
            if login:
                resolved_id = login["login_id"]
                break
    if not resolved_id:
        return None, None
    try:
        metadata = service.get_login(resolved_id)
    except KeyError:
        return None, None
    if metadata["portal_type"] != portal:
        return None, None
    return metadata, resolved_id


@router.post("/login", response_model=IncomeTaxLoginResponse)
async def login(req: IncomeTaxLoginRequest, user=Depends(current_user)) -> IncomeTaxLoginResponse:
    try:
        _metadata, resolved_id = _resolve_login(req.login_id, req.client_username, req.credential_kind)
    except Exception:
        resolved_id = None
    if resolved_id:
        await _authorize_credential(user, resolved_id)
    try:
        lease = get_credential_service().acquire_lease(resolved_id) if resolved_id else None
    except Exception as exc:
        logger.exception("Income Tax credential lookup failed")
        return IncomeTaxLoginResponse(
            state="error",
            message="Could not load the saved portal credential. Check the client and retry.",
        )
    if lease is None:
        message = "The selected portal credential is not available."
        return IncomeTaxLoginResponse(
            state="missing_credentials",
            message=message,
        )

    resource_key = ResourceKey.portal(lease.login_id, lease.portal_type)
    resource = await local_resource_coordinator.try_acquire(resource_key)
    if resource is None:
        raise HTTPException(status_code=409, detail=resource_busy_detail(resource_key))
    try:
        async with resource:
            login_id, state, message = await income_tax_login_manager.start(
                IncomeTaxCredentials(login=lease.username, password=lease.password),
                req.browser_choice,
                req.use_system_edge,
            )
    except Exception as exc:
        logger.exception("Income Tax login route failed")
        return IncomeTaxLoginResponse(
            state="error",
            message="Income Tax login could not start. Please retry.",
        )
    if login_id:
        bind_portal_session(login_id, lease.login_id, lease.portal_type)
    return IncomeTaxLoginResponse(login_id=login_id, state=state, message=message)


@router.post("/login/continue", response_model=IncomeTaxLoginResponse)
async def continue_login(req: IncomeTaxContinueRequest, user=Depends(current_user)) -> IncomeTaxLoginResponse:
    resource_key = await _authorize_portal_session(user, req.login_id)
    resource = await local_resource_coordinator.try_acquire(resource_key)
    if resource is None:
        raise HTTPException(status_code=409, detail=resource_busy_detail(resource_key))
    async with resource:
        state, message = await income_tax_login_manager.continue_dual_login(req.login_id)
    keep_session = state in {"logged_in", "manual_action_required", "confirmation_required"}
    return IncomeTaxLoginResponse(login_id=req.login_id if keep_session else "", state=state, message=message)


@router.post("/login/cancel")
async def cancel_login(req: IncomeTaxContinueRequest, user=Depends(current_user)) -> dict[str, bool]:
    await _authorize_portal_session(user, req.login_id)
    await income_tax_login_manager.cancel(req.login_id)
    release_portal_session_target(req.login_id)
    return {"cancelled": True}


@router.post("/login/status", response_model=IncomeTaxSessionStatusResponse)
async def login_status(req: IncomeTaxSessionStatusRequest, user=Depends(current_user)) -> IncomeTaxSessionStatusResponse:
    try:
        metadata, _resolved_id = _resolve_login(req.credential_login_id, req.client_username, req.credential_kind)
        if metadata is not None:
            await _authorize_credential(user, _resolved_id)
    except HTTPException:
        metadata = None
    except Exception:
        return IncomeTaxSessionStatusResponse(
            state="error",
            browser_open=False,
            message="Could not load the saved portal credential.",
        )
    if metadata is None:
        return IncomeTaxSessionStatusResponse(
            state="client_changed",
            browser_open=False,
            message="Income Tax credentials are not available for the selected client.",
        )

    login_id, browser_open, state, message = await income_tax_login_manager.status(req.login_id, metadata["username"])
    return IncomeTaxSessionStatusResponse(
        login_id=login_id,
        state=state,
        browser_open=browser_open,
        message=message,
    )


@router.post("/basic-data/download", response_model=IncomeTaxBasicDataResponse)
async def download_basic_data(req: IncomeTaxBasicDataRequest, user=Depends(current_user)) -> IncomeTaxBasicDataResponse:
    resource_key = await _authorize_portal_session(user, req.login_id)
    resource = await local_resource_coordinator.try_acquire(resource_key)
    if resource is None:
        raise HTTPException(status_code=409, detail=resource_busy_detail(resource_key))
    try:
        async with resource:
            result = await income_tax_login_manager.download_basic_data(
                req.login_id,
                req.assessment_year,
                req.items,
            )
    except Exception as exc:
        logger.exception("Income Tax basic data route failed")
        return IncomeTaxBasicDataResponse(
            login_id=req.login_id,
            state="manual_action_required",
            message="Income Tax portal flow could not continue. Recover the browser session, then retry.",
            files=[],
        )
    return IncomeTaxBasicDataResponse(
        login_id=req.login_id,
        state=result.state,
        message=result.message,
        files=result.files,
    )


@router.post("/basic-data/start", response_model=IncomeTaxBasicDataJobResponse)
async def start_basic_data(req: IncomeTaxBasicDataRequest, user=Depends(current_user)) -> IncomeTaxBasicDataJobResponse:
    resource_key = get_portal_session_target(req.login_id)
    if resource_key is None or resource_key.portal_type != "IT":
        raise HTTPException(status_code=409, detail="The saved Income Tax login binding is unavailable.")
    await _authorize_credential(user, resource_key.owner_id)
    client = next(
        (
            client
            for client in get_credential_service().list_clients(portal_type="IT")
            if any(login["login_id"] == resource_key.owner_id and login["portal_type"] == "IT" for login in client["logins"])
        ),
        None,
    )
    if client is None:
        raise HTTPException(status_code=422, detail="The selected Income Tax login is not available for a saved client.")

    async def coordinated_download(*args, **kwargs):
        resource = await local_resource_coordinator.acquire(resource_key)
        async with resource:
            return await income_tax_login_manager.download_basic_data(*args, **kwargs)

    plan = create_basic_data_plan(
        login_id=req.login_id,
        assessment_year=req.assessment_year,
        items=req.items,
        client_id=client["client_id"],
        safe_client_label=client["name"],
        credential_login_id=resource_key.owner_id,
    )
    response = basic_data_jobs.start(
        plan,
        is_running=income_tax_login_manager.is_download_running,
        download=coordinated_download,
    )
    if response.job_id:
        _JOB_OWNERS[response.job_id] = {"owner": user.user_id, "client_id": client["client_id"]}
    return response


@router.get("/basic-data/job/{job_id}", response_model=IncomeTaxBasicDataJobResponse)
async def basic_data_status(job_id: str, user=Depends(current_user)) -> IncomeTaxBasicDataJobResponse:
    await asyncio.to_thread(require_owned, user, _JOB_OWNERS.get(job_id), not_found="Income Tax Basic Dump job was not found.")
    response = basic_data_jobs.response(job_id)
    if response is None:
        return IncomeTaxBasicDataJobResponse(
            login_id="",
            job_id=job_id,
            state="error",
            message="Income Tax Basic Dump job was not found.",
        )
    return response


@router.post("/basic-data/job/{job_id}/cancel")
async def cancel_basic_data(job_id: str, user=Depends(current_user)) -> dict[str, bool]:
    await asyncio.to_thread(require_owned, user, _JOB_OWNERS.get(job_id), not_found="Income Tax Basic Dump job was not found.")
    return basic_data_jobs.cancel(job_id)
