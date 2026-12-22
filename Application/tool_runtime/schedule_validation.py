from __future__ import annotations
import asyncio
from datetime import date, datetime, timedelta
from typing import Any
from zoneinfo import ZoneInfo
from pydantic import ValidationError
from Application.tool_runtime.schemas import ClientTarget, ScheduledTaskInput

class ScheduleValidationMixin:
    async def _validate_schedule_target(self, target: ClientTarget, *, dynamic: bool = False) -> tuple[str, ...]:
        """Require durable schedule targets to refer to saved directory records."""
        if target.kind == "selection":
            try:
                members = () if dynamic else await self.runtime.clients.resolve_members(target)
                # This call distinguishes a missing segment from an existing empty one.
                if dynamic:
                    segments = {str(item.get("segment_id")) for item in await self.runtime.clients.segment_summaries()}
                    if not set(target.segment_ids).issubset(segments):
                        raise ValueError("Saved segment was not found.")
                else:
                    await asyncio.gather(*(self.runtime.clients.segment_members_by_id(value) for value in target.segment_ids))
            except Exception as exc:
                raise ValueError("Choose saved clients and segments for this schedule.") from exc
            return members
        if target.kind == "segment":
            # Named legacy segments need a catalog lookup because segment_members()
            # intentionally rejects empty segments.
            segments = await self.runtime.clients.segment_summaries()
            if not any(str(item.get("segment", "")) == target.value for item in segments):
                raise ValueError("Choose a saved segment for this schedule.")
            return ()
        if target.kind in {"client", "target"}:
            try:
                members = await self.runtime.clients.resolve_members(target)
            except Exception as exc:
                raise ValueError("Choose a saved client for this schedule.") from exc
            return members
        raise ValueError("Schedules require a concrete saved client or segment.")


    def _validate_schedule_arguments(self, definition, target: Any, period: Any, arguments: dict[str, Any]) -> None:
        if {"target", "period"} & set(arguments):
            raise ValueError("Schedule arguments cannot replace the saved target or period.")
        raw_arguments = {**arguments, "target": target, "period": period}
        try:
            definition.input_model.model_validate(raw_arguments)
        except ValidationError as exc:
            raise ValueError("The schedule arguments are not valid for this task.") from exc
        if definition.ref.name == "fetch_returns":
            from Application.tool_runtime.artifacts import GST_RETURN_ARTIFACT_KEYS
            if not set(arguments.get("artifacts", ("gstr2b_json",))).issubset(GST_RETURN_ARTIFACT_KEYS):
                raise ValueError("Schedule download includes an unknown return artifact.")
        if definition.ref.name == "task_scheduled_tasks":
            for raw_task in arguments.get("tasks", ()):
                task = ScheduledTaskInput.model_validate(raw_task)
                if task.date_range is not None:
                    raise ValueError("Proceeding date ranges are resolved only when the schedule runs.")
                child = self.runtime.registry.resolve(self._child_tool_name(task.key))
                if child is None or "schedule" not in child.allowed_sources:
                    raise ValueError("A selected scheduled task is unavailable.")
                if not set(child.required_modules).issubset(self.runtime.resolver.available_modules):
                    raise ValueError("A selected scheduled task requires an unavailable module.")
                if task.period and task.period.policy == "from_month_to_run_date":
                    start_period = task.period.periods[0]
                    start_date = date(int(start_period[2:]), int(start_period[:2]), 1)
                    if start_date > datetime.now(ZoneInfo("Asia/Kolkata")).date():
                        raise ValueError("Choose a start month that is not in the future for Appeals or DRC-03s.")


    @staticmethod
    def _validate_cron(cron: str, timezone_name: str) -> None:
        from apscheduler.triggers.cron import CronTrigger

        fields = cron.split()
        if len(fields) != 5:
            raise ValueError("Custom schedules use five cron fields.")
        weekday = fields[4].lower()
        if weekday != "*" and any(character.isdigit() for character in weekday):
            raise ValueError("Use named weekdays (mon through sun) in Custom schedules.")
        trigger = CronTrigger.from_crontab(cron, timezone=ZoneInfo(timezone_name))
        now = datetime.now(ZoneInfo(timezone_name))
        first = trigger.get_next_fire_time(None, now)
        if first is None:
            raise ValueError("This cron expression has no future run time.")
        second = trigger.get_next_fire_time(first, first + timedelta(microseconds=1))
        if second is not None and second - first < timedelta(minutes=15):
            raise ValueError("Custom schedules must run at least 15 minutes apart.")

