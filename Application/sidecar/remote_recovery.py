"""Reconstruct current-run transport references from server ownership records."""
from fastapi import APIRouter, Request, HTTPException
from Application.sidecar.remote_services import remote_services

router = APIRouter()


@router.get("/operations")
async def operations(request: Request):
    services = remote_services(request)
    context = services.context(request)
    from Application.security.authentication.routes import request_user
    from Application.security.authorization.service import effective_client_ids
    allowed = effective_client_ids(request_user(request))
    def visible(binding):
        from dataclasses import replace
        return binding[2] in allowed and replace(context, client_id=binding[2]).owns(binding)
    from Application.sidecar.conso_jobs import _CONSO_JOBS
    from Application.sidecar.reco_coordination import reco_job_manager
    jobs = []
    for job_id, binding in getattr(getattr(services, "processing_state", None), "jobs", {}).items():
        if visible(binding):
            kind = "conso" if job_id in _CONSO_JOBS else "reco"
            job = (_CONSO_JOBS if kind == "conso" else reco_job_manager.jobs).get(job_id, {})
            jobs.append({"job_id": job_id, "client_id": binding[2], "kind": kind, "status": job.get("status"), "reco_kind": job.get("reco_kind", "")})
    logins = []
    state = getattr(services, "portal_operations", None)
    if state:
        from dataclasses import replace
        from Application.credentials.login_jobs import login_job_manager
        from Application.sidecar.remote_portal import login_projection
        for key, record in tuple(state.records.items()):
            if record.kind == "login" and visible(record.binding):
                try:
                    logins.append(login_projection(replace(context, client_id=record.binding[2]), services, key, login_job_manager))
                except (KeyError, ValueError, RuntimeError):
                    continue
    return {"jobs": jobs, "logins": logins}


@router.post("/activity/{activity_id}/cancel")
async def cancel_activity(activity_id: str, request: Request):
    from Application.sidecar.activity_service import activity_service
    record = next((record for record in activity_service.snapshot().activities if record.activity_id == activity_id), None)
    if record is None or record.source_type not in {"reco", "conso"}:
        raise HTTPException(404, "The selected operation is unavailable.")
    services = remote_services(request)
    context = services.context(request, record.client_id)
    from Application.sidecar.remote_reco_operations import processing_state
    from Application.sidecar.remote_activity_outputs import can_access_activity_job
    if (not context.owns(processing_state(services).jobs.get(record.source_job_id))
            or not can_access_activity_job(services, context, record)):
        raise HTTPException(404, "The selected operation is unavailable.")
    if record.source_type == "conso":
        from Application.sidecar.conso_jobs import stop_conso_job
        await stop_conso_job(record.source_job_id)
    else:
        from Application.sidecar.reco_operations import reconciliation_status
        await reconciliation_status(record.source_job_id, stop=True)
    return {"ok": True}
