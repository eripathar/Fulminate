from __future__ import annotations

import asyncio
import re
import threading
import uuid
from pathlib import Path
from typing import Any, Callable, Dict

from Application.modules.registry import ModuleRegistry, get_module_registry
from Application.sidecar.activity_service import activity_service, mcp_source_label
from Application.sidecar.activity_identity import attach_safe_job_identity
from Application.sidecar.folder_open import open_path_in_front

_SEEN: set[tuple[str, str]] = set()
_HISTORICAL_TOOL_RUN_IDS: set[str] = set()
_SCHEDULE_MANAGEMENT_TOOL_REFS = {
    "create_schedule", "update_schedule", "delete_schedule", "authorize_schedule", "enable_schedule",
    "disable_schedule", "run_schedule_now", "list_schedules", "list_schedule_occurrences",
    "list_schedule_events",
}


def publish_return_import_activity(
    *, gstin_folder: str, return_type: str, selected_names: list[str],
    imported: int, skipped: int, saved: bool, skipped_details: list[str] | None = None,
) -> None:
    job_id = uuid.uuid4().hex
    title = f"{return_type} source import"
    identity: dict[str, Any] = {"gstin_folder": gstin_folder, "portal_type": "GST"}
    attach_safe_job_identity(identity)
    activity_service.publish(
        source_type="return_import", source_job_id=job_id, title=title,
        status="running", client_id=str(identity.get("client_id") or ""),
        portal_type="GST", safe_client_label=str(identity.get("safe_client_label") or ""),
        message="Review completed.",
    )
    for raw_name in selected_names:
        name = Path(str(raw_name or "file")).name
        safe_name = re.sub(r"\b\d{2}[A-Z]{5}\d{4}[A-Z][A-Z0-9]Z[A-Z0-9]\b", "[GSTIN]", name, flags=re.IGNORECASE)
        activity_service.publish(
            source_type="return_import", source_job_id=job_id, title=title,
            status="running", message=f"Accepted: {safe_name}",
        )
    for detail in skipped_details or []:
        safe_detail = re.sub(r"\b\d{2}[A-Z]{5}\d{4}[A-Z][A-Z0-9]Z[A-Z0-9]\b", "[GSTIN]", str(detail), flags=re.IGNORECASE)
        activity_service.publish(
            source_type="return_import", source_job_id=job_id, title=title,
            status="running", message=f"Skipped: {safe_detail}",
        )
    activity_service.publish(
        source_type="return_import", source_job_id=job_id, title=title,
        status="completed_with_issues" if skipped else "succeeded", percent=100,
        message=f"{imported} file(s) {'saved' if saved else 'selected temporarily'}; {skipped} skipped.",
    )


def _status(value: object) -> str:
    raw = str(value or "running").lower()
    if raw in {"done", "success", "succeeded", "complete"}:
        return "succeeded"
    if raw == "completed_with_issues":
        return "completed_with_issues"
    if raw in {"error", "failed"}:
        return "failed"
    if raw in {"cancelled", "stopped"}:
        return "cancelled"
    if raw in {"awaiting_input", "action_required"}:
        return "action_required"
    if raw in {"waiting_for_automation", "paused"}:
        return raw
    return "queued" if raw == "queued" else "running"


def _message(job: Dict[str, Any]) -> str:
    messages = job.get("messages") or []
    return str(job.get("last_message") or job.get("message") or (messages[-1] if messages else "") or "")


def _compact_message(message: str) -> str:
    return next((line.strip() for line in str(message or "").splitlines() if line.strip()), "")


def _percent(job: Dict[str, Any]) -> int:
    total = int(job.get("total") or 0)
    completed = int(job.get("completed") or 0)
    return max(0, min(100, round(completed * 100 / total))) if total else (100 if _status(job.get("status")) == "succeeded" else 0)


def _open_callback(path_value: object, *, folder: bool) -> Callable[[], None] | None:
    raw = str(path_value or "").strip()
    if not raw:
        return None
    path = Path(raw)
    return lambda: open_path_in_front(path.parent if folder and path.suffix else path)


def _cancel_callback(source_type: str, job: Dict[str, Any]) -> Callable[[], None] | None:
    cancel = job.get("cancel")
    if callable(cancel):
        return cancel
    if source_type in {"download", "reco"} and isinstance(job.get("stop"), dict):
        return lambda: job["stop"].update({"stop": True})
    event = job.get("cancel_event")
    if source_type == "search_tp" and isinstance(event, threading.Event):
        return event.set
    return None


