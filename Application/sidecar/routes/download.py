from __future__ import annotations

from typing import Any, Dict

from Application.direct_api_capability import is_direct_api_available
from Application.downloads.item_tracking import API_COLUMN_BY_RETURN_TYPE, DOWNLOAD_COLUMN_BY_BROWSER_TARGET, DownloadItemSpec, item_key
from Application.business_rules.period_rules import browser_period_to_mmyyyy
from Application.downloads.redownload import (
    SelectedDownloadCell,
    SelectedExistingFile,
)

from fastapi import APIRouter, Depends, HTTPException, Request

from Application.security.authentication.routes import request_user
from Application.sidecar.client_access import require_owned, require_session
from Application.sidecar.session_store import get_session_target

from Application.sidecar.download_job_execution import start_download_job
from Application.sidecar.models import DownloadFilingReply
from Application.sidecar.models import DownloadStartRequest, JobStatusResponse
from Application.sidecar.security import require_any_scope

router = APIRouter(
    prefix="/download",
    tags=["download"],
    dependencies=[Depends(require_any_scope("ui:ordinary", "downloads:trigger"))],
)

_JOBS: Dict[str, Dict[str, Any]] = {}


_USER_STOP_MARKER = "download stopped by user"


def get_job_store() -> Dict[str, Dict[str, Any]]:
    return _JOBS


def _is_user_stop_text(text: str) -> bool:
    return _USER_STOP_MARKER in str(text or "").strip().lower()


def _is_user_stopped_result(result: Any) -> bool:
    if not result:
        return False

    if _is_user_stop_text(getattr(result, "message", "")):
        return True

    for err in getattr(result, "errors", []) or []:
        if _is_user_stop_text(str(err)):
            return True

    return False


def _selected_cells_from_request(req: DownloadStartRequest) -> list[SelectedDownloadCell]:
    if not req.selected_items:
        return [SelectedDownloadCell(spec.period, spec.column_key, "missing") for spec in _item_specs_from_request(req)]
    return [
        SelectedDownloadCell(
            period=str(item.period or "").strip(),
            column_key=str(item.column_key or "").strip(),
            state=str(item.state or "").strip(),
            existing_files=tuple(
                SelectedExistingFile(
                    file_path=str(existing_file.file_path or "").strip(),
                    health_state=str(existing_file.health_state or "").strip(),
                )
                for existing_file in item.existing_files
                if str(existing_file.file_path or "").strip()
            ),
        )
        for item in req.selected_items
        if str(item.period or "").strip() and str(item.column_key or "").strip()
    ]


def _item_specs_from_request(req: DownloadStartRequest) -> list[DownloadItemSpec]:
    if not req.selected_items:
        columns = {API_COLUMN_BY_RETURN_TYPE.get(str(value).upper(), "") for value in req.api_return_types}
        columns.update(DOWNLOAD_COLUMN_BY_BROWSER_TARGET.get((str(value[0]).upper(), str(value[1]).lower()), "")
                       for value in req.browser_downloads if len(value) >= 2)
        return [DownloadItemSpec(browser_period_to_mmyyyy(period) or period, column)
                for period in req.periods for column in sorted(columns) if column]
    return [
        DownloadItemSpec(
            period=str(item.period or "").strip(),
            column_key=str(item.column_key or "").strip(),
        )
        for item in req.selected_items
        if str(item.period or "").strip() and str(item.column_key or "").strip()
    ]


def _build_stats(
    *,
    selected_items: list[SelectedDownloadCell],
    conflict_action: str,
    item_results: dict[str, dict[str, Any]] | None,
) -> dict[str, int]:
    downloaded = 0
    overwritten = 0
    skipped_existing = 0
    skipped = 0
    failed = 0

    normalized_results = item_results or {}
    for item in selected_items:
        is_existing = str(item.state).strip().lower() == "available" and bool(item.existing_files)
        result = normalized_results.get(item_key(item.period, item.column_key), {})
        status = str(result.get("status", "") or "").strip().lower()
        was_downloaded = status == "success"
        was_skipped = status == "skipped"
        was_failed = status == "failed"
        if is_existing and conflict_action == "skip":
            skipped_existing += 1
            continue
        if is_existing and conflict_action == "overwrite":
            if was_downloaded:
                overwritten += 1
            elif was_skipped:
                skipped += 1
            elif was_failed:
                failed += 1
            continue
        if was_downloaded:
            downloaded += 1
        elif was_skipped:
            skipped += 1
        elif was_failed:
            failed += 1

    return {
        "downloaded": downloaded,
        "skipped_existing": skipped_existing,
        "overwritten": overwritten,
        "skipped": skipped,
        "failed": failed,
    }


