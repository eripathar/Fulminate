from __future__ import annotations

"""Schedule-summary response contracts and existing presentation helpers."""

import json
from collections.abc import Mapping
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field

SummaryStatus = Literal["running", "completed", "partial", "failed"]
Destination = Literal["downloads", "notices", "appeals", "drc03"]


def _camel(name: str) -> str:
    head, *tail = name.split("_")
    return head + "".join(part[:1].upper() + part[1:] for part in tail)


class ScheduleSummaryBase(BaseModel):
    model_config = ConfigDict(
        extra="forbid",
        alias_generator=_camel,
        populate_by_name=True,
    )


class ScheduleOccurrenceSummaryRow(ScheduleSummaryBase):
    action_key: str = Field(min_length=1, max_length=96)
    action_label: str = Field(min_length=1, max_length=160)
    target_labels: tuple[str, ...] = ()
    target_overflow_count: int = Field(default=0, ge=0)
    period_labels: tuple[str, ...] = ()
    period_overflow_count: int = Field(default=0, ge=0)
    status: SummaryStatus
    destination: Destination | None = None
    direct_artifact_id: str | None = Field(default=None, min_length=1, max_length=96)
    direct_artifact_ids: tuple[str, ...] = ()
    can_retry: bool = False


ClientActionStatus = Literal[
    "running", "pending", "completed", "already_available", "partial", "failed",
    "unavailable", "cancelled", "action_required", "unknown",
]


class ScheduleClientAction(ScheduleOccurrenceSummaryRow):
    status: ClientActionStatus
    message: str = ""


class ScheduleClientSummary(ScheduleSummaryBase):
    client_id: str = Field(min_length=1, max_length=96)
    client_name: str = Field(min_length=1)
    status: ClientActionStatus
    finished: bool = False
    counts: dict[str, int] = Field(default_factory=dict)
    rows: tuple[ScheduleClientAction, ...] = ()


class ScheduleClientProgress(ScheduleSummaryBase):
    finished: int = Field(ge=0)
    total: int = Field(ge=0)
    successful: int = Field(ge=0)
    with_issues: int = Field(ge=0)


class ScheduleOccurrenceSummary(ScheduleSummaryBase):
    schedule_id: str = Field(min_length=1, max_length=96)
    occurrence_id: str = Field(min_length=1, max_length=96)
    schedule_name: str = Field(min_length=1, max_length=160)
    fired_at: str = Field(min_length=1, max_length=64)
    status: SummaryStatus
    progress: dict[str, int] | None = None
    rows: tuple[ScheduleOccurrenceSummaryRow, ...] = ()
    can_run_now: bool = False
    message: str = ""
    clients: tuple[ScheduleClientSummary, ...] = ()
    client_progress: ScheduleClientProgress | None = None


def _json_object(value: object) -> dict[str, Any]:
    if isinstance(value, Mapping):
        return dict(value)
    try:
        parsed = json.loads(str(value or "{}"))
    except (TypeError, ValueError, json.JSONDecodeError):
        return {}
    return dict(parsed) if isinstance(parsed, dict) else {}


def _json_list(value: object) -> list[Any]:
    if isinstance(value, (list, tuple)):
        return list(value)
    try:
        parsed = json.loads(str(value or "[]"))
    except (TypeError, ValueError, json.JSONDecodeError):
        return []
    return list(parsed) if isinstance(parsed, list) else []


def _compact(values: list[str], limit: int = 3) -> tuple[tuple[str, ...], int]:
    unique: list[str] = []
    for value in values:
        label = str(value or "").strip()
        if label and label not in unique:
            unique.append(label)
    return tuple(unique[:limit]), max(0, len(unique) - limit)


def _period_label(period: str) -> str:
    token = str(period or "").strip()
    if len(token) == 6 and token.isdigit() and 1 <= int(token[:2]) <= 12:
        months = ("Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec")
        return f"{months[int(token[:2]) - 1]} '{token[4:]}"
    return token


def _status(value: object) -> SummaryStatus:
    token = str(value or "").lower()
    if token in {"working", "input_required", "queued", "waiting_for_automation", "awaiting_approval", "running", "paused", "reserved", "preparing", "conflict_waiting", "stopping", "retry_wait"}:
        return "running"
    if token in {"succeeded", "completed", "completed_with_issues", "skipped_existing", "unavailable"}:
        return "completed"
    return "failed"


def _row_status(items: list[Mapping[str, Any]], fallback: object) -> SummaryStatus:
    if not items:
        return _status(fallback)
    statuses = {str(item.get("status", "")) for item in items}
    if statuses & {"failed", "cancelled", "unavailable", "action_required"}:
        return "failed"
    if statuses & {"queued", "retry_wait", "running"}:
        return "running"
    if "pending" in statuses:
        return "partial"
    return "completed"


def _labels_from_snapshot(snapshot: Mapping[str, Any]) -> list[str]:
    presentation = snapshot.get("presentation")
    if isinstance(presentation, Mapping):
        labels = presentation.get("target_labels", ())
        if isinstance(labels, (list, tuple)):
            return [str(label) for label in labels]
    return []


async def _fallback_target_labels(runtime, schedule, task_id: str) -> list[str]:
    """Use current safe display names only when an old occurrence lacks a snapshot."""
    if task_id:
        try:
            targets = await runtime.store.list_task_targets(task_id)
            labels: list[str] = []
            for target in targets:
                try:
                    client = await runtime.clients.by_id(str(target.get("client_id", "")))
                    labels.append(client.name or client.username or "Saved client")
                except Exception:
                    labels.append("Saved client")
            if labels:
                return labels
        except Exception:
            pass
    target = _json_object(schedule.target)
    if target.get("kind") == "segment" and str(target.get("value", "")).strip():
        return [str(target["value"]).strip()]
    value = str(target.get("value", "")).strip()
    return [value] if value else []


def _artifacts(snapshot: Mapping[str, Any], schedule: Any) -> list[str]:
    presentation = snapshot.get("presentation")
    if isinstance(presentation, Mapping):
        values = presentation.get("artifact_keys", ())
        if isinstance(values, (list, tuple)) and values:
            return [str(item) for item in values]
    arguments = snapshot.get("arguments")
    if isinstance(arguments, Mapping):
        values = arguments.get("artifacts", ())
        if isinstance(values, (list, tuple)) and values:
            return [str(item) for item in values]
    if str(schedule.tool_ref).startswith("fetch_returns@"):
        return ["gstr2b_json"]
    return []


def _tool_name(tool_ref: str) -> str:
    return str(tool_ref).split("@", 1)[0]


def _destination_for_tool(tool_name: str) -> Destination | None:
    if tool_name in {"fetch_notices", "sync_notices_detailed"}:
        return "notices"
    if tool_name in {"sync_appeals", "fetch_appeals"}:
        return "appeals"
    if tool_name in {"sync_drc03", "fetch_drc03s"}:
        return "drc03"
    return None


