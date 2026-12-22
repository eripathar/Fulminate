"""Search TP intent adapters reuse review and executable search workflows."""
from Application.storage_paths import processing_temp
from pathlib import Path

from Application.sidecar.remote_portal import portal_operations, resolve_portal
from Application.sidecar.remote_uploads import WorkflowUploadPolicy
from Application.sidecar.config import resolve_default_download_dir


def search_policy(root: Path) -> WorkflowUploadPolicy:
    from Application.sidecar.routes.search_tp_review import SEARCH_TP_MAX_FILE_BYTES
    return WorkflowUploadPolicy("search-tp", processing_temp("remote-inputs"),
                                frozenset({".csv", ".xlsx", ".xls"}),
                                max_file_bytes=SEARCH_TP_MAX_FILE_BYTES)


def review_search(services, context, manual_text: str, upload_id: str = "") -> dict:
    from Application.sidecar.routes.search_tp_review import _split_manual_text, _read_selected_path_column_a, _review_response
    values = _split_manual_text(manual_text)
    if upload_id:
        def read(paths):
            for path in paths.values():
                values.extend(_read_selected_path_column_a(str(path)))
        services.uploads.read(context, upload_id, "search-tp", read)
    return _review_response(values).model_dump()


async def start_search(request, services, context, payload: dict) -> dict:
    from Application.sidecar.routes.search_tp_jobs import start_search_operation
    from Application.sidecar.search_tp_sidecar import SearchTpStartRequest
    payload.pop("client_id", None)
    portal_id = payload.pop("portal_id", "")
    session_id = resolve_portal(context, services, portal_id) if payload.get("mode") == "with_login" else ""
    state = portal_operations(services)
    root = resolve_default_download_dir()
    def publish(job_id, path):
        state.outputs[job_id] = [services.outputs.publish(context, job_id, root, path,
            media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet").descriptor()]
    result = await start_search_operation(SearchTpStartRequest(session_id=session_id, **payload),
        on_output=publish, track_task=state.track)
    return search_status(context, services, state.bind(context, "search", result.job_id))


def search_status(context, services, key: str, *, cancel: bool = False) -> dict:
    from Application.sidecar.routes.search_tp_jobs import _JOBS
    state = portal_operations(services)
    job_id = state.resolve(context, key, "search")
    job = _JOBS[job_id]
    if cancel:
        job["cancel_event"].set()
    status = job["status"]
    return {"job_id": key, "status": status, "completed": job.get("completed", 0),
        "total": job.get("total", 0), "message": "Search TP " + status + ".",
        "last_message": "Search TP " + status + ".", "messages": [], "current_gstin": "",
        "output_name": Path(job["output_path"]).name if job.get("output_path") else None,
        "outputs": state.outputs.get(job_id, []),
        "errors": ["Search TP failed. Review the runtime machine."] if job.get("errors") else []}
