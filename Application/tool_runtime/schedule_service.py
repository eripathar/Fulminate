from __future__ import annotations
import asyncio
from datetime import datetime, timezone
from typing import Any

from zoneinfo import ZoneInfo
from Application.tool_runtime.contracts import DispatchReceipt
from Application.tool_runtime.schedule_records import ScheduleRecord
from Application.tool_runtime.schedule_store import ScheduleStore
from Application.tool_runtime.schemas import (
    ClientTarget,
    ScheduleAuthorizeInput,
    ScheduleCreateInput,
    ScheduleConflictInput,
    ScheduleDeleteInput,
    ScheduleOccurrenceRetryInput,
    ScheduleUpdateInput,
)
from Application.tool_runtime.timer_adapter import APSchedulerTimerAdapter
from Application.tool_runtime.schedule_execution import ScheduleExecutionMixin
from Application.tool_runtime.schedule_authorization import standing_fingerprint, schedule_tool_safety
from Application.tool_runtime.schedule_dispatch import ScheduleDispatchMixin
from Application.tool_runtime.schedule_validation import ScheduleValidationMixin
from Application.tool_runtime.schedule_access import OWNER_REQUIRED_MESSAGE

class ScheduleService(ScheduleDispatchMixin, ScheduleValidationMixin, ScheduleExecutionMixin):
    def __init__(self, runtime) -> None:
        self.runtime = runtime
        self.store = ScheduleStore(runtime.store, runtime.registry, runtime.clients)
        self.timer = APSchedulerTimerAdapter(self._timer_fire)
        self._maintenance_task: asyncio.Task | None = None
        self.scheduling_available = True
        self.scheduling_unavailable_reason = ""
        self._restoration_complete = False
        self.maintenance_healthy = True
        self._pending_recovery_cleanup: dict[str, tuple[dict[str, Any], bool]] = {}
        self.timer.on_identity_failure = self._timer_identity_failed
    async def initialize(self) -> None:
        await self.initialize_schedule_recovery()
        if self._restoration_complete:
            self.runtime.dispatcher.notify()
    async def close(self) -> None:
        if self._maintenance_task is not None:
            self._maintenance_task.cancel()
            await asyncio.gather(self._maintenance_task, return_exceptions=True)
        await self.timer.close()
    def _validate_definition(self, tool_name: str, version: int = 1):
        definition = self.runtime.registry.resolve(tool_name, version)
        if definition is None or not definition.is_advertised:
            raise ValueError("Unknown or unavailable scheduled tool.")
        if "schedule" not in definition.allowed_sources:
            raise ValueError("This tool cannot be scheduled.")
        if not set(definition.required_modules).issubset(self.runtime.resolver.available_modules):
            raise ValueError("A required optional module is unavailable.")
        return definition
    async def create(self, request: ScheduleCreateInput, *, owner_id: str = "") -> ScheduleRecord:
        self.ensure_available()
        definition = self._validate_definition(request.tool_name)
        await self._validate_schedule_target(request.target)
        self._validate_schedule_arguments(definition, request.target, request.period, request.arguments)
        ZoneInfo(request.timezone)
        if request.period.policy == "topbar_snapshot":
            raise ValueError("Schedules cannot use topbar periods.")
        if request.target.kind == "current_client":
            raise ValueError("Schedules require a concrete client or named segment.")
        run_at = ""
        cron = request.cron.strip()
        if request.trigger_kind == "date":
            if request.run_at is None or request.run_at.tzinfo is None:
                raise ValueError("Choose a future date and time in Asia/Kolkata.")
            run_at_value = request.run_at.astimezone(timezone.utc)
            if run_at_value <= datetime.now(timezone.utc):
                raise ValueError("Choose a future date and time in Asia/Kolkata.")
            run_at = run_at_value.isoformat(timespec="seconds")
            cron = ""
        elif request.trigger_kind == "cron":
            self._validate_cron(cron, request.timezone)
        else:
            cron = ""
        if request.trigger_kind != "manual":
            APSchedulerTimerAdapter.trigger(
                ScheduleRecord(
                    schedule_id="sch_" + "0" * 32,
                    name=request.name,
                    tool_ref=str(definition.ref),
                    target=request.target.model_dump(mode="json"),
                    period=request.period.model_dump(mode="json"),
                    arguments=request.arguments,
                    cron=cron,
                    trigger_kind=request.trigger_kind,
                    run_at=run_at,
                    timezone=request.timezone,
                    misfire_policy=request.misfire_policy,
                    revision=1,
                    enabled=False,
                    reminder_enabled=request.reminder_enabled,
                    reminder_minutes=request.reminder_minutes,
                    created_at="",
                    updated_at="",
                )
            )
        schedule = await self.store.create(
            {
                "name": request.name,
                "tool_ref": str(definition.ref),
                "target": request.target.model_dump(mode="json"),
                "period": request.period.model_dump(mode="json"),
                "arguments": request.arguments,
                "cron": cron,
                "trigger_kind": request.trigger_kind,
                "run_at": run_at,
                "timezone": request.timezone,
                "misfire_policy": request.misfire_policy,
                "reminder_enabled": request.reminder_enabled,
                "reminder_minutes": request.reminder_minutes,
                "owner_id": owner_id,
            }
        )
        self._publish_change()
        return schedule
    async def update(self, request: ScheduleUpdateInput, *, owner_id: str = "") -> ScheduleRecord:
        self.ensure_available()
        if request.timezone:
            ZoneInfo(request.timezone)
        current = await self._required(request.schedule_id)
        tool_name, version = current.tool_ref.rsplit("@", 1)
        if request.target is not None or request.arguments is not None:
            definition = self._validate_definition(tool_name, int(version))
            proposed_target = request.target or ClientTarget.model_validate(current.target)
            proposed_arguments = request.arguments if request.arguments is not None else current.arguments
            await self._validate_schedule_target(proposed_target)
            self._validate_schedule_arguments(
                definition,
                proposed_target.model_dump(mode="json"),
                current.period,
                proposed_arguments,
            )
        trigger_changed = bool({"cron", "trigger_kind", "run_at"} & request.model_fields_set)
        values = request.model_dump(exclude={"schedule_id", "expected_revision"}, exclude_none=True)
        if trigger_changed:
            trigger_kind = request.trigger_kind or current.trigger_kind
            if trigger_kind == "date":
                if request.run_at is None or request.run_at.tzinfo is None:
                    raise ValueError("Choose a future date and time in Asia/Kolkata.")
                run_at = request.run_at.astimezone(timezone.utc)
                if run_at <= datetime.now(timezone.utc):
                    raise ValueError("Choose a future date and time in Asia/Kolkata.")
                values.update({"trigger_kind": "date", "cron": "", "run_at": run_at.isoformat(timespec="seconds")})
            elif trigger_kind == "cron":
                cron = request.cron if request.cron is not None else current.cron
                self._validate_cron(cron, request.timezone or current.timezone)
                values.update({"trigger_kind": "cron", "cron": cron, "run_at": ""})
            else:
                values.update({"trigger_kind": "manual", "cron": "", "run_at": ""})
        schedule = await self.store.update(
            request.schedule_id,
            request.expected_revision,
            values,
            claim_owner=owner_id,
        )
        if schedule is None:
            raise ValueError("Schedule was not found.")
        if schedule.enabled and schedule.trigger_kind != "manual":
            await self.timer.upsert(schedule)
        else:
            await self.timer.remove(schedule.schedule_id)
        self._publish_change()
        return schedule
    async def delete(self, request: ScheduleDeleteInput) -> ScheduleRecord:
        self.ensure_available()
        schedule = await self.store.delete(request.schedule_id, request.expected_revision)
        if schedule is None:
            raise ValueError("Schedule was not found.")
        await self.timer.remove(schedule.schedule_id)
        self._publish_change()
        return schedule
    async def authorize(self, request: ScheduleAuthorizeInput) -> str:
        self.ensure_available()
        schedule = await self._required(request.schedule_id)
        if schedule.revision != request.expected_revision:
            raise ValueError("Schedule revision changed. Reload and try again.")
        target = ClientTarget.model_validate(schedule.target)
        tool_name, version = schedule.tool_ref.rsplit("@", 1)
        definition = self._validate_definition(tool_name, int(version))
        resolved_members = await self._validate_schedule_target(target, dynamic=request.dynamic_segment_membership)
        self._validate_schedule_arguments(definition, schedule.target, schedule.period, schedule.arguments)
        has_dynamic_segments = target.kind == "segment" or (
            target.kind == "selection" and bool(target.segment_ids)
        )
        if request.dynamic_segment_membership:
            if definition.ref.name not in {"fetch_returns", "task_scheduled_tasks"} or not has_dynamic_segments:
                raise ValueError("Dynamic membership requires a selected segment on an eligible schedule.")
            member_ids: tuple[str, ...] = ()
        elif has_dynamic_segments:
            raise ValueError("Named-segment schedules must use dynamic authorization.")
        else:
            member_ids = resolved_members
        fingerprint = standing_fingerprint(schedule, self.runtime.registry, member_ids, request.dynamic_segment_membership)
        grant = await self.store.grant(schedule, fingerprint, request.dynamic_segment_membership)
        self._publish_change()
        return grant
    async def enable(self, schedule_id: str) -> ScheduleRecord:
        self.ensure_available()
        schedule = await self._required(schedule_id)
        if not schedule.owner_id:
            raise ValueError(OWNER_REQUIRED_MESSAGE)
        if schedule.trigger_kind == "date" and datetime.fromisoformat(schedule.run_at) <= datetime.now(timezone.utc):
            raise ValueError("This one-time schedule has already passed.")
        if not await self.store.has_standing_grant(schedule_id, schedule.revision):
            raise ValueError("Authorize this schedule revision before enabling it.")
        enabled = await self.store.set_enabled(schedule_id, True)
        if enabled.trigger_kind != "manual":
            await self.timer.upsert(enabled)
        self._publish_change()
        return enabled
    async def disable(self, schedule_id: str) -> ScheduleRecord:
        self.ensure_safety_controls_available()
        schedule = await self.store.set_enabled(schedule_id, False)
        if schedule is None:
            raise ValueError("Schedule was not found.")
        await self.timer.remove(schedule_id)
        self._publish_change()
        return schedule
    async def revoke(self, schedule_id: str) -> None:
        self.ensure_safety_controls_available()
        await self.store.revoke(schedule_id)
        await self.disable(schedule_id)
    async def run_now(self, schedule_id: str) -> DispatchReceipt:
        self.ensure_available()
        schedule = await self._required(schedule_id)
        if not schedule.owner_id:
            raise ValueError(OWNER_REQUIRED_MESSAGE)
        if not await self.store.has_grant(schedule_id, schedule.revision):
            raise ValueError("Authorize this schedule revision before running it.")
        return await self.fire(schedule_id, schedule.revision, datetime.now(timezone.utc), occurrence_kind="manual")

    async def resolve_conflict(self, request: ScheduleConflictInput) -> DispatchReceipt:
        if request.action in {"skip", "stop_and_review"}:
            self.ensure_safety_controls_available()
        else:
            self.ensure_available()
        return await super().resolve_conflict(request)

    async def retry_occurrence(self, request: ScheduleOccurrenceRetryInput) -> DispatchReceipt:
        self.ensure_available()
        """Queue only retryable failed items belonging to this occurrence."""
        schedule = await self._required(request.schedule_id)
        occurrence = await self.store.occurrence(request.occurrence_id)
        if occurrence is None or str(occurrence.get("schedule_id", "")) != schedule.schedule_id:
            raise ValueError("The schedule occurrence was not found for this schedule.")
        task_id = str(occurrence.get("task_id", ""))
        if not task_id:
            raise ValueError("This occurrence has no dispatched run to retry.")
        if not await self.store.has_grant(schedule.schedule_id, int(occurrence.get("revision", 0))):
            raise ValueError("This schedule occurrence is no longer authorized for retry.")
        run = await self.runtime.store.get_task(task_id)
        if run is None or run.source != "schedule":
            raise ValueError("The schedule occurrence run is unavailable for retry.")
        items = await self.runtime.dispatcher.items.list(task_id)
        eligible = tuple(
            str(item["item_id"])
            for item in items
            if str(item.get("status", "")) == "failed"
            and int(item.get("retryable", 0)) == 1
            and str(item.get("error_code", "")) != "portal_identity_mismatch"
        )
        if not eligible:
            raise ValueError("No failed items from this occurrence can be retried.")
        result = await self.runtime.dispatcher.retry_items(task_id, eligible)
        if result.status != "succeeded":
            raise ValueError(result.message or "The failed schedule items could not be queued for retry.")
        return DispatchReceipt(task_id=task_id, status="working", message=result.message)
    async def _timer_identity_failed(self, schedule_id: str, revision: int) -> None:
        schedule = await self.store.get(schedule_id)
        if schedule and schedule.revision == revision:
            await self.store.pause_after_startup_failure(schedule_id, "Schedule paused because its intended run time was unavailable. Review before enabling.")
            await self.timer.remove(schedule_id)
            self._publish_change()

    async def _required(self, schedule_id: str) -> ScheduleRecord:
        schedule = await self.store.get(schedule_id)
        if schedule is None:
            raise ValueError("Schedule was not found.")
        return schedule

    async def _occurrence_presentation(
        self,
        schedule: ScheduleRecord,
        *,
        periods: tuple[str, ...],
        arguments: dict[str, Any],
    ) -> dict[str, Any]:
        """Return non-sensitive display data frozen with a schedule occurrence."""
        target = ClientTarget.model_validate(schedule.target)
        labels: list[str] = []
        if target.kind == "segment":
            labels = [target.value.strip()] if target.value.strip() else []
        elif target.kind in {"client", "target"}:
            try:
                client = await self.runtime.clients.resolve_exact(target.value)
                labels = [client.name or client.username or target.value.strip()]
            except Exception:
                labels = [target.value.strip()] if target.value.strip() else []
        elif target.kind == "selection":
            for client_id in target.client_ids:
                try:
                    client = await self.runtime.clients.by_id(client_id)
                    labels.append(client.name or client.username or "Saved client")
                except Exception:
                    labels.append("Saved client")
            try:
                segment_names = {
                    str(item.get("segment_id")): str(item.get("segment", ""))
                    for item in await self.runtime.clients.segment_summaries()
                }
            except Exception:
                segment_names = {}
            labels.extend(
                segment_names[segment_id]
                for segment_id in target.segment_ids
                if segment_names.get(segment_id)
            )
        return {
            "target_labels": tuple(dict.fromkeys(label for label in labels if label)),
            "periods": tuple(periods),
            "artifact_keys": tuple(
                str(item.get("key")) for item in arguments.get("tasks", ()) if str(item.get("key", "")).startswith("gstr")
            ) or tuple(str(item) for item in arguments.get("artifacts", ("gstr2b_json",))),
            "task_keys": tuple(str(item.get("key")) for item in arguments.get("tasks", ())),
        }
    def _schedule_safety(self, definition, arguments: dict[str, Any]):
        return schedule_tool_safety(self.runtime.registry, definition, arguments)

    @staticmethod
    def _child_tool_name(key: str) -> str:
        return key if key in {"fetch_notices", "fetch_appeals", "fetch_drc03s"} else "fetch_returns"

    @staticmethod
    def _schedule_label(arguments: dict[str, Any]) -> str:
        tasks = list(arguments.get("tasks", ()))
        return "GST scheduled tasks" if len(tasks) != 1 else str(tasks[0].get("key", "GST scheduled task")).replace("_", " ").title()
    @staticmethod
    def _publish_change() -> None:
        from Application.sidecar.change_stream import change_stream
        change_stream.publish()
