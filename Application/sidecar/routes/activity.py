from __future__ import annotations

import asyncio

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import StreamingResponse

from Application.sidecar.activity_models import ActivityOpenRequest, ActivityPublicRecord, ActivitySnapshot, McpAccessApprovalRequest, NotificationCreateRequest, NotificationReadRequest, ScheduleFeedbackRequest
from Application.sidecar.activity_service import ACTIVE_STATUSES, activity_service
from Application.sidecar.client_access import require_native_path, require_owned
from Application.sidecar.remote_activity_outputs import activity_job
from Application.sidecar.remote_reco_operations import processing_binding, remote_job_identity
from Application.sidecar.routes.app_update import may_receive_upcoming_access_events
from Application.sidecar.security import require_scope, require_task_approval_access
from Application.sidecar.task_access import require_task_access, task_visible
from Application.security.authentication.routes import UserIdentity, request_user
from Application.security.authorization.service import effective_client_ids, require_client_access

router = APIRouter(
    prefix="/api/activity",
    tags=["activity"],
    dependencies=[Depends(require_scope("ui:ordinary"))],
)


def _snapshot_access(request: Request) -> tuple[UserIdentity | None, frozenset[str]]:
    try:
        user = request_user(request)
        return user, effective_client_ids(user)
    except HTTPException as exc:
        if exc.status_code != 401:
            raise
        return None, frozenset()


def _is_admin(user) -> bool:
    return getattr(user, "role", "") == "admin"


# Host routes for these job stores allow only the starter or an Admin (require_owned), so a
# job without a recorded starter (MCP, Tasks, Normal Remote) is Admin-only here as well.
STARTER_ONLY_SOURCES = frozenset({"download", "ledger", "pdf_merge", "refund", "notice_sync"})


def _hidden_from(item, user) -> bool:
    """L4: work a person starts is shown to, and acted on by, that person or an Admin."""
    if _is_admin(user):
        return False
    user_id = getattr(user, "user_id", None)
    if item.workspace_owner and item.workspace_owner != user_id:
        return True
    source_type = getattr(item, "source_type", "")
    if source_type in STARTER_ONLY_SOURCES:
        return item.starter != user_id
    if source_type == "manual_download" and not item.client_id:
        return True  # D6: a portal session not linked to a saved client is Admin-only.
    # Other sources (for example login jobs, D7) use the client grant when no starter is recorded.
    return bool(item.starter) and item.starter != user_id


def _remote_job(request: Request, record):
    if record.workspace_owner or record.source_type not in {"conso", "reco"}:
        return None
    services = getattr(request.app.state, "remote_services", None)
    return remote_job_identity(activity_job(record), processing_binding(services, record.source_job_id))


async def _visible_snapshot(request: Request, current_gstin: str = "", current_client_id: str = "") -> ActivitySnapshot:
    snapshot = activity_service.snapshot(current_gstin, current_client_id)
    user, allowed = await asyncio.to_thread(_snapshot_access, request)
    activities = []
    task_visibility = {}
    for item in snapshot.activities:
        if item.client_id and item.client_id not in allowed:
            continue
        if _hidden_from(item, user):
            continue
        remote_job = _remote_job(request, item)
        if remote_job and (remote_job["client_id"] != item.client_id
                           or (not _is_admin(user) and remote_job["owner"] != getattr(user, "user_id", None))):
            continue
        if item.source_type == "task":
            task_visibility[item.source_job_id] = await task_visible(request, item.source_job_id)
            if not task_visibility[item.source_job_id]:
                continue
        activities.append(item)
    visible_ids = {item.activity_id for item in activities}
    known_ids = {item.activity_id for item in snapshot.activities}
    notifications = []
    for item in snapshot.notifications:
        if item.client_id and item.client_id not in allowed:
            continue
        if _hidden_from(item, user):  # Checked on its own, also after its card is cleared.
            continue
        if item.task_id:
            if item.task_id not in task_visibility:
                task_visibility[item.task_id] = await task_visible(request, item.task_id)
            if not task_visibility[item.task_id]:
                continue
        elif item.activity_id in known_ids and item.activity_id not in visible_ids:
            continue
        notifications.append(item)
    return ActivitySnapshot(revision=snapshot.revision, activities=activities, notifications=notifications,
                            active_count=sum(item.status in ACTIVE_STATUSES for item in activities),
                            unread_count=sum(not item.read for item in notifications))


async def _authorize_record(request: Request, record: ActivityPublicRecord | None) -> None:
    if record is None:
        raise HTTPException(404, "Run not found.")
    remote_job = _remote_job(request, record)
    if remote_job is not None:
        if remote_job["client_id"] != record.client_id:
            raise HTTPException(404, "Run not found.")
        require_owned(request_user(request), remote_job, not_found="Run not found.")
    owned = record is not None and (record.workspace_owner or record.starter
                                    or record.source_type in STARTER_ONLY_SOURCES
                                    or (record.source_type == "manual_download" and not record.client_id))
    if owned and _hidden_from(record, request_user(request)):
        raise HTTPException(404, "Run not found.")
    if record is not None and record.client_id:
        require_client_access(request_user(request), record.client_id)
    if record is not None and record.source_type == "task":
        await require_task_access(request, record.source_job_id)


