"""Private download intents delegate to the existing executable operation."""
from __future__ import annotations

from Application.direct_api_capability import is_direct_api_available
from Application.downloads.availability_catalog import (
    DIRECT_API_UNAVAILABLE, DOWNLOAD_MATRIX_COLUMNS_BY_KEY, requires_direct_api,
)
from Application.sidecar.remote_portal import portal_operations, resolve_portal, require_module
from Application.sidecar.models import DownloadFilingReply, DownloadStartRequest


async def start_download(request, services, context, payload: dict) -> dict:
    require_module(request, "download-pw")
    from Application.sidecar.download_job_execution import start_download_job
    from Application.sidecar.routes.download import (
        get_job_store, _selected_cells_from_request, _item_specs_from_request,
        _build_stats, _is_user_stopped_result, _is_user_stop_text,
    )
    session_id = resolve_portal(context, services, payload.pop("portal_id"))
    payload.pop("client_id", None)
    selection = DownloadStartRequest(session_id=session_id, **payload)
    registry = getattr(request.app.state, "module_registry", None)
    api_integration = registry.load_interaction("download-api") if registry and selection.api_return_types else None
    unavailable = {}
    if api_integration is None:
        blocked = {column.key for column in DOWNLOAD_MATRIX_COLUMNS_BY_KEY.values()
                   if requires_direct_api(column.api_return_type)}
        unavailable = {
            spec.key: {"item": spec.key, "period": spec.period, "column_key": spec.column_key,
                       "status": "unavailable", "attempt": 0, "source": "",
                       "message": DIRECT_API_UNAVAILABLE, "error": ""}
            for spec in _item_specs_from_request(selection) if spec.column_key in blocked
        }
        selected = [item for item in selection.selected_items if item.column_key not in blocked]
        api = [kind for kind in selection.api_return_types if not requires_direct_api(kind)]
        if unavailable and (not (selection.browser_downloads or api) or (selection.selected_items and not selected)):
            return {"job_id": "", "status": "done", "files_downloaded": 0, "files": [],
                    "message": DIRECT_API_UNAVAILABLE, "errors": [], "item_results": unavailable,
                    "resource_released": True, "outputs": []}
        selection = selection.model_copy(update={"api_return_types": api, "selected_items": selected})
    jobs = get_job_store()
    result = await start_download_job(selection,
        jobs=jobs, selected_cells_from_request=_selected_cells_from_request,
        item_specs_from_request=_item_specs_from_request, build_stats=_build_stats,
        is_user_stopped_result=_is_user_stopped_result, is_user_stop_text=_is_user_stop_text,
        api_integration=api_integration)
    jobs[result.job_id]["remote_unavailable_items"] = unavailable
    state = portal_operations(services)
    key = state.bind(context, "download", result.job_id)
    state.track(jobs[result.job_id]["task"])
    return download_status(context, services, key)


def download_status(context, services, key: str, *, stop: bool = False) -> dict:
    from Application.sidecar.routes.download import get_job_store
    job_id = portal_operations(services).resolve(context, key, "download")
    job = get_job_store()[job_id]
    if stop:
        job["stop"]["stop"] = True
    prompt = None
    if job.get("filing_review") is not None and is_direct_api_available():
        from Application.direct_api.download_filing_review import current_filing_prompt, stop_filing_review
        if stop:
            stop_filing_review(job)
        prompt = current_filing_prompt(job)
    errors = ["Download failed. Review the runtime machine."] if job.get("errors") else []
    cleanup_warning = str(job.get("cleanup_warning", ""))
    if cleanup_warning:
        errors.append(cleanup_warning)
    status = str(job.get("status", "running"))
    result = job.get("result")
    items = {item: {field: value.get(field) for field in
             ("item", "period", "column_key", "status", "attempt", "source")}
             | {"message": "", "error": "A download failed." if value.get("error") else ""}
             for item, value in job.get("item_results", {}).items()}
    items.update(job.get("remote_unavailable_items", {}))
    return {"job_id": key, "status": status, "files_downloaded": len(result.files) if result else 0,
            "files": [], "message": (cleanup_warning if status == "done" else "") or f"Download {status}.",
            "stats": job.get("stats"),
            "errors": errors,
            "index_error": "The Downloads index could not be updated. Rescan this customer."
            if job.get("index_error") else "", "item_results": items,
            "completed_labels": list(getattr(result, "completed_labels", []) or []),
            "completed_with_item_errors": bool(result and result.completed_with_item_errors),
            "filing_prompt": prompt.model_dump() if prompt is not None else None,
            "resource_released": bool(job.get("resource_released")), "outputs": []}


def answer_download_filing(context, services, key: str, reply: DownloadFilingReply) -> bool:
    from Application.sidecar.routes.download import _apply_pending_filing_reply, get_job_store

    job_id = portal_operations(services).resolve(context, key, "download")
    return _apply_pending_filing_reply(get_job_store()[job_id], reply)
