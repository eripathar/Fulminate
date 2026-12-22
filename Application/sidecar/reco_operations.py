"""One reconciliation continuation and job boundary for every adapter."""
from pathlib import Path
from uuid import UUID

from Application.processing.core import RecoRequest
from Application.processing.reco.common.review_snapshot import (
    REVIEW_DATABASE_NAME, ReviewSessionExpiredError, read_group_members, read_phase_page,
    review_request_fingerprint, validate_review_session,
)
from Application.sidecar.reco_coordination import reco_job_manager


def validate_continuation(request: RecoRequest) -> None:
    session_id = str((request.review_state or {}).get("review_session_id") or "").strip()
    if not session_id:
        return
    try:
        if str(UUID(session_id)) != session_id:
            raise ValueError()
    except ValueError:
        raise ReviewSessionExpiredError("This reconciliation review expired. Prepare it again.") from None
    validate_review_session(reco_job_manager.store.job_dir(session_id) / REVIEW_DATABASE_NAME,
                            request_fingerprint=review_request_fingerprint(request))


async def start_reconciliation(request: RecoRequest, *, job_mode: str, installed_modules: dict, **workspace):
    if job_mode == "run":
        validate_continuation(request)
    return await reco_job_manager.start(request, job_mode=job_mode, installed_modules=installed_modules, **workspace)


async def reconciliation_status(job_id: str, *, stop: bool = False):
    return await (reco_job_manager.stop(job_id) if stop else reco_job_manager.response(job_id))


def read_reconciliation_review(session_id: str, *, phase_id: str = "", member_ref: str = "",
                               scope: str, start: int, limit: int) -> dict:
    try:
        if str(UUID(session_id)) != session_id:
            raise ValueError()
    except ValueError:
        raise ReviewSessionExpiredError("This reconciliation review expired. Prepare it again.") from None
    path: Path = reco_job_manager.store.job_dir(session_id) / REVIEW_DATABASE_NAME
    if phase_id:
        return read_phase_page(path, phase_id=phase_id, scope=scope, start=start, limit=limit)
    return read_group_members(path, member_ref=member_ref, scope=scope, start=start, limit=limit)