def _publish_store(source_type: str, title: str, store: Dict[str, Dict[str, Any]]) -> None:
    for job_id, job in list(store.items()):
        if source_type == "conso" and job.get("package_child"):
            continue
        if job.get("workspace_continued"):
            continue
        attach_safe_job_identity(job)
        workflow_id = str(job.get("workspace_activity_id") or job_id)
        key = (source_type, workflow_id)
        output = job.get("output_path")
        state = job.get("status")
        if state == "done" and job.get("workspace_mode") == "prepare":
            state = "awaiting_input"
        status = _status(state)
        if state == "stopping" and (job.get("workspace_owner") or job.get("remote_job")):
            status = "stopping"
        cancel = _cancel_callback(source_type, job)
        if source_type == "conso" and (job.get("workspace_owner") or job.get("remote_job")) and job.get("client_id"):
            from Application.sidecar.conso_jobs import stop_conso_job
            cancel = lambda job_id=job_id: stop_conso_job(job_id)
            output = output or (job.get("result") or {}).get("output_path")
            if (job.get("result") or {}).get("cancelled"):
                status = "cancelled"
            elif state == "done":
                result = job.get("result")
                status = "running" if not result else "succeeded" if result.get("output_path") else "failed"
        activity_service.publish(
            source_type=source_type, source_job_id=workflow_id, title=title,
            client_id=str(job.get("client_id") or ""),
            portal_type=str(job.get("portal_type") or ""),
            safe_client_label=str(job.get("safe_client_label") or ""),
            status=status, percent=_percent(job), message=_compact_message(_message(job)) if source_type == "reco" else _message(job),
            notify=key not in _SEEN, cancel=cancel,
            workspace_owner=str(job.get("workspace_owner") or ""), starter=str(job.get("owner") or ""),
            open_file=_open_callback(output, folder=False), open_folder=_open_callback(output, folder=True),
        )
        _SEEN.add(key)


def publish_existing_workflow_jobs(module_registry: ModuleRegistry | None = None) -> None:
    from Application.sidecar import preparation_jobs
    from Application.sidecar.routes import conso, conso_actions, reco, refund, search_tp_jobs
    from Application.tool_runtime.redaction import redact_runtime_value

    _publish_store("conso", "Returns consolidation", conso._CONSO_JOBS)
    for job_id, package in list(preparation_jobs.JOBS.items()):
        activity_service.publish(
            source_type="annual_package", source_job_id=job_id, title="Annual Package",
            client_id=str(package["client"].client_id), portal_type="GST",
            status="stopping" if package["status"] == "stopping" else _status(package["status"]),
            message=str(redact_runtime_value(_message(package))), workspace_owner=package["owner"],
            cancel=lambda package=package: preparation_jobs.stop(package),
        )
    _publish_store("pdf_merge", "PDF merge", conso_actions._PDF_JOBS)
    _publish_store("reco", "Reconciliation", reco._RECO_JOBS)
    _publish_store("refund", "Refund workbook", refund._JOBS)
    _publish_store("search_tp", "Search Taxpayer", search_tp_jobs._JOBS)
    registry = module_registry or get_module_registry()
    for record in registry.records():
        if not record.available:
            continue
        for source in registry.load_activity_sources(record.module_id):
            _publish_store(source.source_type, source.title, source.store)


def publish_login_jobs(jobs: list[dict] | None = None) -> None:
    if jobs is None:
        from Application.credentials.login_jobs import login_job_manager
        jobs = login_job_manager.list_recent()
    from Application.sidecar.routes.login_jobs import _JOB_OWNERS
    for job in jobs:
        status = {
            "completed": "succeeded",
            "needs_user_action": "action_required",
            "retrying": "running",
        }.get(str(job["state"]), str(job["state"]))
        key = ("login_job", str(job["job_id"]))
        message = str(job["progress_message"])
        if str(job.get("portal_type", "")).upper() == "GST" and status in {"failed", "action_required"}:
            from Application.credentials.login_jobs import gst_login_cause
            _reason, message = gst_login_cause(job["state"], message)
        activity_service.publish(
            source_type="login_job",
            source_job_id=str(job["job_id"]),
            client_id=str(job["client_id"]),
            portal_type=str(job["portal_type"]),
            safe_client_label=str(job["safe_client_label"]),
            source_label=mcp_source_label(job.get("actor_label")) if job.get("caller_type") == "mcp" else "",
            starter=_JOB_OWNERS.get(str(job["job_id"]), ""),
            title=f"{job['portal_type']} portal login",
            status=status,
            message=message,
            notify=key not in _SEEN and status in {
                "succeeded", "completed_with_issues", "failed", "rejected", "expired", "cancelled", "action_required",
            },
            cancel=(
                lambda job_id=str(job["job_id"]), job_status=status: login_job_manager.cancel(job_id)
                if job_status in {"queued", "running", "action_required"}
                else None
            ),
        )
        _SEEN.add(key)


