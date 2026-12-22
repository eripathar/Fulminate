from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException

from Application.security.authentication.routes import current_user
from Application.sidecar.client_access import require_owned

from Application.sidecar.routes.download import get_job_store

router = APIRouter(prefix="/download", tags=["download"])


@router.get("/progress/{job_id}")
async def progress(job_id: str, user=Depends(current_user)):
    jobs = get_job_store()
    job = jobs.get(job_id)
    if not job:
        raise HTTPException(status_code=404, detail="Job not found")
    require_owned(user, job, not_found="Job not found")

    messages = list(job.get("messages", []))
    return {
        "job_id": job_id,
        "status": job.get("status", "running"),
        "messages": messages,
        "last_message": messages[-1] if messages else "",
    }
