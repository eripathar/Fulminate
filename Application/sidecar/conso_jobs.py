"""Single consolidation job lifecycle shared by desktop and private adapters."""
from __future__ import annotations

import asyncio
import uuid
from contextlib import nullcontext
from pathlib import Path
from threading import Event
from typing import Any, Callable, Dict

from fastapi import HTTPException

from Application.processing.source_files.pdf_validation import pdf_validation_scope
from Application.sidecar.activity_identity import attach_safe_job_identity
from Application.sidecar.conso_execution import _execute_conso_job
from Application.sidecar.conso_route_support import (
    normalize_periods as _normalize_periods, normalize_return_type as _normalize_return_type,
    resolve_download_dir as _resolve_download_dir, open_output_folder as _open_output_folder,
)
from Application.sidecar.models import ConsoJobStartRequest, ConsoJobStatusResponse, ConsoMissingActionRequest
from Application.sidecar.session_store import get_session
from Application.sidecar.operation_tasks import await_thread

_CONSO_JOBS: Dict[str, Dict[str, Any]] = {}
_CONSO_TASKS: set[asyncio.Task] = set()
_STARTING_CLIENTS: set[str] = set()


async def start_conso_job(req: ConsoJobStartRequest, *, installed_modules: dict[str, bool],
                          open_outputs: bool = True,
                          on_output: Callable[[str, dict], None] | None = None,
                          settings_snapshot: dict | None = None,
                          package_child: bool = False,
                          on_started: Callable[[str], None] | None = None) -> ConsoJobStatusResponse:
    identity: Dict[str, Any] = {"gstin_folder": str(req.gstin_folder or "").strip(), "portal_type": "GST"}
    attach_safe_job_identity(identity)
    client_key = str(identity.get("client_id") or identity["gstin_folder"])
    if client_key in _STARTING_CLIENTS or _has_active_job(client_key):
        raise HTTPException(status_code=409, detail={
            "code": "resource_busy", "resource_type": "consolidation", "portal_type": "GST",
            "message": "Another consolidation is already running for this saved client.",
        })

    download_dir = _resolve_download_dir(req.base_dir)
    periods = _normalize_periods(req.periods)
    return_type = _normalize_return_type(req.return_type)
    _STARTING_CLIENTS.add(client_key)
    cancelled = Event()
    workspace = []

    def prepare_workspace():
        from Application.processing.conso.source_workspace import ConsoSourceWorkspace

        workspace.append(ConsoSourceWorkspace(
            base_dir=download_dir,
            gstin_folder=req.gstin_folder,
            periods=periods,
            return_type=return_type,
            gstr1_paths=map(Path, req.gstr1_paths), gstr1_pdf_paths=map(Path, req.gstr1_pdf_paths),
            gstr2b_paths=map(Path, req.gstr2b_paths), gstr3b_paths=map(Path, req.gstr3b_paths),
            cancelled=cancelled.is_set,
        ))

    try:
        await await_thread(prepare_workspace, on_cancel=cancelled.set)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    except asyncio.CancelledError:
        if workspace:
            workspace[0].cleanup()
        raise
    finally:
        _STARTING_CLIENTS.discard(client_key)
    source_workspace = workspace[0]

    job_id = str(uuid.uuid4())
    job_state: Dict[str, Any] = {
        "status": "running",
        "activity_periods": list(periods),
        "messages": [f"Starting {return_type} Conso..."],
        "errors": [],
        "result": None,
        "missing_payload": None,
        "input_prompt": None,
        "available_actions": [],
        "awaiting_action": None,
        "awaiting_event": asyncio.Event(),
        "session_id": str(req.session_id or "").strip(),
        "gstin_folder": str(req.gstin_folder or "").strip(),
        "download_root": str(download_dir),
        "client_id": str(identity.get("client_id") or ""),
        "portal_type": "GST",
        "safe_client_label": str(identity.get("safe_client_label") or ""),
        "installed_modules": dict(installed_modules),
        "settings_snapshot": settings_snapshot or {},
        "package_child": package_child,
    }
    _CONSO_JOBS[job_id] = job_state
    if on_started is not None:
        on_started(job_id)

    async def _run_job() -> None:
        job_state["execution_entered"] = True
        # Mark the browser session as running an automation task so that
        # the context-level download handler lets Playwright-driven downloads
        # through instead of cancelling them.
        _sess_id = str(job_state.get("session_id") or req.session_id or "").strip()
        _dl = get_session(_sess_id) if _sess_id else None
        _bs = getattr(_dl, "_session", None)
        if _bs is not None:
            _bs._automation_active_count += 1
        try:
            with pdf_validation_scope() if return_type == "GSTR2B" and req.validate_flag else nullcontext():
                result = await _execute_conso_job(
                    req=req,
                    download_dir=download_dir,
                    source_dir=source_workspace.root,
                    refresh_sources=source_workspace.refresh,
                    extend_source_periods=source_workspace.extend_periods,
                    periods=periods,
                    return_type=return_type,
                    job=job_state,
                    open_outputs=open_outputs,
                )
            published = await await_thread(source_workspace.publish_result, result)
            from Application.sidecar.completed_output_identity import capture_outputs
            job_state["completed_output_identity"] = await await_thread(capture_outputs, [published.get("output_path")])
            if open_outputs and source_workspace.has_overrides and published.get("output_path"):
                published["folder_open_error"] = _open_output_folder(Path(str(published["output_path"])).parent)
            if on_output is not None and published.get("output_path"):
                await await_thread(on_output, job_id, published)
            job_state["result"] = published
            if job_state["status"] in {"running", "stopping"}:
                job_state["status"] = "done"
        except asyncio.CancelledError:
            job_state["status"] = "done"
            job_state["result"] = {"cancelled": True, "message": "Conso cancelled"}
            raise
        except Exception as exc:
            job_state["status"] = "error"
            job_state["errors"] = [str(exc)]
        finally:
            source_workspace.cleanup()
            if _bs is not None:
                _bs._automation_active_count = max(0, _bs._automation_active_count - 1)

    task = asyncio.create_task(_run_job())
    job_state["task"] = task
    _CONSO_TASKS.add(task)

    def settle(completed: asyncio.Task) -> None:
        _CONSO_TASKS.discard(completed)
        if not job_state.get("execution_entered"):
            source_workspace.cleanup()
        if completed.cancelled():
            job_state.update(status="done", result={"cancelled": True, "message": "Conso cancelled"},
                             missing_payload=None, input_prompt=None, available_actions=[])

    task.add_done_callback(settle)
    return build_job_response(job_id, job_state)