@router.post("/start", response_model=JobStatusResponse)
async def start(req: DownloadStartRequest, request: Request) -> JobStatusResponse:
    on_started = None
    if request.state.caller_identity.caller_type != "mcp":
        user = request_user(request)
        if not get_session_target(req.session_id):
            raise HTTPException(403, "This session is not bound to a saved client.")
        require_session(user, req.session_id)
        on_started = lambda job_id: _JOBS[job_id].update(owner=user.user_id)  # noqa: E731
    return await start_prepared_download(req.model_copy(update={
        "review_gstr3b_filing": req.review_gstr3b_filing
        and request.state.caller_identity.caller_type != "mcp"
        and "ui:ordinary" in request.state.caller_identity.scopes,
    }), on_started=on_started, module_registry=getattr(request.app.state, "module_registry", None))


async def start_prepared_download(req: DownloadStartRequest, *, on_started=None, **execution_options) -> JobStatusResponse:
    return await start_download_job(
        req, jobs=_JOBS,
        selected_cells_from_request=_selected_cells_from_request,
        item_specs_from_request=_item_specs_from_request,
        build_stats=_build_stats,
        is_user_stopped_result=_is_user_stopped_result,
        is_user_stop_text=_is_user_stop_text,
        on_started=on_started,
        **execution_options,
    )


async def job_status(job_id: str) -> JobStatusResponse:
    job = _JOBS.get(job_id)
    if not job:
        raise HTTPException(status_code=404, detail="Job not found")

    result = job.get("result")
    errors = list(job.get("errors", []))
    if result and getattr(result, "errors", None):
        errors.extend([str(e) for e in result.errors])
    cleanup_warning = str(job.get("cleanup_warning", ""))
    if cleanup_warning:
        errors.append(cleanup_warning)

    if str(job.get("status", "")) == "stopped":
        errors = [e for e in errors if not _is_user_stop_text(e)]

    messages = list(job.get("messages", []))
    last_message = messages[-1] if messages else ""

    prompt = None
    if job.get("filing_review") is not None and is_direct_api_available():
        from Application.direct_api.download_filing_review import current_filing_prompt
        prompt = current_filing_prompt(job)
    response = JobStatusResponse(
        job_id=job_id,
        status=str(job.get("status", "running")),
        files_downloaded=len(result.files) if result else 0,
        files=[str(p) for p in result.files] if result else [],
        message=(
            str(job.get("background_message", "") or "").strip()
            if str(job.get("status", "")) == "background"
            else (cleanup_warning if job.get("status") == "done" else "")
            or (result.message if result else "") or ("Download stopped by user" if str(job.get("status", "")) == "stopped" else last_message)
        ),
        errors=list(dict.fromkeys(errors)),
        index_error=str(job.get("index_error", "")),
        completed_with_item_errors=bool(result and result.completed_with_item_errors),
        stats=job.get("stats"),
        completed_labels=list(getattr(result, "completed_labels", []) or []),
        item_results=job.get("item_results", {}),
        resource_released=bool(job.get("resource_released", False)),
        filing_prompt=prompt,
    )
    from Application.sidecar.download_progress import download_progress
    response.progress = download_progress(response)
    return response


async def stop_job(job_id: str):
    job = _JOBS.get(job_id)
    if not job:
        raise HTTPException(status_code=404, detail="Job not found")
    job["stop"]["stop"] = True
    if job.get("filing_review") is not None and is_direct_api_available():
        from Application.direct_api.download_filing_review import stop_filing_review
        stop_filing_review(job)
    return {"status": "stop_requested"}


def _authorize_download_job(request: Request, job_id: str) -> None:
    job = _JOBS.get(job_id)
    if not job:
        raise HTTPException(status_code=404, detail="Job not found")
    if request.state.caller_identity.caller_type != "mcp":
        require_owned(request_user(request), job, not_found="Job not found")


@router.get("/status/{job_id}", response_model=JobStatusResponse)
async def authorized_job_status(job_id: str, request: Request) -> JobStatusResponse:
    _authorize_download_job(request, job_id)
    return await job_status(job_id)


@router.post("/stop/{job_id}")
async def authorized_stop_job(job_id: str, request: Request):
    _authorize_download_job(request, job_id)
    return await stop_job(job_id)


def _apply_pending_filing_reply(job: dict, reply: DownloadFilingReply) -> bool:
    if job.get("filing_review") is None or not is_direct_api_available():
        return False
    from Application.direct_api.download_filing_review import apply_filing_reply
    return apply_filing_reply(job, reply)
