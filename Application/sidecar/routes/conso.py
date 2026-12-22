"""Desktop consolidation HTTP adapter."""
from fastapi import APIRouter, Depends, HTTPException, Request

from Application.modules.registry import has_module
from Application.sidecar.models import ConsoJobStartRequest, ConsoJobStatusResponse, ConsoMissingActionRequest
from Application.sidecar.conso_jobs import (
    _CONSO_JOBS, _has_active_job, build_job_response as _build_job_response,
    start_conso_job, stop_conso_job, submit_missing_action as apply_missing_action,
)
from Application.sidecar.conso_execution import _execute_conso_job, _stage_gstr2b_amendments
from Application.sidecar.conso_missing_downloads import download_missing_returns as _download_missing_returns
from Application.security.authentication.routes import current_user, request_user
from Application.security.authorization.service import require_client_access
from Application.sidecar.client_access import authorize_run_inputs, require_default_root, require_owned
from Application.sidecar.activity_identity import attach_safe_job_identity
from Application.sidecar.session_store import get_session_target
from Application.sidecar.remote_reco_operations import processing_binding, remote_job_identity

router = APIRouter(prefix="/api/conso", tags=["conso"])


@router.post("/run-job", response_model=ConsoJobStatusResponse)
async def run_job(req: ConsoJobStartRequest, request: Request) -> ConsoJobStatusResponse:
    registry = getattr(request.app.state, "module_registry", None)
    modules = {name: registry.has_module(name) if registry else has_module(name)
               for name in ("download-pw", "download-api")}
    user = request_user(request)
    identity = {"gstin_folder": req.gstin_folder.strip(), "portal_type": "GST"}
    attach_safe_job_identity(identity)
    client_id = identity.get("client_id")
    if not client_id:
        raise HTTPException(422, "Consolidation requires a saved GST client.")
    require_client_access(user, client_id)
    # L6/L9: a custom root or a source file outside Downloads is a typed server path.
    require_default_root(request, req.base_dir)
    from pathlib import Path
    from Application.sidecar.config import resolve_default_download_dir
    root = Path(str(req.base_dir or "").strip() or resolve_default_download_dir()).expanduser()
    await authorize_run_inputs(request, user, [*req.gstr1_paths, *req.gstr1_pdf_paths,
                                               *req.gstr2b_paths, *req.gstr3b_paths], root, client_id)
    existing = _active_workspace_job(client_id, user.user_id)
    if existing is not None:
        return existing
    target = get_session_target(req.session_id)
    if target and target[0] != client_id:
        raise HTTPException(409, "The GST session belongs to a different client.")
    return await start_conso_job(req, installed_modules=modules,
                                 on_started=lambda job_id: _CONSO_JOBS[job_id].update(identity, workspace_owner=user.user_id))


def require_workspace_conso(job: dict, user) -> None:
    require_owned(user, job, owner_key="workspace_owner", not_found="Consolidation not found.")


def _require_conso_owner(request: Request, job_id: str, job: dict) -> bool:
    if job.get("workspace_owner"):
        require_workspace_conso(job, request_user(request))
        return True
    services = getattr(request.app.state, "remote_services", None)
    identity = remote_job_identity(job, processing_binding(services, job_id))
    if identity is None:
        return False
    require_owned(request_user(request), identity, not_found="Consolidation not found.")
    return True


@router.get("/active/{client_id}", response_model=ConsoJobStatusResponse | None)
async def active_job(client_id: str, user=Depends(current_user)) -> ConsoJobStatusResponse | None:
    require_client_access(user, client_id)
    return _active_workspace_job(client_id, user.user_id)


def _active_workspace_job(client_id: str, owner: str) -> ConsoJobStatusResponse | None:
    for job_id, job in _CONSO_JOBS.items():
        if (job.get("workspace_owner") == owner and job.get("client_id") == client_id
                and job.get("status") in {"running", "awaiting_input", "stopping"}):
            return _build_job_response(job_id, job)
    return None


@router.get("/job/{job_id}", response_model=ConsoJobStatusResponse)
async def job_status(job_id: str, request: Request) -> ConsoJobStatusResponse:
    job = _CONSO_JOBS.get(job_id)
    if not job:
        raise HTTPException(status_code=404, detail="Conso job not found")
    _require_conso_owner(request, job_id, job)
    return _build_job_response(job_id, job)


@router.post("/job/{job_id}/missing-action", response_model=ConsoJobStatusResponse)
async def submit_missing_action(job_id: str, req: ConsoMissingActionRequest, request: Request) -> ConsoJobStatusResponse:
    job = _CONSO_JOBS.get(job_id, {})
    if _require_conso_owner(request, job_id, job):
        if req.action.strip().lower() == "cancel":
            return await stop_conso_job(job_id)
        target = get_session_target(req.session_id)
        if target and target[0] != job["client_id"]:
            raise HTTPException(409, "The GST session belongs to a different client.")
    registry = getattr(request.app.state, "module_registry", None)
    available = registry.has_module("download-pw") if registry else has_module("download-pw")
    return await apply_missing_action(job_id, req, download_available=available)
