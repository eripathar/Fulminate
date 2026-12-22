from __future__ import annotations
import sqlite3
from datetime import date, datetime, timezone
from typing import Any
from zoneinfo import ZoneInfo
from Application.tool_runtime.contracts import DispatchReceipt, SubmissionAuthority, ToolCallProposal
from Application.tool_runtime.schemas import ClientTarget, PeriodSelection, ScheduledTaskInput
from Application.tool_runtime.period_resolution import resolve_periods
from Application.tool_runtime.schedule_execution import SCHEDULING_UNAVAILABLE_MESSAGE, MAINTENANCE_UNAVAILABLE_MESSAGE
from Application.tool_runtime.principal_access import human_principal
from Application.tool_runtime.schedule_access import OWNER_ACCESS_MESSAGE, OWNER_REQUIRED_MESSAGE

class ScheduleDispatchMixin:
    async def fire(
        self, schedule_id: str, revision: int, fire_time: datetime, *, occurrence_kind: str = "cron"
    ) -> DispatchReceipt:
        if not self.scheduling_available or not self.maintenance_healthy:
            message = self.scheduling_unavailable_reason or (MAINTENANCE_UNAVAILABLE_MESSAGE if not self.maintenance_healthy else SCHEDULING_UNAVAILABLE_MESSAGE)
            return DispatchReceipt(task_id="", status="cancelled", message=message)
        if not self._restoration_complete:
            return DispatchReceipt(task_id="", status="cancelled", message="Schedule restoration is still in progress.")
        schedule = await self._required(schedule_id)
        standing = await self.store.has_standing_grant(schedule_id, revision)
        if not standing or schedule.revision != revision or (occurrence_kind == "cron" and not schedule.enabled):
            if not standing and schedule.revision == revision and schedule.enabled:
                await self.store.pause_after_startup_failure(schedule_id, "Schedule paused because its authorization changed. Review and authorize it again.")
                await self.timer.remove(schedule_id)
                self._publish_change()
            return DispatchReceipt(task_id="", status="cancelled", message="Schedule revision is not authorized.")
        if not schedule.owner_id:
            # L16: schedules saved before owners existed stay paused until an Admin re-saves them.
            await self.store.pause_after_startup_failure(schedule_id, OWNER_REQUIRED_MESSAGE)
            await self.timer.remove(schedule_id)
            self._publish_change()
            return DispatchReceipt(task_id="", status="cancelled", message=OWNER_REQUIRED_MESSAGE)
        fire_token = fire_time.astimezone(timezone.utc).isoformat(timespec="seconds")
        try:
            period = PeriodSelection.model_validate(schedule.period)
            period_probe = ToolCallProposal.create(
                tool_name=schedule.tool_ref.rsplit("@", 1)[0], source="schedule", arguments={}
            )
            periods = resolve_periods(period, period_probe, now=fire_time, timezone_name=schedule.timezone)
            target, resolution_note = await self._freeze_target(ClientTarget.model_validate(schedule.target))
            owner_ok = await self.owner_may_run(schedule, target.client_ids)
            arguments = dict(schedule.arguments)
            arguments["target"] = target.model_dump(mode="json")
            arguments["period"] = {"policy": "explicit", "periods": list(periods)}
            arguments["target_resolution_note"] = resolution_note
            if schedule.tool_ref.startswith("task_scheduled_tasks@"):
                resolved_tasks: list[dict[str, Any]] = []
                all_periods: list[str] = []
                for raw_task in arguments.get("tasks", []):
                    task = ScheduledTaskInput.model_validate(raw_task)
                    value = task.model_dump(mode="json", exclude_none=True)
                    if task.period is not None:
                        if task.period.policy == "from_month_to_run_date":
                            start_period = task.period.periods[0]
                            start_date = date(int(start_period[2:]), int(start_period[:2]), 1)
                            run_date = fire_time.astimezone(ZoneInfo(schedule.timezone)).date()
                            if start_date > run_date:
                                raise ValueError("The proceeding start month is after this schedule run.")
                            task_periods = (start_period,)
                            value["period"] = {"policy": "explicit", "periods": list(task_periods)}
                            value["date_range"] = {"start_date": start_date.isoformat(), "end_date": run_date.isoformat()}
                        else:
                            child_probe = ToolCallProposal.create(
                                tool_name=self._child_tool_name(task.key), source="schedule", arguments={}
                            )
                            task_periods = resolve_periods(
                                task.period, child_probe, now=fire_time, timezone_name=schedule.timezone,
                            )
                            value["period"] = {"policy": "explicit", "periods": list(task_periods)}
                        all_periods.extend(task_periods)
                    resolved_tasks.append(value)
                arguments["tasks"] = resolved_tasks
                periods = tuple(dict.fromkeys(all_periods))
            snapshot = {
                "tool_ref": schedule.tool_ref,
                "arguments": arguments,
                # Keep the small, user-facing description with the occurrence.  The
                # execution snapshot remains authoritative for dispatch; this data
                # is only used to render historic schedule summaries safely.
                "presentation": await self._occurrence_presentation(
                    schedule, periods=periods, arguments=arguments
                ),
            }
        except Exception:
            failed = await self.store.reserve_occurrence(
                schedule, fire_token, occurrence_kind=occurrence_kind,
                periods=locals().get("periods", ()), snapshot={}, resolution_note="Preparation failed",
            )
            if not failed.get("existing"):
                await self.store.complete_occurrence(str(failed["occurrence_id"]), "", "failed")
                await self.store.create_event(schedule, event_type="startup_recovery_failed", fire_time_utc=fire_token,
                    due_at=fire_token, payload={"reason": "Schedule preparation failed. Review this occurrence before running again."})
                self._publish_change()
            return DispatchReceipt(task_id="", status="failed", message="Schedule preparation failed.")
        if not owner_ok:
            skipped = await self.store.reserve_occurrence(
                schedule, fire_token, occurrence_kind=occurrence_kind,
                periods=periods, snapshot={}, resolution_note=OWNER_ACCESS_MESSAGE,
            )
            if not skipped.get("existing"):
                await self.store.complete_occurrence(str(skipped["occurrence_id"]), "", "skipped")
                await self.store.create_event(schedule, event_type="startup_recovery_failed", fire_time_utc=fire_token,
                    due_at=fire_token, payload={"reason": OWNER_ACCESS_MESSAGE})
                self._publish_change()
            return DispatchReceipt(task_id="", status="cancelled", message=OWNER_ACCESS_MESSAGE)
        occurrence = await self.store.reserve_occurrence(
            schedule,
            fire_token,
            occurrence_kind=occurrence_kind,
            periods=periods,
            snapshot=snapshot,
            resolution_note=resolution_note,
        )
        if occurrence.get("existing"):
            same_fire = str(occurrence.get("fire_time_utc", "")) == fire_token
            return DispatchReceipt(
                task_id=str(occurrence.get("task_id", "")),
                status="completed" if same_fire and occurrence_kind == "cron" else self._receipt_status(str(occurrence.get("status", "reserved"))),
                message="Matching pending schedule occurrence already exists.",
            )
        occurrence_id = str(occurrence["occurrence_id"])
        active_run = await self.store.active_run(schedule.schedule_id, before_occurrence=occurrence_id)
        if active_run:
            await self.store.set_occurrence_status(occurrence_id, "conflict_waiting")
            created = await self.store.create_event(
                schedule,
                event_type="conflict",
                fire_time_utc=fire_token,
                due_at=fire_token,
                payload={
                    "task_label": self._schedule_label(schedule.arguments),
                    "occurrence_id": occurrence_id,
                    "blocking_task_id": active_run,
                },
            )
            if created:
                self._publish_change()
            return DispatchReceipt(task_id=active_run, status="working", message="This schedule is still running. The next scheduled run is ready.")
        proposal = ToolCallProposal.create(
            tool_name=schedule.tool_ref.rsplit("@", 1)[0],
            tool_version=int(schedule.tool_ref.rsplit("@", 1)[1]),
            source="schedule",
            source_request_id=f"{schedule.schedule_id}:{schedule.revision}:{fire_token}",
            arguments=arguments,
        )
        try:
            receipt = await self.runtime.submit(
                proposal,
                authority=SubmissionAuthority(
                    source="schedule",
                    approval_mode="auto",
                    model_profile="schedule",
                    principal_id=human_principal(schedule.owner_id),
                    schedule_grant=True,
                    standing_schedule_grant=occurrence_kind == "cron",
                    approval_expires_at=(
                        self._next_fire(schedule, fire_time).isoformat(timespec="seconds")
                        if occurrence_kind == "cron"
                        else ""
                    ),
                ),
            )
        except BaseException:
            # Cancellation is also an interrupted submission. Reconcile using
            # durable task/queue state; never turn an unknown outcome into a retry.
            try:
                await self.store.reconcile_submission(occurrence_id)
            except sqlite3.Error:
                await self._mark_unavailable()
            self._publish_change()
            raise
        await self.store.complete_occurrence(occurrence_id, receipt.task_id, receipt.status)
        if receipt.approval_status == "pending":
            await self.store.create_event(
                schedule,
                event_type="approval_required",
                fire_time_utc=fire_token,
                due_at=fire_token,
                payload={"task_label": self._schedule_label(schedule.arguments), "task_id": receipt.task_id},
            )
        return receipt


    async def _timer_fire(self, schedule_id: str, revision: int, fire_time: datetime) -> None:
        if not self.scheduling_available or not self._restoration_complete:
            return
        try:
            if not self.maintenance_healthy:
                schedule = await self.store.get(schedule_id)
                if schedule and schedule.revision == revision and schedule.enabled:
                    token = fire_time.astimezone(timezone.utc).isoformat(timespec="seconds")
                    occurrence = await self.store.reserve_occurrence(schedule, token, occurrence_kind="cron", periods=(), snapshot={}, resolution_note=MAINTENANCE_UNAVAILABLE_MESSAGE)
                    if not occurrence.get("existing"):
                        await self.store.complete_occurrence(str(occurrence["occurrence_id"]), "", "failed")
                        await self.store.create_event(schedule, event_type="startup_recovery_failed", fire_time_utc=token, due_at=token, payload={"reason": MAINTENANCE_UNAVAILABLE_MESSAGE})
                return
            await self.fire(schedule_id, revision, fire_time)
        finally:
            schedule = await self.store.get(schedule_id)
            if schedule and schedule.revision == revision and schedule.trigger_kind == "date":
                await self.store.retire_one_time(schedule_id, revision)
                self._publish_change()

