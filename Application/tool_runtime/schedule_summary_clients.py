"""Project saved client/action outcomes and verified files for schedule summaries."""
from __future__ import annotations

from collections import Counter
from collections.abc import Mapping
from datetime import date
from typing import Any

from Application.business_rules.period_rules import format_period_segments, periods_between_tokens, sort_periods_fiscal
from Application.tool_runtime.artifact_registry import ArtifactAccessError
from Application.tool_runtime.schedule_summary_contract import (
    ClientActionStatus, ScheduleClientAction, ScheduleClientProgress, ScheduleClientSummary,
    ScheduleOccurrenceSummaryRow, SummaryStatus,
    _compact, _status,
)

_SUCCESS = {"completed", "already_available"}
_ACTIVE = {"running", "pending"}
_ISSUES = {"partial", "failed", "unavailable", "cancelled", "action_required"}
_ACTION_STATUS = {
    "succeeded": "completed", "completed": "completed", "skipped_existing": "already_available",
    "completed_with_issues": "partial", "failed": "failed", "unavailable": "unavailable",
    "cancelled": "cancelled", "action_required": "action_required", "input_required": "action_required",
    "working": "running", "running": "running", "retry_wait": "pending", "queued": "pending",
    "partial": "partial", "pending": "pending", "unknown": "unknown",
}


def _outcome(records: list[Mapping[str, Any]]) -> ClientActionStatus:
    statuses = {_ACTION_STATUS.get(str(item.get("status", "")), "unknown") for item in records}
    if not statuses:
        return "unknown"
    if "running" in statuses:
        return "running"
    if "pending" in statuses:
        return "pending"
    if statuses <= _SUCCESS:
        return "already_available" if statuses == {"already_available"} else "completed"
    if statuses & _SUCCESS or "partial" in statuses:
        return "partial"
    return next((status for status in ("action_required", "failed", "cancelled", "unavailable", "unknown") if status in statuses), "unknown")


def _safe_message(status: ClientActionStatus, records: list[Mapping[str, Any]]) -> str:
    # Messages may contain selector HTML, paths, or credentials: return fixed copy only.
    if status == "already_available":
        return "Existing files were retained."
    if status == "unknown":
        return "No detailed result was recorded for this action."
    if status == "pending" and any(item.get("status") == "pending" for item in records):
        return "GST is still generating a selected file."
    if status not in _ISSUES:
        return ""
    if status == "partial":
        return "Some selected periods completed; others need attention."
    if status == "cancelled":
        return "This action was cancelled."
    if status == "unavailable":
        return "The requested output was unavailable for this run."
    text = " ".join(str(item.get("message", "")) for item in records).lower()
    if "strict mode violation" in text or "locator." in text or "navigation" in text:
        return "The portal page could not be opened or its controls could not be identified."
    if "not filed" in text or "draft" in text:
        return "The selected return was not filed."
    if "not generated" in text:
        return "The requested return was not generated on the portal."
    if "timeout" in text or "timed out" in text:
        return "The portal did not respond in time."
    if status == "action_required" or any(word in text for word in ("login", "captcha", "session")):
        return "Portal sign-in or another local action needs attention."
    return "This action did not complete. Review the portal before trying again."


