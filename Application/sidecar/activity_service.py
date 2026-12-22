from __future__ import annotations

import inspect
import uuid
from collections import OrderedDict
from threading import RLock
from typing import Any, Dict

from Application.business_rules.gstin_validation import normalize_gstin
from Application.sidecar.activity_models import ActivityPublicRecord, ActivitySnapshot, NotificationPublicRecord
from Application.sidecar.activity_records import Action, _Activity, _Notification, _now, _safe_public_text, mcp_source_label
from Application.tool_runtime.public_contracts import ApprovalReviewV1, TaskOutcomeV1

ACTIVE_STATUSES = {"queued", "waiting_for_automation", "running", "stopping", "paused", "action_required"}
TERMINAL_STATUSES = {"succeeded", "completed_with_issues", "failed", "rejected", "expired", "cancelled"}


class ActivityService:
    def __init__(self) -> None:
        self._lock = RLock()
        self._activities: "OrderedDict[tuple[str, str], _Activity]" = OrderedDict()
        self._cleared: dict[tuple[str, str], str] = {}
        self._notifications: list[_Notification] = []
        self._revision = 0
        self._next_notification_id = 1

    @staticmethod
    def _next_actions(
        record: _Activity, *, status: str, cancel: Action | None, retry: Action | None,
        approve: Action | None, reject: Action | None, open_file: Action | None,
        open_folder: Action | None, approval_review: ApprovalReviewV1 | None,
    ) -> tuple[Action | None, Action | None, Action | None, Action | None, Action | None, Action | None]:
        next_cancel = cancel if cancel is not None else (None if status not in ACTIVE_STATUSES else record.cancel)
        next_approve, next_reject = record.approve, record.reject
        if approval_review is not None or approve is not None or reject is not None:
            next_approve, next_reject = approve, reject
        if status in TERMINAL_STATUSES:
            next_approve, next_reject = None, None
        return (
            next_cancel,
            next_approve,
            next_reject,
            retry or record.retry,
            open_file or record.open_file,
            open_folder or record.open_folder,
        )

    @staticmethod
    def _action_visibility(actions: tuple[Action | None, Action | None, Action | None, Action | None, Action | None, Action | None], status: str) -> tuple[bool, bool, bool, bool, bool, bool]:
        cancel, approve, reject, retry, open_file, open_folder = actions
        return (
            cancel is not None and status in ACTIVE_STATUSES and status != "stopping",
            approve is not None and status == "action_required",
            reject is not None and status == "action_required",
            retry is not None and status in {"action_required", "failed", "cancelled"},
            open_file is not None,
            open_folder is not None,
        )

    def publish(
        self, *, source_type: str, source_job_id: str, title: str, status: str,
        client_gstin: str = "", percent: int = 0, message: str = "", notify: bool = False,
        client_id: str = "", portal_type: str = "", safe_client_label: str = "",
        source_label: str = "", workspace_owner: str = "", starter: str = "",
        cancel: Action | None = None, retry: Action | None = None,
        approve: Action | None = None, reject: Action | None = None,
        open_file: Action | None = None, open_folder: Action | None = None,
        approval_review: ApprovalReviewV1 | None = None,
        outcomes: tuple[TaskOutcomeV1, ...] | None = None,
    ) -> str:
        key = (str(source_type), str(source_job_id))
        with self._lock:
            if key in self._cleared:
                if status not in ACTIVE_STATUSES:
                    return self._cleared[key]
                del self._cleared[key]
            record = self._activities.get(key)
            created = record is None
            if record is None:
                record = _Activity(
                    activity_id=str(uuid.uuid4()), source_type=key[0], source_job_id=key[1],
                    client_gstin=normalize_gstin(client_gstin), title=_safe_public_text(title), status=status,
                    client_id=str(client_id or ""), portal_type=str(portal_type or "").upper(),
                    safe_client_label=str(safe_client_label or ""),
                    source_label=str(source_label or ""),
                    workspace_owner=workspace_owner, starter=str(starter or ""),
                    percent=max(0, min(100, int(percent))), latest_message=_safe_public_text(message),
                    approval_review=approval_review,
                    outcomes=outcomes or (),
                )
                self._activities[key] = record
            if starter and not record.starter:
                record.starter = str(starter)  # Jobs may record their starter after the first publish.
            previous_status = record.status
            next_actions = self._next_actions(
                record, status=status, cancel=cancel, retry=retry, approve=approve, reject=reject,
                open_file=open_file, open_folder=open_folder, approval_review=approval_review,
            )
            if (
                not created
                and record.title == _safe_public_text(title or record.title)
                and record.status == status
                and record.percent == max(0, min(100, int(percent)))
                and record.latest_message == _safe_public_text(message or record.latest_message)
                and record.client_id == str(client_id or record.client_id)
                and record.portal_type == str(portal_type or record.portal_type).upper()
                and record.safe_client_label == str(safe_client_label or record.safe_client_label)
                and record.source_label == str(source_label or record.source_label)
                and (approval_review is None or record.approval_review == approval_review)
                and (outcomes is None or record.outcomes == outcomes)
                and self._action_visibility(next_actions, status) == self._action_visibility(
                    (record.cancel, record.approve, record.reject, record.retry, record.open_file, record.open_folder),
                    record.status,
                )
                and not notify
            ):
                record.cancel, record.approve, record.reject, record.retry, record.open_file, record.open_folder = next_actions
                return record.activity_id
            record.title = _safe_public_text(title or record.title)
            record.status = status
            record.percent = max(0, min(100, int(percent)))
            record.latest_message = _safe_public_text(message or record.latest_message)
            record.client_id = str(client_id or record.client_id)
            record.portal_type = str(portal_type or record.portal_type).upper()
            record.safe_client_label = str(safe_client_label or record.safe_client_label)
            record.source_label = str(source_label or record.source_label)
            if approval_review is not None:
                record.approval_review = approval_review
            if outcomes is not None:
                record.outcomes = outcomes
            record.updated_at = _now()
            if message and (not record.messages or record.messages[-1] != message):
                record.messages.append(_safe_public_text(message))
            if status in TERMINAL_STATUSES:
                record.completed_at = record.updated_at
            record.cancel, record.approve, record.reject, record.retry, record.open_file, record.open_folder = next_actions
            if notify or previous_status != status and status in TERMINAL_STATUSES | {"action_required"}:
                self._notify(record, status, message)
            if status == "succeeded" and record.open_file is None and record.open_folder is None:
                self._activities.pop(key, None)
            self._revision += 1
            from Application.sidecar.change_stream import change_stream
            change_stream.publish()
            self._trim()
            return record.activity_id

    def notify_manual_download(self, *, title: str, message: str, failed: bool = False) -> None:
        source_id = str(uuid.uuid4())
        self.publish(
            source_type="manual_download", source_job_id=source_id, title=title,
            status="failed" if failed else "succeeded", message=message, percent=100, notify=True,
        )

    def notify_feedback(
        self, *, title: str, message: str, severity: str, event_type: str = "app_feedback",
    ) -> NotificationPublicRecord:
        """Append a session-only notification without creating queue activity."""
        with self._lock:
            item = _Notification(
                notification_id=self._next_notification_id,
                activity_id="",
                client_gstin="",
                client_id="",
                portal_type="",
                safe_client_label="",
                source_label="",
                event_type=_safe_public_text(event_type),
                title=_safe_public_text(title),
                message=_safe_public_text(message),
                severity=severity,
            )
            self._notifications.append(item)
            self._next_notification_id += 1
            self._revision += 1
            from Application.sidecar.change_stream import change_stream
            change_stream.publish()
            self._trim()
            return self._public_notification(item, "", "")

    def snapshot(self, current_gstin: str = "", current_client_id: str = "") -> ActivitySnapshot:
        current = normalize_gstin(current_gstin)
        with self._lock:
            activities = [self._public_activity(item, current, current_client_id) for item in reversed(self._activities.values())]
            notifications = [self._public_notification(item, current, current_client_id) for item in reversed(self._notifications)]
            return ActivitySnapshot(
                revision=self._revision, activities=activities, notifications=notifications,
                active_count=sum(item.status in ACTIVE_STATUSES for item in self._activities.values()),
                unread_count=sum(not item.read for item in self._notifications),
            )

    def task(self, task_id: str) -> ActivityPublicRecord | None:
        """Return the one Activity record backing a Task approval window."""
        with self._lock:
            record = self._activities.get(("task", str(task_id)))
            return self._public_activity(record, "", "") if record is not None else None

    async def invoke(self, activity_id: str, action_name: str, payload: dict | None = None, *, expected_client_id: str | None = None) -> Any:
        allowed_actions = {"cancel", "approve", "reject", "retry", "open_file", "open_folder"}
        if action_name not in allowed_actions:
            raise ValueError("Activity action is not allowed.")
        with self._lock:
            record = next((item for item in self._activities.values() if item.activity_id == activity_id), None)
            action = getattr(record, action_name, None) if record and (expected_client_id is None or record.client_id == expected_client_id) else None
        if not record or not action:
            raise ValueError(f"Activity does not support {action_name.replace('_', ' ')}.")
        result = action(payload) if payload is not None else action()
        result = await result if inspect.isawaitable(result) else result
        next_status = str(getattr(result, "status", ""))
        approval_status = str(getattr(result, "approval_status", ""))
        next_message = str(getattr(result, "message", ""))
        status = (
            "action_required" if approval_status == "pending" or next_status == "input_required"
            else "running" if next_status == "working"
            else "succeeded" if next_status == "completed"
            else "rejected" if next_status == "cancelled" and approval_status == "rejected"
            else next_status
        )
        if action_name == "cancel" and record.workspace_owner:
            # The workflow projection owns status, including final cleanup and output.
            return None
        if record is not None and status and status not in {"failed", "rejected"}:
            with self._lock:
                if self._activities.get((record.source_type, record.source_job_id)) is record:
                    record.status = status
                    record.latest_message = _safe_public_text(next_message or record.latest_message)
                    record.updated_at = _now()
                    if status not in ACTIVE_STATUSES:
                        record.cancel = None
                        record.approve = None
                        record.reject = None
                        record.retry = None
                    elif status != "action_required":
                        record.approve = None
                        record.reject = None
                    self._revision += 1
                    from Application.sidecar.change_stream import change_stream
                    change_stream.publish()
        return result

    def mark_read(self, up_to_id: int, *, notification_ids: set[int] | None = None) -> None:
        with self._lock:
            for item in self._notifications:
                if item.notification_id <= up_to_id and (notification_ids is None or item.notification_id in notification_ids):
                    item.read = True
            self._revision += 1
            from Application.sidecar.change_stream import change_stream
            change_stream.publish()

    def clear_completed(self, *, activity_ids: set[str] | None = None) -> None:
        with self._lock:
            for key, value in list(self._activities.items()):
                if value.status not in ACTIVE_STATUSES and (activity_ids is None or value.activity_id in activity_ids):
                    self._cleared[key] = value.activity_id
                    del self._activities[key]
            self._revision += 1
            from Application.sidecar.change_stream import change_stream
            change_stream.publish()

    def clear_notifications(self, *, notification_ids: set[int] | None = None) -> None:
        with self._lock:
            self._notifications[:] = [item for item in self._notifications if notification_ids is not None and item.notification_id not in notification_ids]
            self._revision += 1
            from Application.sidecar.change_stream import change_stream
            change_stream.publish()

    def _notify(self, record: _Activity, event_type: str, message: str) -> None:
        severity = "error" if event_type == "failed" else "warning" if event_type in {"action_required", "completed_with_issues", "expired"} else "success" if event_type == "succeeded" else "info"
        self._notifications.append(_Notification(
            notification_id=self._next_notification_id, activity_id=record.activity_id,
            task_id=record.source_job_id if record.source_type == "task" else "",
            workspace_owner=record.workspace_owner, starter=record.starter, source_type=record.source_type,
            client_gstin=record.client_gstin, event_type=event_type, title=record.title,
            client_id=record.client_id, portal_type=record.portal_type,
            safe_client_label=record.safe_client_label,
            source_label=record.source_label,
            message=_safe_public_text(message or record.latest_message), severity=severity,
        ))
        self._next_notification_id += 1

    def _trim(self) -> None:
        while len(self._activities) > 500:
            removable = next((key for key, item in self._activities.items() if item.status in TERMINAL_STATUSES), None)
            if removable is None:
                break
            self._activities.pop(removable)
        if len(self._notifications) > 500:
            while len(self._notifications) > 500:
                read_index = next((index for index, item in enumerate(self._notifications) if item.read), None)
                self._notifications.pop(0 if read_index is None else read_index)

    @staticmethod
    def _scope(item_gstin: str, current: str) -> str:
        if not item_gstin:
            return "global"
        return "current_client" if current and item_gstin == current else "other_client"

    def _public_activity(self, item: _Activity, current: str, current_client_id: str) -> ActivityPublicRecord:
        scope = (
            "current_client" if item.client_id and item.client_id == current_client_id
            else "other_client" if item.client_id else self._scope(item.client_gstin, current)
        )
        return ActivityPublicRecord(
            activity_id=item.activity_id, source_type=item.source_type, source_job_id=item.source_job_id,
            workspace_owner=item.workspace_owner, starter=item.starter,
            client_scope=scope, client_id=item.client_id, portal_type=item.portal_type,
            safe_client_label=item.safe_client_label, source_label=item.source_label,
            title=item.title, status=item.status,
            percent=item.percent, latest_message=item.latest_message, messages=list(item.messages),
            started_at=item.started_at, updated_at=item.updated_at, completed_at=item.completed_at,
            can_cancel=item.cancel is not None and item.status in ACTIVE_STATUSES and item.status != "stopping",
            can_approve=item.approve is not None and item.status == "action_required",
            can_reject=item.reject is not None and item.status == "action_required",
            can_retry=item.retry is not None and item.status in {"action_required", "failed", "cancelled"},
            can_open_file=item.open_file is not None, can_open_folder=item.open_folder is not None,
            approval_review=item.approval_review,
            outcomes=item.outcomes,
        )

    def _public_notification(self, item: _Notification, current: str, current_client_id: str) -> NotificationPublicRecord:
        scope = (
            "current_client" if item.client_id and item.client_id == current_client_id
            else "other_client" if item.client_id else self._scope(item.client_gstin, current)
        )
        return NotificationPublicRecord(
            notification_id=item.notification_id, activity_id=item.activity_id,
            task_id=item.task_id,
            workspace_owner=item.workspace_owner, starter=item.starter, source_type=item.source_type,
            client_scope=scope, client_id=item.client_id, portal_type=item.portal_type,
            safe_client_label=item.safe_client_label, source_label=item.source_label,
            event_type=item.event_type,
            title=item.title, message=item.message, severity=item.severity,
            created_at=item.created_at, read=item.read,
        )


activity_service = ActivityService()