async def stop_conso_job(job_id: str):
    job = _CONSO_JOBS[job_id]
    task = job.get("task")
    if task and not task.done():
        if job["status"] != "stopping" and not task.cancelling():
            job["status"] = "stopping"
            finishing = job.get("finishing_workbook")
            job.setdefault("messages", []).append(
                "Finishing the workbook..." if finishing else "Stopping consolidation safely..."
            )
            if not finishing:
                task.cancel()
        await asyncio.gather(asyncio.shield(task), return_exceptions=True)
    return build_job_response(job_id, job)



async def submit_missing_action(job_id: str, req: ConsoMissingActionRequest, *,
                                download_available: bool) -> ConsoJobStatusResponse:
    job = _CONSO_JOBS.get(job_id)
    if not job:
        raise HTTPException(status_code=404, detail="Conso job not found")
    if str(job.get("status")) != "awaiting_input":
        raise HTTPException(status_code=400, detail="Conso job is not waiting for input")

    requested_action = str(req.action or "").strip().lower() or "cancel"
    if requested_action.startswith("download_") and not download_available:
        raise HTTPException(status_code=409, detail="Portal Downloads module is not installed.")
    available_actions = [str(action) for action in job.get("available_actions", [])]
    if requested_action not in available_actions:
        raise HTTPException(status_code=409, detail="That action is no longer available. Choose another action.")
    if requested_action == "import_folder":
        raise HTTPException(status_code=409, detail="Import the folder before resuming this job.")
    session_id = str(req.session_id or "").strip()
    if session_id:
        job["session_id"] = session_id
    job["awaiting_action"] = requested_action
    event = job.get("awaiting_event")
    if isinstance(event, asyncio.Event):
        event.set()
    return build_job_response(job_id, job)




def _has_active_job(client_key: str) -> bool:
    for job in _CONSO_JOBS.values():
        job_key = str(job.get("client_id") or job.get("gstin_folder") or "")
        if job_key == client_key and str(job.get("status") or "") in {"running", "awaiting_input", "stopping"}:
            return True
    return False


def build_job_response(job_id: str, job: Dict[str, Any]) -> ConsoJobStatusResponse:
    messages = [str(item) for item in list(job.get("messages", []))]
    result = dict(job.get("result") or {}) or None
    message = ""
    if result:
        message = str(result.get("message") or "").strip()
    if not message:
        message = messages[-1] if messages else ""
    from Application.sidecar.workflow_progress import message_progress
    status = str(job.get("status", "running"))
    summary = (result or {}).get("period_summary") or {}
    issues = bool(job.get("errors") or (result or {}).get("validation_status") in {"mismatches", "errors"}
                  or (result or {}).get("periods_with_errors") or (result or {}).get("periods_with_mismatches")
                  or summary.get("missing_by_source") or summary.get("mismatch_periods"))
    progress_status = ("stopped" if (result or {}).get("cancelled") else
                       "running" if status == "done" and result is None else
                       "failed" if status == "done" and not (result or {}).get("output_path") else status)
    return ConsoJobStatusResponse(
        progress=message_progress(messages, progress_status, needs_attention=issues, limit=200, periods=job.get("activity_periods")),
        job_id=job_id,
        status=str(job.get("status", "running")),
        message=message,
        last_message=messages[-1] if messages else "",
        messages=messages,
        missing_payload=job.get("missing_payload"),
        input_prompt=job.get("input_prompt"),
        available_actions=[str(item) for item in list(job.get("available_actions", []))],
        result=result,
        errors=[str(item) for item in list(job.get("errors", []))],
    )


async def shutdown_conso_jobs() -> None:
    for task in tuple(_CONSO_TASKS):
        task.cancel()
    if _CONSO_TASKS:
        await asyncio.gather(*tuple(_CONSO_TASKS), return_exceptions=True)
