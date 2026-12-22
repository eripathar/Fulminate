from __future__ import annotations

from typing import List, Literal

from pydantic import BaseModel, Field
from Application.tool_runtime.public_contracts import ApprovalReviewV1, TaskOutcomeV1

ActivityStatus = Literal[
    "queued",
    "waiting_for_automation",
    "running",
    "stopping",
    "paused",
    "action_required",
    "succeeded",
    "completed_with_issues",
    "failed",
    "rejected",
    "expired",
    "cancelled",
]
ClientScope = Literal["current_client", "other_client", "global"]
NotificationSeverity = Literal["info", "success", "warning", "error"]


class ActivityPublicRecord(BaseModel):
    workspace_owner: str = Field(default="", exclude=True)
    starter: str = Field(default="", exclude=True)  # Server-only (L4).
    activity_id: str
    source_type: str
    source_job_id: str
    client_scope: ClientScope
    client_id: str = ""
    portal_type: Literal["", "GST", "IT", "TDS"] = ""
    safe_client_label: str = ""
    source_label: str = ""
    title: str
    status: ActivityStatus
    percent: int = Field(default=0, ge=0, le=100)
    latest_message: str = ""
    messages: List[str] = Field(default_factory=list)
    started_at: str
    updated_at: str
    completed_at: str = ""
    can_cancel: bool = False
    can_approve: bool = False
    can_reject: bool = False
    can_retry: bool = False
    can_open_file: bool = False
    can_open_folder: bool = False
    approval_review: ApprovalReviewV1 | None = None
    outcomes: tuple[TaskOutcomeV1, ...] = ()


class NotificationPublicRecord(BaseModel):
    workspace_owner: str = Field(default="", exclude=True)
    starter: str = Field(default="", exclude=True)  # Server-only (L4).
    source_type: str = Field(default="", exclude=True)  # Server-only (L4).
    task_id: str = Field(default="", exclude=True)  # Server-only provenance, not an API field.
    notification_id: int
    activity_id: str
    client_scope: ClientScope
    client_id: str = ""
    portal_type: Literal["", "GST", "IT", "TDS"] = ""
    safe_client_label: str = ""
    source_label: str = ""
    event_type: str
    title: str
    message: str
    severity: NotificationSeverity
    created_at: str
    read: bool = False


class ActivitySnapshot(BaseModel):
    revision: int
    activities: List[ActivityPublicRecord] = Field(default_factory=list)
    notifications: List[NotificationPublicRecord] = Field(default_factory=list)
    active_count: int = 0
    unread_count: int = 0


class ActivityOpenRequest(BaseModel):
    target: Literal["file", "folder"]


class McpAccessApprovalRequest(BaseModel):
    scope_kind: Literal["client", "segment"]
    scope_id: str = Field(min_length=1, max_length=96)
    access_level: Literal["read", "read_download", "read_notices", "read_sync_notices"]
    duration: Literal["once", "30_minutes", "app_session"]


class NotificationReadRequest(BaseModel):
    up_to_notification_id: int = Field(ge=0)


class NotificationCreateRequest(BaseModel):
    title: str = Field(min_length=1, max_length=160)
    message: str = Field(min_length=1, max_length=300)
    severity: NotificationSeverity = "success"
    event_type: str = Field(default="app_feedback", min_length=1, max_length=48)


class ScheduleFeedbackRequest(BaseModel):
    action: Literal["created_and_enabled", "updated", "deleted", "enabled", "paused", "authorized", "manual_occurrence_prepared"]
    schedule_name: str = Field(min_length=1, max_length=120)
    outcome: Literal["success", "error"]
    error_message: str = Field(default="", max_length=300)
