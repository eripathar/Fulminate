"""Owned resource adapters over the single consolidation lifecycle."""
from fastapi import APIRouter, HTTPException, Request

from Application.sidecar.remote_conso_operations import (
    RemoteConsoAction, RemoteConsoRequest, owned_job, project_status, start, submit_action,
)
from Application.sidecar.remote_portal import resolve_portal
from Application.sidecar.routes.remote_reco import dependencies

router = APIRouter()


@router.post("/conso/run-job")
async def run(payload: RemoteConsoRequest, request: Request) -> dict:
    services, context, root, folder, _ = dependencies(request, payload.client_id)
    registry = request.app.state.module_registry
    modules = {name: registry.has_module(name) for name in ("download-pw", "download-api")}
    try:
        return await services.invoke_once(context, request, payload.model_dump(), lambda: start(services, context, root, folder, payload, modules))
    except HTTPException as exc:
        if exc.status_code == 422:
            raise HTTPException(422, "The selected consolidation inputs are invalid or unavailable.") from None
        raise
    except (ValueError, KeyError, OSError):
        raise HTTPException(422, "The selected consolidation inputs are unavailable.") from None


@router.get("/conso/job/{job_id}")
async def status(job_id: str, request: Request, client_id: str) -> dict:
    services, context, _, _, _ = dependencies(request, client_id)
    try:
        return project_status(job_id, owned_job(services, context, job_id))
    except (KeyError, ValueError):
        raise HTTPException(404, "The selected consolidation job is unavailable.") from None


@router.post("/conso/job/{job_id}/missing-action")
async def action(job_id: str, payload: RemoteConsoAction, request: Request) -> dict:
    services, context, _, _, _ = dependencies(request, payload.client_id)
    try:
        owned_job(services, context, job_id)
        session_id = resolve_portal(context, services, payload.portal_id) if payload.portal_id else ""
        return await submit_action(services, context, job_id, payload.action, session_id)
    except (KeyError, ValueError):
        raise HTTPException(404, "The selected consolidation job or portal session is unavailable.") from None