async def build_client_summaries(
    runtime, *, task_id: str, run: Any, snapshot: Mapping[str, Any],
    items: list[Mapping[str, Any]], rows: list[ScheduleOccurrenceSummaryRow], tool_name: str,
) -> tuple[tuple[ScheduleClientSummary, ...], ScheduleClientProgress | None]:
    if run is None or not task_id:
        return (), None
    result = run.result or {}
    task_rows = [dict(item) for item in result.get("tasks", ()) if isinstance(item, Mapping)]
    targets = list(await runtime.store.list_task_targets(task_id))
    members = targets or [*items, *task_rows]
    client_ids = list(dict.fromkeys(str(item["client_id"]) for item in members if item.get("client_id")))
    if not client_ids:
        return (), None
    registered = await runtime.artifacts.store.list_for_run(task_id)
    active = _status(run.status) == "running"
    task_specs = {str(item.get("key", "")): item for item in snapshot.get("arguments", {}).get("tasks", ()) if isinstance(item, Mapping)}
    clients = []
    for client_id in client_ids:
        try:
            client = await runtime.clients.by_id(client_id)
            name = client.name or "Saved client"
        except Exception:
            name = "Saved client"
        client_rows = []
        for base in rows:
            if tool_name == "task_scheduled_tasks":
                matching = [item for item in task_rows if str(item.get("client_id", "")) == client_id and str(item.get("task", "")) == base.action_key]
            else:
                matching = [item for item in items if str(item.get("client_id", "")) == client_id and str(item.get("artifact", "")) == base.action_key]
                if tool_name != "fetch_returns" and len(client_ids) == 1 and not matching:
                    matching = [{"status": "failed" if result.get("has_issues") or result.get("is_error") else run.status}]
            status = _outcome(matching)
            task_periods = [str(period) for item in matching for period in item.get("periods", ())]
            task_periods += [str(item["period"]) for item in matching if item.get("period")]
            if not task_periods:
                task_periods = [str(period) for period in (task_specs.get(base.action_key, {}).get("period") or {}).get("periods", ())]
            labels, overflow = _compact([format_period_segments([period]) for period in sort_periods_fiscal(task_periods)]) if task_periods else (base.period_labels, base.period_overflow_count)
            date_range = task_specs.get(base.action_key, {}).get("date_range") or {}
            if date_range:
                try:
                    start = date.fromisoformat(date_range["start_date"])
                    end = date.fromisoformat(date_range["end_date"])
                    labels, overflow = (format_period_segments(periods_between_tokens(start.strftime("%m%Y"), end.strftime("%m%Y"))),), 0
                except (KeyError, TypeError, ValueError):
                    pass
            successful_periods = {
                str(period) for item in matching if _ACTION_STATUS.get(str(item.get("status", ""))) in _SUCCESS
                for period in (item.get("periods") or (item.get("period"),)) if period
            }
            # Composite handlers persist a coarse action status across periods,
            # but register each successful period separately in this same run.
            if tool_name == "task_scheduled_tasks" and matching and status in _SUCCESS | {"failed", "partial", "unavailable", "pending"}:
                frozen = {str(period) for period in (task_specs.get(base.action_key, {}).get("period") or {}).get("periods", ())}
                successful_periods = set(task_periods) & frozen if frozen else set(task_periods)
            artifact_ids = []
            for artifact in registered:
                if (str(artifact.get("client_id", "")) != client_id
                        or str(artifact.get("artifact_type", "")) != base.action_key
                        or str(artifact.get("period", "")) not in successful_periods):
                    continue
                try:
                    await runtime.artifacts.resolve_registered_file(str(artifact["artifact_id"]), expected_task_id=task_id)
                except ArtifactAccessError:
                    continue
                artifact_ids.append(str(artifact["artifact_id"]))
            if artifact_ids and status in {"failed", "unavailable"} and len(set(task_periods)) > 1:
                status = "partial"
            client_rows.append(ScheduleClientAction(
                action_key=base.action_key, action_label=base.action_label, status=status,
                target_labels=(name,), period_labels=labels, period_overflow_count=overflow,
                destination=base.destination, message=_safe_message(status, matching),
                direct_artifact_ids=tuple(artifact_ids),
                direct_artifact_id=artifact_ids[0] if len(artifact_ids) == 1 else None,
                can_retry=any(bool(item.get("retryable")) and item.get("status") == "failed" for item in matching),
            ))
        counts = dict(Counter(row.status for row in client_rows))
        status = _outcome([{"status": "succeeded" if row.status == "completed" else "skipped_existing" if row.status == "already_available" else row.status} for row in client_rows])
        # A completed parent can have missing legacy details. Do not invent success.
        finished = not active or bool(client_rows) and all(row.status not in _ACTIVE | {"unknown", "action_required"} for row in client_rows)
        clients.append(ScheduleClientSummary(client_id=client_id, client_name=name, status=status, finished=finished, counts=counts, rows=tuple(client_rows)))
    progress = ScheduleClientProgress(
        total=len(clients), finished=sum(client.finished for client in clients),
        successful=sum(client.status in _SUCCESS for client in clients),
        with_issues=sum(any(row.status in _ISSUES or (client.finished and row.status == "pending")
                            for row in client.rows) for client in clients),
    )
    return tuple(clients), progress


def client_summary_status(clients: tuple[ScheduleClientSummary, ...], fallback: SummaryStatus) -> SummaryStatus:
    if fallback == "running" or not clients:
        return fallback
    statuses = {row.status for client in clients for row in client.rows}
    if not statuses:
        return fallback
    if statuses <= _SUCCESS:
        return "completed"
    return "partial" if statuses & (_SUCCESS | {"partial", "pending"}) else "failed"
