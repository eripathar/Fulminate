from __future__ import annotations

"""Assemble schedule run summaries without changing execution or retry decisions."""

from collections.abc import Mapping

from Application.business_rules.period_rules import sort_periods_fiscal
from Application.tool_runtime.artifact_registry import ArtifactAccessError
from Application.tool_runtime.artifacts import get_return_artifact
from Application.tool_runtime.schedule_summary_clients import build_client_summaries, client_summary_status
# Retain the original import surface for API adapters and existing callers.
from Application.tool_runtime.schedule_summary_contract import (
    Destination, SummaryStatus, ScheduleSummaryBase,
    ScheduleOccurrenceSummary, ScheduleOccurrenceSummaryRow,
    _artifacts, _camel, _compact, _destination_for_tool, _fallback_target_labels,
    _json_list, _json_object, _labels_from_snapshot, _period_label, _row_status,
    _status, _tool_name,
)


async def build_schedule_occurrence_summary(runtime, schedule_id: str, occurrence_id: str) -> ScheduleOccurrenceSummary | None:
    schedule = await runtime.schedules.store.get(schedule_id)
    occurrence = await runtime.schedules.store.occurrence(occurrence_id)
    if schedule is None or occurrence is None or str(occurrence.get("schedule_id")) != schedule_id:
        return None

    task_id = str(occurrence.get("task_id", ""))
    run = await runtime.store.get_task(task_id) if task_id else None
    snapshot = _json_object(occurrence.get("snapshot_json", "{}"))
    targets = _labels_from_snapshot(snapshot)
    if not targets:
        targets = await _fallback_target_labels(runtime, schedule, task_id)
    target_labels, target_overflow = _compact(targets)

    periods = _json_list(occurrence.get("periods_json", "[]"))
    presentation = snapshot.get("presentation")
    if isinstance(presentation, Mapping) and isinstance(presentation.get("periods"), (list, tuple)):
        periods = list(presentation["periods"])
    period_values = [_period_label(str(item)) for item in sort_periods_fiscal(str(item) for item in periods)]
    period_labels, period_overflow = _compact(period_values)

    task_status = run.status if run is not None else occurrence.get("status", "")
    result = getattr(run, "result", {}) or {}
    overall_status = "failed" if bool(result.get("has_issues") or result.get("is_error")) else _status(task_status)
    items: list[Mapping[str, Any]] = []
    if run is not None:
        items = list(await runtime.dispatcher.items.list(task_id))

    tool_name = _tool_name(schedule.tool_ref)
    artifact_keys = _artifacts(snapshot, schedule)
    rows: list[ScheduleOccurrenceSummaryRow] = []
    if tool_name == "task_scheduled_tasks":
        task_rows = list((getattr(run, "result", {}) or {}).get("tasks", ())) if run is not None else []
        registered_artifacts = await runtime.artifacts.store.list_for_run(task_id) if task_id else []
        snapshot_tasks = list(snapshot.get("arguments", {}).get("tasks", ()))
        keys = [str(item.get("key", "")) for item in snapshot_tasks]
        for key in keys:
            matching = [item for item in task_rows if str(item.get("task", "")) == key]
            task_periods = [str(period) for item in matching for period in item.get("periods", ())] or [str(period) for item in snapshot_tasks if item.get("key") == key for period in (item.get("period") or {}).get("periods", ())]
            if key.startswith("gstr"):
                artifact = get_return_artifact(key)
                label = artifact.display_name if artifact else key
                destination: Destination | None = "downloads"
            else:
                label = key.replace("_", " ").title()
                destination = _destination_for_tool(key)
            direct_artifact_ids: tuple[str, ...] = ()
            if key.startswith("gstr"):
                available_ids: list[str] = []
                for item in registered_artifacts:
                    if str(item.get("artifact_type", "")) != key:
                        continue
                    try:
                        await runtime.artifacts.resolve_registered_file(
                            str(item["artifact_id"]), expected_task_id=task_id,
                        )
                        available_ids.append(str(item["artifact_id"]))
                    except ArtifactAccessError:
                        continue
                direct_artifact_ids = tuple(available_ids)
            rows.append(ScheduleOccurrenceSummaryRow(
                action_key=key,
                action_label=label,
                target_labels=target_labels,
                target_overflow_count=target_overflow,
                period_labels=_compact([_period_label(item) for item in sort_periods_fiscal(task_periods)])[0] if task_periods else (),
                period_overflow_count=_compact([_period_label(item) for item in sort_periods_fiscal(task_periods)])[1] if task_periods else 0,
                status=_row_status(matching, overall_status),
                destination=destination,
                direct_artifact_id=direct_artifact_ids[0] if len(direct_artifact_ids) == 1 else None,
                direct_artifact_ids=direct_artifact_ids,
                can_retry=False,
            ))
    elif tool_name == "fetch_returns":
        resolved_client_ids = {str(item.get("client_id", "")) for item in items if item.get("client_id")}
        if not resolved_client_ids and task_id:
            resolved_client_ids = {
                str(item.get("client_id", ""))
                for item in await runtime.store.list_task_targets(task_id)
                if item.get("client_id")
            }
        registered_artifacts = await runtime.artifacts.store.list_for_run(task_id) if task_id else []
        direct_artifact = registered_artifacts[0] if (
            len(resolved_client_ids) == 1
            and len(registered_artifacts) == 1
            and str(registered_artifacts[0].get("client_id", "")) in resolved_client_ids
        ) else None
        direct_artifact_id = ""
        if direct_artifact is not None:
            try:
                await runtime.artifacts.resolve_registered_file(
                    str(direct_artifact["artifact_id"]), expected_task_id=task_id,
                )
                direct_artifact_id = str(direct_artifact["artifact_id"])
            except ArtifactAccessError:
                pass
        for artifact_key in artifact_keys or ["gstr2b_json"]:
            matching = [item for item in items if str(item.get("artifact", "")) == artifact_key]
            artifact = get_return_artifact(artifact_key)
            action_label = artifact.display_name if artifact else artifact_key
            row_status = _row_status(matching, task_status)
            row_direct_artifact_id = (
                direct_artifact_id
                if direct_artifact_id
                and str(direct_artifact.get("artifact_type", "")) == artifact_key
                and row_status == "completed"
                else None
            )
            rows.append(ScheduleOccurrenceSummaryRow(
                action_key=artifact_key,
                action_label=action_label,
                target_labels=target_labels,
                target_overflow_count=target_overflow,
                period_labels=period_labels,
                period_overflow_count=period_overflow,
                status=row_status,
                destination="downloads",
                direct_artifact_id=row_direct_artifact_id,
                can_retry=any(int(item.get("retryable", 0)) == 1 for item in matching if str(item.get("status")) == "failed"),
            ))
    else:
        title = tool_name.replace("_", " ").strip().title() or "Scheduled action"
        rows.append(ScheduleOccurrenceSummaryRow(
            action_key=tool_name or "scheduled_action",
            action_label=title,
            target_labels=target_labels,
            target_overflow_count=target_overflow,
            period_labels=period_labels,
                period_overflow_count=period_overflow,
                status=_row_status(items, task_status),
                destination=_destination_for_tool(tool_name),
                can_retry=False,
        ))

    if overall_status != "running" and any(row.status == "failed" for row in rows):
        overall_status = "partial" if any(row.status == "completed" for row in rows) else "failed"

    progress = None
    if run is not None:
        all_client_ids = {str(item.get("client_id", "")) for item in items if item.get("client_id")}
        if not all_client_ids:
            all_client_ids = {str(item.get("client_id", "")) for item in await runtime.store.list_task_targets(task_id) if item.get("client_id")}
        complete_client_ids = set()
        if tool_name == "task_scheduled_tasks":
            task_rows = [item for item in result.get("tasks", ()) if isinstance(item, Mapping)]
            if not all_client_ids:
                all_client_ids = {str(item.get("client_id", "")) for item in task_rows if item.get("client_id")}
            expected_keys = {str(item.get("key", "")) for item in snapshot.get("arguments", {}).get("tasks", ()) if str(item.get("key", ""))}
            if not expected_keys:
                expected_keys = {str(item.get("task", "")) for item in task_rows if str(item.get("task", ""))}
            for client_id in all_client_ids:
                client_rows = [item for item in task_rows if str(item.get("client_id", "")) == client_id]
                if expected_keys and all(
                    any(
                        str(item.get("task", "")) == key
                        and str(item.get("status", "")) in {"succeeded", "skipped_existing"}
                        for item in client_rows
                    )
                    for key in expected_keys
                ):
                    complete_client_ids.add(client_id)
        else:
            for client_id in all_client_ids:
                client_items = [item for item in items if str(item.get("client_id", "")) == client_id]
                if client_items and all(str(item.get("status", "")) in {"succeeded", "skipped_existing", "unavailable", "failed", "cancelled"} for item in client_items):
                    complete_client_ids.add(client_id)
        if all_client_ids:
            progress = {"completed": len(complete_client_ids), "total": len(all_client_ids)}

    can_run_now = bool(await runtime.schedules.store.has_grant(schedule_id, schedule.revision))
    clients, client_progress = await build_client_summaries(
        runtime, task_id=task_id, run=run, snapshot=snapshot, items=items,
        rows=rows, tool_name=tool_name,
    )
    overall_status = client_summary_status(clients, overall_status)
    return ScheduleOccurrenceSummary(
        schedule_id=schedule_id,
        occurrence_id=occurrence_id,
        schedule_name=schedule.name,
        fired_at=str(occurrence.get("fire_time_utc", "")),
        status=overall_status,
        progress=progress,
        rows=tuple(rows),
        can_run_now=can_run_now,
        message="Schedule preparation failed. Review the schedule before using Run now." if not task_id and occurrence.get("resolution_note") == "Preparation failed" else "",
        clients=clients,
        client_progress=client_progress,
    )
