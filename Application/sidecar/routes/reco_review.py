from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from pydantic import BaseModel, Field

from Application.processing.reco.common.review_snapshot import (
    ReviewSessionExpiredError, ReviewSessionMismatchError,
)
from Application.sidecar.reco_operations import read_reconciliation_review, reconciliation_status
from Application.sidecar.reco_coordination import RecoClientIdentityError, reco_job_manager
from Application.security.authentication.routes import current_user, request_user
from Application.security.authorization.service import require_client_access
from Application.sidecar.client_access import require_owned
from Application.sidecar.reco_review_models import (
    RecoReviewGroupMembersResponse,
    RecoReviewPageResponse,
)

router = APIRouter(prefix="/api/reco/review", tags=["reco-review"])


async def start_from_workspace(request, mode, installed_modules, web_request):
    from Application.sidecar.reco_operations import start_reconciliation
    if web_request is None:
        return await start_reconciliation(request, job_mode=mode, installed_modules=installed_modules)
    user = request_user(web_request)
    previous_id = str((request.review_state or {}).get("review_session_id") or "")
    if previous_id:
        try:
            authorize_workspace_job(previous_id, web_request)
        except KeyError:
            raise ReviewSessionExpiredError(REVIEW_EXPIRED) from None
    return await start_reconciliation(request, job_mode=mode, installed_modules=installed_modules,
                                      workspace_user=user, previous_id=previous_id)


@router.get("/active/{client_id}/{kind}")
async def active_workspace_review(client_id: str, kind: str, user=Depends(current_user)):
    require_client_access(user, client_id)
    active = reco_job_manager.workspace_job(client_id, kind, user.user_id)
    return {"job_id": active[0] if active else None}


class WorkspaceReviewAnswer(BaseModel):
    review_state: dict = Field(default_factory=dict)
    allow_missing_periods: bool = False
    reprepare: bool = False


@router.post("/continue/{job_id}")
async def continue_workspace_review(job_id: str, answer: WorkspaceReviewAnswer, user=Depends(current_user)):
    from Application.sidecar.reco_operations import start_reconciliation
    job = reco_job_manager.jobs.get(job_id)
    if not job or job.get("workspace_owner") != user.user_id:
        raise HTTPException(404, "Reconciliation review not found.")
    require_client_access(user, job["client_id"])
    if not reco_job_manager.can_continue(job) or job.get("workspace_continued"):
        raise HTTPException(409, "This reconciliation review is no longer waiting for input.")
    if answer.review_state.get("review_session_id") not in (None, "", job_id):
        raise HTTPException(409, "These decisions belong to a different reconciliation review.")
    if reco_job_manager.review_expired(job):
        raise HTTPException(410, "This reconciliation review expired. Prepare it again.")
    snapshot = reco_job_manager.build_response(job_id)
    canonical = ((snapshot.data or {}).get("data") or {}).get("review_state") or {}
    review_state = {} if answer.reprepare else dict(answer.review_state)
    if not answer.reprepare and canonical.get("review_session_id"):
        review_state["review_session_id"] = canonical["review_session_id"]
    request = job["workspace_request"].model_copy(update={
        "review_state": review_state,
        "allow_missing_periods": answer.allow_missing_periods,
    })
    try:
        result = await start_reconciliation(
            request, job_mode=job.get("workspace_mode", "run") if answer.reprepare else "run",
            installed_modules=job["installed_modules"], workspace_user=user, previous_id=job_id,
        )
    except ReviewSessionExpiredError as exc:
        raise HTTPException(410, str(exc)) from exc
    except ReviewSessionMismatchError as exc:
        raise HTTPException(409, str(exc)) from exc
    except (RecoClientIdentityError, RuntimeError) as exc:
        raise HTTPException(409, "The review could not continue. Check whether another reconciliation is running.") from exc
    return {"job_id": result.job_id}


REVIEW_EXPIRED = "This reconciliation review expired. Prepare it again."


def authorize_workspace_job(job_id: str, request) -> None:
    job = reco_job_manager.jobs.get(job_id)
    if job is None:
        raise KeyError(job_id)
    require_owned(request_user(request), job, owner_key="workspace_owner", not_found="Reconciliation not found.")


@router.get("/{session_id}/phase/{phase_id}", response_model=RecoReviewPageResponse)
async def phase_page(
    session_id: str,
    phase_id: str,
    request: Request = None,
    scope: str = Query("books"),
    start: int = Query(0, ge=0),
    limit: int = Query(200, ge=1, le=500),
) -> RecoReviewPageResponse:
    try:
        authorize_workspace_job(session_id, request)
        return RecoReviewPageResponse.model_validate(read_reconciliation_review(
            session_id,
            phase_id=phase_id,
            scope=scope,
            start=start,
            limit=limit,
        ))
    except KeyError:
        raise HTTPException(status_code=410, detail=REVIEW_EXPIRED) from None
    except ReviewSessionExpiredError as exc:
        raise HTTPException(status_code=410, detail=str(exc)) from exc


@router.get("/{session_id}/group/{member_ref}/members", response_model=RecoReviewGroupMembersResponse)
async def group_members(
    session_id: str,
    member_ref: str,
    request: Request = None,
    scope: str = Query("books"),
    start: int = Query(0, ge=0),
    limit: int = Query(200, ge=1, le=500),
) -> RecoReviewGroupMembersResponse:
    try:
        authorize_workspace_job(session_id, request)
        return RecoReviewGroupMembersResponse.model_validate(read_reconciliation_review(
            session_id,
            scope=scope,
            member_ref=member_ref,
            start=start,
            limit=limit,
        ))
    except KeyError:
        raise HTTPException(status_code=410, detail=REVIEW_EXPIRED) from None
    except ReviewSessionExpiredError as exc:
        raise HTTPException(status_code=410, detail=str(exc)) from exc


__all__ = ["router"]
