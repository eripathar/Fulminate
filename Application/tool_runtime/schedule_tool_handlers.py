from __future__ import annotations

from Application.tool_runtime.handler_result import HandlerResult
from Application.tool_runtime.schedule_access import (
    require_run_clients, require_schedule_control, schedule_visible,
)


class ScheduleToolHandlers:
    async def _controlled(self, kwargs, schedule_id: str):
        """E9: load the stored schedule and check L4 + L11 before acting (human callers)."""
        access = await self._caller_access(kwargs)
        if access is not None:
            schedule = await self._schedules().store.get(str(schedule_id or ""))
            await require_schedule_control(access, schedule, self.clients)
        return access

    async def create_schedule(self, call, **_kwargs) -> HandlerResult:
        from Application.tool_runtime.schemas import ScheduleCreateInput
        access = await self._caller_access(_kwargs)
        record = await self._schedules().create(
            ScheduleCreateInput.model_validate(dict(call.arguments)),
            owner_id=access.user_id if access is not None else "",
        )
        return HandlerResult("succeeded", "Schedule created.", {"schedule": record.model_dump(mode="json")})

    async def update_schedule(self, call, **_kwargs) -> HandlerResult:
        from Application.tool_runtime.schemas import ScheduleUpdateInput
        request = ScheduleUpdateInput.model_validate(dict(call.arguments))
        access = await self._controlled(_kwargs, request.schedule_id)
        record = await self._schedules().update(request, owner_id=access.user_id if access is not None else "")
        return HandlerResult("succeeded", "Schedule updated.", {"schedule": record.model_dump(mode="json")})

    async def delete_schedule(self, call, **_kwargs) -> HandlerResult:
        from Application.tool_runtime.schemas import ScheduleDeleteInput
        request = ScheduleDeleteInput.model_validate(dict(call.arguments))
        await self._controlled(_kwargs, request.schedule_id)
        record = await self._schedules().delete(request)
        return HandlerResult("succeeded", "Schedule deleted.", {"schedule": record.model_dump(mode="json")})

    async def authorize_schedule(self, call, **_kwargs) -> HandlerResult:
        from Application.tool_runtime.schemas import ScheduleAuthorizeInput
        request = ScheduleAuthorizeInput.model_validate(dict(call.arguments))
        await self._controlled(_kwargs, request.schedule_id)
        await self._schedules().authorize(request)
        return HandlerResult("succeeded", "Schedule revision authorized.")

    async def revoke_schedule_authorization(self, call, **_kwargs) -> HandlerResult:
        schedule_id = str(call.arguments.get("schedule_id", ""))
        await self._controlled(_kwargs, schedule_id)
        await self._schedules().revoke(schedule_id)
        return HandlerResult("succeeded", "Schedule authorization revoked.")

    async def enable_schedule(self, call, **_kwargs) -> HandlerResult:
        schedule_id = str(call.arguments.get("schedule_id", ""))
        await self._controlled(_kwargs, schedule_id)
        record = await self._schedules().enable(schedule_id)
        return HandlerResult("succeeded", "Schedule enabled.", {"schedule": record.model_dump(mode="json")})

    async def disable_schedule(self, call, **_kwargs) -> HandlerResult:
        schedule_id = str(call.arguments.get("schedule_id", ""))
        await self._controlled(_kwargs, schedule_id)
        record = await self._schedules().disable(schedule_id)
        return HandlerResult("succeeded", "Schedule disabled.", {"schedule": record.model_dump(mode="json")})

    async def run_schedule_now(self, call, **_kwargs) -> HandlerResult:
        schedule_id = str(call.arguments.get("schedule_id", ""))
        await self._controlled(_kwargs, schedule_id)
        receipt = await self._schedules().run_now(schedule_id)
        status = "failed" if receipt.status in {"failed", "cancelled"} else "succeeded"
        return HandlerResult(status, receipt.message, {"dispatch": receipt.model_dump(mode="json")})

    async def retry_schedule_occurrence(self, call, **_kwargs) -> HandlerResult:
        from Application.tool_runtime.schemas import ScheduleOccurrenceRetryInput
        request = ScheduleOccurrenceRetryInput.model_validate(dict(call.arguments))
        access = await self._controlled(_kwargs, request.schedule_id)
        occurrence = await self._schedules().store.occurrence(request.occurrence_id)
        if access is not None and occurrence is not None and str(occurrence.get("schedule_id", "")) == request.schedule_id:
            await require_run_clients(access, self.store, str(occurrence.get("task_id", "")))
        receipt = await self._schedules().retry_occurrence(request)
        return HandlerResult("succeeded", receipt.message, {"dispatch": receipt.model_dump(mode="json")})

    async def get_schedule(self, call, **_kwargs) -> HandlerResult:
        record = await self._schedules().store.get(str(call.arguments.get("schedule_id", "")))
        access = await self._caller_access(_kwargs)
        if record is not None and access is not None and not await schedule_visible(access, record, self.clients):
            record = None
        return HandlerResult("succeeded", result={"schedule": record.model_dump(mode="json") if record else None})

    async def list_schedules(self, _call, **_kwargs) -> HandlerResult:
        records = await self._visible_schedules(_kwargs)
        return HandlerResult("succeeded", result={"schedules": [item.model_dump(mode="json") for item in records]})

    async def list_schedule_occurrences(self, call, **_kwargs) -> HandlerResult:
        schedule_id = str(call.arguments.get("schedule_id", ""))
        access = await self._caller_access(_kwargs)
        if access is not None:
            record = await self._schedules().store.get(schedule_id)
            if record is None or not await schedule_visible(access, record, self.clients):
                return HandlerResult("succeeded", result={"occurrences": []})
        items = await self._schedules().store.occurrences(schedule_id)
        return HandlerResult("succeeded", result={"occurrences": items})

    async def list_schedule_events(self, _call, **_kwargs) -> HandlerResult:
        from Application.tool_runtime.contracts import utc_now
        items = await self._schedules().store.readable_events(utc_now())
        if await self._caller_access(_kwargs) is not None:
            visible = {item.schedule_id for item in await self._visible_schedules(_kwargs)}
            items = [item for item in items if str(item.get("schedule_id", "")) in visible]
        return HandlerResult("succeeded", result={"events": items})

    async def resolve_schedule_conflict(self, call, **_kwargs) -> HandlerResult:
        from Application.tool_runtime.schemas import ScheduleConflictInput
        request = ScheduleConflictInput.model_validate(dict(call.arguments))
        occurrence = await self._schedules().store.occurrence(request.occurrence_id)
        if occurrence is not None:
            schedule_id = str(occurrence.get("schedule_id", ""))
            access = await self._controlled(_kwargs, schedule_id)
            if access is not None and request.action == "stop_and_review":
                # Stopping cancels the earlier run that blocks this occurrence.
                blocker = await self._schedules().store.active_run(schedule_id, before_occurrence=request.occurrence_id)
                await require_run_clients(access, self.store, blocker)
        receipt = await self._schedules().resolve_conflict(request)
        return HandlerResult("succeeded", receipt.message, {"dispatch": receipt.model_dump(mode="json")})

    async def _visible_schedules(self, kwargs):
        """L4 + L11: owner or Admin, and every client of a multi-client schedule granted."""
        records = await self._schedules().store.list()
        access = await self._caller_access(kwargs)
        if access is None:
            return records
        return [item for item in records if await schedule_visible(access, item, self.clients)]
