from __future__ import annotations

import re

from fastapi import APIRouter, Body, Depends, HTTPException, Request

from Application.credentials.login_jobs import LoginJobManager, login_job_manager
from Application.sidecar.security import CallerIdentity, require_scope

_MACHINE_CALLERS = frozenset({"powertoys", "mcp"})
# Human starter of each login job seen in this run. Jobs started by MCP/PowerToys, or before a
# restart, have no recorded starter and fall back to the client grant alone.
_JOB_OWNERS: dict[str, str] = {}


def _is_human(request: Request) -> bool:
    caller = getattr(request.state, "caller_identity", None)
    return getattr(caller, "caller_type", "") not in _MACHINE_CALLERS


def _is_admin(user) -> bool:
    return str(getattr(user, "role", "") or "").casefold() == "admin"


async def require_login_job_access(request: Request) -> None:
    # Only caller-token machine callers skip the human check (Development Remote included).
    if not _is_human(request):
        return
    from Application.security.authentication.routes import request_user
    from Application.security.authorization.service import require_client_access
    from Application.credentials.service import get_credential_service
    from Application.credentials.database import ClientLogin
    user = request_user(request)
    try:
        login_id = request.path_params.get("login_id")
        if login_id:
            with get_credential_service().database.session_factory() as session:
                login = session.get(ClientLogin, login_id)
                if login is None:
                    raise KeyError(login_id)
                client_id = login.client_id
        else:
            client_id = get_login_job_manager().get(request.path_params["job_id"])["client_id"]
    except KeyError:
        raise HTTPException(404, "Login job or credential was not found.") from None
    require_client_access(user, client_id)
    owner = _JOB_OWNERS.get(str(request.path_params.get("job_id") or ""))
    if owner and owner != user.user_id and not _is_admin(user):
        raise HTTPException(404, "Login job or credential was not found.")


router = APIRouter(tags=["login-jobs"], dependencies=[Depends(require_login_job_access)])
INITIATORS = {"react_ui", "chatbot", "powertoys", "mcp", "schedule", "workflow", "system"}


def get_login_job_manager() -> LoginJobManager:
    return login_job_manager


def _initiator(caller: CallerIdentity, requested: str) -> str:
    forced = {"powertoys": "powertoys", "mcp": "mcp"}.get(caller.caller_type)
    value = forced or str(requested or "react_ui")
    if value not in INITIATORS:
        raise HTTPException(status_code=400, detail="Unknown login initiator type.")
    return value


def _handle(exc: Exception) -> None:
    if isinstance(exc, KeyError):
        raise HTTPException(status_code=404, detail="Login job or credential was not found.") from exc
    if isinstance(exc, ValueError):
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    raise exc


def _mcp_actor_label(caller: CallerIdentity, payload: dict) -> str:
    if caller.caller_type != "mcp":
        return ""
    cleaned = re.sub(r"[^A-Za-z0-9._-]+", "", str(payload.get("actor_reference", "") or ""))
    return cleaned[:48]


@router.post("/client-logins/{login_id}/login-jobs", response_model=None)
async def start_login_job(
    login_id: str,
    request: Request,
    payload: dict = Body(default={}),
    caller: CallerIdentity = Depends(require_scope("login-jobs:start")),
    manager: LoginJobManager = Depends(get_login_job_manager),
) -> dict:
    try:
        job = manager.create(
            login_id,
            caller_type=caller.caller_type,
            initiator_type=_initiator(caller, str(payload.get("initiator_type", ""))),
            actor_reference=str(payload.get("actor_reference", "")),
            actor_label=_mcp_actor_label(caller, payload),
        )
    except Exception as exc:
        _handle(exc)
        raise
    if _is_human(request):
        from Application.security.authentication.routes import request_user
        user = request_user(request)
        owner = _JOB_OWNERS.setdefault(str(job.get("job_id") or ""), user.user_id)
        if owner != user.user_id and not _is_admin(user):
            raise HTTPException(409, "A login for this portal account is already running for someone else.")
    return job


@router.get("/login-jobs/{job_id}", response_model=None)
def get_login_job(
    job_id: str,
    _caller: CallerIdentity = Depends(require_scope("login-jobs:read")),
    manager: LoginJobManager = Depends(get_login_job_manager),
) -> dict:
    try:
        return manager.get(job_id)
    except Exception as exc:
        _handle(exc)
        raise


@router.post("/login-jobs/{job_id}/continue", response_model=None)
async def continue_login_job(job_id: str, payload: dict = Body(default={}), _caller=Depends(require_scope("login-jobs:manage")), manager=Depends(get_login_job_manager)) -> dict:
    try:
        return await manager.continue_job(job_id, actor_reference=str(payload.get("actor_reference", "")))
    except Exception as exc:
        _handle(exc)
        raise


@router.post("/login-jobs/{job_id}/retry", response_model=None)
async def retry_login_job(job_id: str, payload: dict = Body(default={}), _caller=Depends(require_scope("login-jobs:manage")), manager=Depends(get_login_job_manager)) -> dict:
    try:
        return await manager.retry(job_id, actor_reference=str(payload.get("actor_reference", "")))
    except Exception as exc:
        _handle(exc)
        raise


@router.post("/login-jobs/{job_id}/cancel", response_model=None)
async def cancel_login_job(job_id: str, payload: dict = Body(default={}), _caller=Depends(require_scope("login-jobs:manage")), manager=Depends(get_login_job_manager)) -> dict:
    try:
        return await manager.cancel(job_id, actor_reference=str(payload.get("actor_reference", "")))
    except Exception as exc:
        _handle(exc)
        raise
