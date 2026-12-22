"""Read-only business Activity projection, without local actions or raw outcomes."""
from __future__ import annotations

from fastapi import APIRouter, HTTPException, Request

from Application.sidecar.activity_models import (
    ActivityPublicRecord, ActivitySnapshot, NotificationPublicRecord, NotificationReadRequest,
)
from Application.sidecar.activity_service import ACTIVE_STATUSES, activity_service
from Application.sidecar.remote_activity_outputs import can_access_activity_job

router = APIRouter()
BUSINESS_SOURCES = {
    "conso": "Returns consolidation", "pdf_merge": "PDF merge", "reco": "Reconciliation",
    "refund": "Refund workbook", "search_tp": "Search Taxpayer", "return_import": "Return source import",
    "manual_download": "Manual return download", "download": "GST return download",
    "ledger": "Ledger export", "notice_sync": "Notice portal sync", "notice_ai": "Notice AI processing",
    "login_job": "Portal login",
}
STATUS_MESSAGES = {
    "queued": "Waiting to start.", "waiting_for_automation": "Waiting for automation on the runtime machine.",
    "running": "Business operation is running on the runtime machine.", "paused": "Business operation is paused.",
    "stopping": "Business operation is stopping.",
    "action_required": "Attention is required on the runtime machine.", "succeeded": "Business operation completed.",
    "completed_with_issues": "Business operation completed with issues. Review its result.",
    "failed": "Business operation failed. Review its result.",
    "rejected": "Business operation was rejected.", "expired": "Business operation expired.",
    "cancelled": "Business operation was cancelled.",
}


def project_activity(snapshot: ActivitySnapshot, *, has_outputs=None, can_cancel=None, can_view=None) -> ActivitySnapshot:
    activities = []
    by_id = {}
    for record in snapshot.activities:
        if (record.workspace_owner or record.source_type not in BUSINESS_SOURCES or record.source_label.startswith("MCP")
                or (can_view and not can_view(record))):
            continue
        message = STATUS_MESSAGES[record.status]
        public = ActivityPublicRecord(
            activity_id=record.activity_id, source_type=record.source_type, source_job_id=record.source_job_id,
            client_scope=record.client_scope, client_id=record.client_id, portal_type=record.portal_type,
            # Keep the existing safe customer label; all generated text is fixed.
            safe_client_label=record.safe_client_label, title=BUSINESS_SOURCES[record.source_type],
            status=record.status, percent=record.percent, latest_message=message, messages=[message],
            started_at=record.started_at, updated_at=record.updated_at, completed_at=record.completed_at,
            can_open_file=bool(has_outputs and has_outputs(record)),
            can_cancel=bool(can_cancel and can_cancel(record)),
        )
        activities.append(public)
        by_id[record.activity_id] = public
    notifications = []
    for notification in snapshot.notifications:
        record = by_id.get(notification.activity_id)
        if record is None:
            continue
        notifications.append(NotificationPublicRecord(
            notification_id=notification.notification_id, activity_id=record.activity_id,
            client_scope=record.client_scope, client_id=record.client_id, portal_type=record.portal_type,
            safe_client_label=record.safe_client_label, event_type="business_status", title=record.title,
            message=STATUS_MESSAGES[record.status], severity=notification.severity,
            created_at=notification.created_at, read=notification.read,
        ))
    return ActivitySnapshot(revision=snapshot.revision, activities=activities, notifications=notifications,
                            active_count=sum(record.status in ACTIVE_STATUSES for record in activities),
                            unread_count=sum(not record.read for record in notifications))


def _ledger_available(request: Request) -> bool:
    registry = getattr(request.app.state, "module_registry", None)
    try:
        return bool(registry and registry.has_module("ledgers"))
    except Exception:
        return False


def _can_view(services, context, allowed, record, *, ledger_available: bool) -> bool:
    return ((context.is_admin or record.client_id in allowed) and
            can_access_activity_job(services, context, record, ledger_available=ledger_available))


@router.get("/activity")
def activity(request: Request, current_client_id: str = "", revision: int = 0) -> ActivitySnapshot:
    del revision
    from Application.sidecar.routes.remote import selected_customer
    from Application.sidecar.remote_activity_outputs import activity_output_paths
    ledger_available = _ledger_available(request)
    def has_outputs(record):
        if not record.client_id or record.source_type not in {"reco", "conso", "ledger"}:
            return False
        try:
            root, folder = selected_customer(request, record.client_id)
            return bool(activity_output_paths(record, root, folder, ledger_available=ledger_available))
        except (ValueError, KeyError, RuntimeError, OSError, HTTPException):
            return False
    from Application.sidecar.remote_services import remote_services
    from Application.sidecar.remote_reco_operations import processing_state
    services = remote_services(request)
    context = services.context(request)
    from Application.security.authentication.routes import request_user
    from Application.security.authorization.service import effective_client_ids
    allowed = effective_client_ids(request_user(request))
    def can_view(record):
        return _can_view(services, context, allowed, record, ledger_available=ledger_available)
    def owned_cancel(record):
        from dataclasses import replace
        owner = replace(context, client_id=record.client_id)
        return (can_view(record) and record.source_type in {"reco", "conso"}
                and record.status in ACTIVE_STATUSES
                and owner.owns(processing_state(services).jobs.get(record.source_job_id)))
    return project_activity(activity_service.snapshot(current_client_id=current_client_id), has_outputs=has_outputs, can_cancel=owned_cancel, can_view=can_view)


@router.get("/activity/{activity_id}/outputs")
async def activity_outputs(activity_id: str, request: Request, client_id: str) -> dict:
    from Application.sidecar.remote_services import remote_services
    from Application.sidecar.routes.remote import selected_customer
    from Application.sidecar.remote_activity_outputs import publish_activity_outputs
    services = remote_services(request)
    ctx = services.context(request, client_id)
    root, folder = selected_customer(request, client_id)
    snapshot = activity_service.snapshot(current_client_id=client_id)
    record = next((item for item in snapshot.activities if item.activity_id == activity_id
                   and item.client_id == client_id and not item.workspace_owner), None)
    ledger_available = _ledger_available(request)
    if record is None or not can_access_activity_job(services, ctx, record, ledger_available=ledger_available):
        raise HTTPException(404, "The selected business output is unavailable.")
    try:
        outputs = await services.run_file_operation(publish_activity_outputs, services, ctx, record,
            root, folder, ledger_available=ledger_available)
        return {"outputs": outputs}
    except (ValueError, KeyError, RuntimeError, OSError):
        raise HTTPException(409, "The selected business output is unavailable. Refresh Activity.") from None


@router.post("/activity/notifications/read")
async def notifications_read(payload: NotificationReadRequest, request: Request) -> dict:
    from Application.security.authentication.routes import request_user
    from Application.security.authorization.service import effective_client_ids
    from Application.sidecar.remote_services import remote_services
    services = remote_services(request)
    context = services.context(request)
    allowed = effective_client_ids(request_user(request))
    ledger_available = _ledger_available(request)
    visible = project_activity(activity_service.snapshot(), can_view=lambda record: _can_view(
        services, context, allowed, record, ledger_available=ledger_available))
    eligible = {item.notification_id for item in visible.notifications}
    activity_service.mark_read(payload.up_to_notification_id, notification_ids=eligible)
    return {"ok": True}