@router.get("", response_model=ActivitySnapshot)
async def get_activity(
    request: Request, current_gstin: str = "", current_client_id: str = "", revision: int = 0
) -> ActivitySnapshot:
    del revision
    return await _visible_snapshot(request, current_gstin, current_client_id)


@router.get("/events")
async def activity_events(request: Request):
    from Application.sidecar.change_stream import change_stream

    events = change_stream.events(lambda: may_receive_upcoming_access_events(request))
    return StreamingResponse(events, media_type="text/event-stream", headers={"Cache-Control": "no-cache"})


@router.get("/schedule-runtime")
async def get_schedule_runtime(request: Request) -> dict:
    """UI-only overlay data; it intentionally bypasses Task creation."""
    runtime = getattr(request.app.state, "tool_runtime", None)
    if runtime is None:
        raise HTTPException(status_code=503, detail="Schedule runtime is unavailable.")
    from Application.sidecar.schedule_runtime_snapshot import (
        filter_schedule_runtime_snapshot, read_schedule_runtime_snapshot,
    )
    from Application.sidecar.task_access import schedule_viewer
    # L4 + L11: owner or Admin, and every client of a multi-client schedule granted.
    snapshot = await read_schedule_runtime_snapshot(runtime)
    return await filter_schedule_runtime_snapshot(runtime, snapshot, await schedule_viewer(request))


@router.get("/tasks/{task_id}", response_model=ActivityPublicRecord)
async def get_task_activity(task_id: str, request: Request) -> ActivityPublicRecord:
    record = activity_service.task(task_id)
    if record is None:
        raise HTTPException(status_code=404, detail="The requested approval is no longer available.")
    await _authorize_record(request, record)
    return record


async def _invoke(request: Request, activity_id: str, action: str, payload: dict | None = None):
    record = next((item for item in activity_service.snapshot().activities if item.activity_id == activity_id), None)
    await _authorize_record(request, record)
    if record.source_type == "manual_download" and action in {"open_file", "open_folder"}:
        require_native_path(request)
    try:
        result = await activity_service.invoke(activity_id, action, payload, expected_client_id=record.client_id)
        return {"ok": True, "result": result}
    except ValueError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc


@router.post("/{activity_id}/cancel")
async def cancel_activity(activity_id: str, request: Request):
    return await _invoke(request, activity_id, "cancel")


@router.post("/{activity_id}/retry")
async def retry_activity(activity_id: str, request: Request):
    return await _invoke(request, activity_id, "retry")


async def _require_approval_access(request: Request, activity_id: str) -> None:
    record = next((item for item in activity_service.snapshot().activities if item.activity_id == activity_id), None)
    if record is None:
        raise HTTPException(status_code=404, detail="The requested approval is no longer available.")
    if record.source_type == "task":
        await require_task_approval_access(request, record.source_job_id)


@router.post("/{activity_id}/approve")
async def approve_activity(activity_id: str, http_request: Request, request: McpAccessApprovalRequest | None = None):
    await _require_approval_access(http_request, activity_id)
    return await _invoke(http_request, activity_id, "approve", request.model_dump() if request else None)


@router.post("/{activity_id}/reject")
async def reject_activity(activity_id: str, request: Request):
    await _require_approval_access(request, activity_id)
    return await _invoke(request, activity_id, "reject")


@router.post("/{activity_id}/open")
async def open_activity(activity_id: str, body: ActivityOpenRequest, request: Request):
    return await _invoke(request, activity_id, "open_file" if body.target == "file" else "open_folder")


@router.post("/notifications/read")
async def mark_notifications_read(body: NotificationReadRequest, request: Request):
    visible = await _visible_snapshot(request)
    activity_service.mark_read(body.up_to_notification_id, notification_ids={item.notification_id for item in visible.notifications})
    return {"ok": True}


@router.post("/notifications")
async def create_notification(request: NotificationCreateRequest):
    notification = activity_service.notify_feedback(
        title=request.title,
        message=request.message,
        severity=request.severity,
        event_type=request.event_type,
    )
    return {"notification": notification}


@router.post("/schedule-feedback")
async def schedule_feedback(request: ScheduleFeedbackRequest):
    labels = {
        "created_and_enabled": "Schedule created and enabled",
        "updated": "Schedule updated",
        "deleted": "Schedule deleted",
        "enabled": "Schedule enabled",
        "paused": "Schedule paused",
        "authorized": "Schedule authorized",
        "manual_occurrence_prepared": "Manual occurrence prepared",
    }
    title = labels[request.action]
    message = (
        f"{title}: {request.schedule_name}."
        if request.outcome == "success"
        else f"{title} failed: {request.schedule_name}. {request.error_message}".strip()
    )
    notification = activity_service.notify_feedback(
        title=title,
        message=message,
        severity="success" if request.outcome == "success" else "error",
        event_type="schedule_feedback",
    )
    return {"notification": notification}


@router.delete("/completed")
async def clear_completed(request: Request):
    visible = await _visible_snapshot(request)
    activity_service.clear_completed(activity_ids={item.activity_id for item in visible.activities})
    return {"ok": True}


@router.delete("/notifications")
async def clear_notifications(request: Request):
    visible = await _visible_snapshot(request)
    activity_service.clear_notifications(notification_ids={item.notification_id for item in visible.notifications})
    return {"ok": True}