async def publish_tool_runtime(tool_runtime) -> None:
    if tool_runtime is None:
        return
    for record in await tool_runtime.store.list_tasks(200):
        if record.task_id in _HISTORICAL_TOOL_RUN_IDS:
            continue
        if record.tool_ref.rsplit("@", 1)[0] in _SCHEDULE_MANAGEMENT_TOOL_REFS:
            continue
        # A started notice sync owns the user-facing Activity record.  Keep the
        # parent Task internal so one request does not produce two cards.
        if (
            record.tool_ref == "fetch_notices@1"
            and record.approval_status != "pending"
            and record.status != "input_required"
        ):
            continue
        key = ("task", record.task_id)
        if record.approval_status == "pending" or record.status == "input_required":
            status = "action_required"
        elif record.status == "working":
            status = "running"
        elif record.status == "completed":
            status = "completed_with_issues" if record.result.get("has_issues") else "succeeded"
        elif record.status == "cancelled" and record.approval_status == "rejected":
            status = "expired" if "expired" in record.status_message.lower() else "rejected"
        else:
            status = record.status
        public_result = await tool_runtime.public_result(record)
        is_notice_sync = record.tool_ref == "fetch_notices@1"
        if record.approval_status == "pending":
            cancel = None
            approve = (None if record.source == "schedule" and not tool_runtime.schedules.execution_available
                       else lambda payload=None, task_id=record.task_id: tool_runtime.approve(task_id, payload))
            reject = lambda task_id=record.task_id: tool_runtime.reject(task_id)
        elif status in {"queued", "waiting_for_automation", "running", "paused", "action_required"}:
            cancel = (
                None
                if is_notice_sync and status == "action_required"
                else lambda task_id=record.task_id: tool_runtime.cancel(task_id)
            )
            approve = None
            reject = None
        else:
            cancel = None
            approve = None
            reject = None
        list_targets = getattr(tool_runtime.store, "list_task_targets", None)
        targets = await list_targets(record.task_id) if list_targets is not None else []
        target = targets[0] if len(targets) == 1 else None
        safe_label = ""
        if target is not None:
            try:
                safe_label = (await tool_runtime.clients.by_id(target["client_id"])).name
            except Exception:
                safe_label = "Saved client"
        elif targets:
            safe_label = f"{len(targets)} clients"
        activity_service.publish(
            source_type="task",
            source_job_id=record.task_id,
            client_id=str(target["client_id"] if target is not None else ""),
            portal_type=str(target["portal_type"] if target is not None else ""),
            safe_client_label=safe_label,
            source_label=mcp_source_label(record.caller_label) if record.source == "mcp" else "",
            title=record.tool_ref.rsplit("@", 1)[0].replace("_", " ").title(),
            status=status,
            percent=100 if status in {"succeeded", "completed_with_issues", "failed", "rejected", "expired", "cancelled"} else 0,
            message=record.status_message,
            notify=key not in _SEEN and status in {
                "succeeded", "completed_with_issues", "failed", "cancelled", "action_required"
            },
            cancel=cancel,
            approve=approve,
            reject=reject,
            retry=None,
            approval_review=public_result.review,
            outcomes=getattr(public_result, "outcomes", ()),
        )
        _SEEN.add(key)


async def _prime_historical_tasks(tool_runtime) -> None:
    if tool_runtime is None:
        return
    terminal = {"completed", "failed", "cancelled"}
    records = await tool_runtime.store.list_tasks(200)
    _HISTORICAL_TOOL_RUN_IDS.update(record.task_id for record in records if record.status in terminal)


async def run_activity_adapter(
    stop_event: asyncio.Event,
    module_registry: ModuleRegistry | None = None,
    tool_runtime=None,
) -> None:
    from Application.credentials.login_jobs import login_job_manager
    await _prime_historical_tasks(tool_runtime)
    from Application.tool_runtime.change_wake import runtime_change_wake
    changes = runtime_change_wake.subscribe()
    await anext(changes)
    await publish_tool_runtime(tool_runtime)

    async def project_runtime_changes() -> None:
        async for _revision in changes:
            await publish_tool_runtime(tool_runtime)

    projection_task = asyncio.create_task(project_runtime_changes())
    try:
        while not stop_event.is_set():
            publish_existing_workflow_jobs(module_registry)
            login_jobs = await asyncio.to_thread(login_job_manager.list_recent)
            if stop_event.is_set():
                break
            publish_login_jobs(login_jobs)
            try:
                await asyncio.wait_for(stop_event.wait(), timeout=1.0)
            except asyncio.TimeoutError:
                pass
    finally:
        projection_task.cancel()
        await asyncio.gather(projection_task, return_exceptions=True)
        await changes.aclose()
