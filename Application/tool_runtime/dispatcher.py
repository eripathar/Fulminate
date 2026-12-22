from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable
from typing import Protocol

from Application.resource_coordination import ResourceKey, local_resource_coordinator
from Application.tool_runtime.contracts import DispatchReceipt, ResolvedToolCall
from Application.tool_runtime.dispatch_store import DurableDispatchStore, ScheduleAuthorizationUnavailable
from Application.tool_runtime.handler_result import HandlerResult
from Application.tool_runtime.handlers import ToolHandlers
from Application.tool_runtime.portal_coordination import PortalTaskCoordinator
from Application.tool_runtime.task_items import TaskItemStore
from Application.tool_runtime.sqlite_store import ToolRuntimeStore
from Application.tool_runtime.task_completion import aggregate_completion, task_completion

_TERMINAL_TASK_STATUSES = {"completed", "failed", "cancelled"}
_AUTHORIZATION_RETRY_SECONDS = 5


class Dispatcher(Protocol):
    async def submit(self, task_id: str, call: ResolvedToolCall) -> DispatchReceipt: ...
    async def cancel(self, task_id: str) -> bool: ...
    async def wait_for_completion(self, task_id: str, timeout_seconds: float): ...
    async def shutdown(self) -> None: ...


from Application.tool_runtime.return_task_execution import ReturnTaskExecutionMixin


class InProcessDispatcher(ReturnTaskExecutionMixin):
    """Database-authoritative dispatcher with keyed portal execution lanes."""

    def __init__(
        self,
        store: ToolRuntimeStore,
        handlers: ToolHandlers,
        dispatch_store: DurableDispatchStore,
        artifact_registry=None,
    ) -> None:
        self.store = store
        self.handlers = handlers
        self.dispatch_store = dispatch_store
        self.artifact_registry = artifact_registry
        self.items = TaskItemStore(store)
        self.portal = PortalTaskCoordinator(store)
        self._tasks: dict[str, asyncio.Task[None]] = {}
        self._completion_events: dict[str, asyncio.Event] = {}
        self._wake = asyncio.Event()
        self._pump_task: asyncio.Task[None] | None = None

    async def start(self) -> None:
        await self.items.recover_running()
        await self.dispatch_store.recover_startup()
        self._pump_task = asyncio.create_task(self._pump(), name="tool_runtime-dispatch-pump")
        self.notify()

    async def submit(self, task_id: str, call: ResolvedToolCall) -> DispatchReceipt:
        await self.dispatch_store.enqueue(task_id, call)
        held = await self.hold_if_automated(task_id, call)
        if held is not None:
            return held
        self.notify()
        return DispatchReceipt(task_id=task_id, status="working", message="Task queued.")

    async def hold_if_automated(
        self,
        task_id: str,
        call: ResolvedToolCall,
    ) -> DispatchReceipt | None:
        if call.handler_name == "fetch_returns" and call.source in {"ui", "chat"}:
            target = call.targets[0] if len(call.targets) == 1 else None
            blocker = (
                await self.portal.active_schedule_task(target.login_id, target.portal_type)
                if target is not None else ""
            )
            if blocker:
                await self.portal.hold_manual(task_id, blocker)
                return DispatchReceipt(
                    task_id=task_id,
                    status="input_required",
                    message="An automated schedule is using the GST portal.",
                )
        return None

    def notify(self) -> None:
        self._wake.set()

    async def _pump(self) -> None:
        while True:
            await self._wake.wait()
            self._wake.clear()
            try:
                claimed = await self.dispatch_store.claim_next()
            except ScheduleAuthorizationUnavailable:
                # Keep the queue intact and retry without a tight loop.
                await asyncio.sleep(_AUTHORIZATION_RETRY_SECONDS)
                self.notify()
                continue
            if not claimed:
                continue
            task_id, call = claimed
            task = asyncio.create_task(self._execute(task_id, call), name=f"task:{task_id}")
            self._tasks[task_id] = task
            task.add_done_callback(lambda _task, key=task_id: self._task_finished(key))
            self.notify()

    def _task_finished(self, task_id: str) -> None:
        self._tasks.pop(task_id, None)
        event = self._completion_events.pop(task_id, None)
        if event is not None:
            event.set()
        self.notify()

    async def wait_for_completion(self, task_id: str, timeout_seconds: float):
        """Wait for an already-submitted run without polling the database."""
        record = await self.store.get_task(task_id)
        if record is None or record.status in _TERMINAL_TASK_STATUSES:
            return record
        event = self._completion_events.setdefault(task_id, asyncio.Event())
        record = await self.store.get_task(task_id)
        if record is None or record.status in _TERMINAL_TASK_STATUSES:
            self._completion_events.pop(task_id, None)
            return record
        try:
            await asyncio.wait_for(event.wait(), timeout=max(0.0, timeout_seconds))
        except asyncio.TimeoutError:
            pass
        return await self.store.get_task(task_id)

    async def _execute(self, task_id: str, call: ResolvedToolCall) -> None:
        try:
            if call.source == "schedule" and not self.handlers._schedules().scheduling_available:
                await self.store.update_task(task_id, status="failed",
                    status_message=self.handlers._schedules().scheduling_unavailable_reason)
                return
            if call.targets and call.handler_name == "fetch_returns":
                await self._execute_download_items(task_id, call)
            else:
                async def report_progress(message: str) -> None:
                    await self.store.update_task(task_id, status="working", status_message=message)

                result = await self._execute_handler(
                    call, task_id=task_id,
                    client_id=call.targets[0].client_id if call.targets else "",
                    progress_callback=report_progress,
                )
                status, payload = task_completion(result)
                await self.store.update_task(
                    task_id, status=status, status_message=result.message, result=payload
                )
        except asyncio.CancelledError:
            await self.items.cancel_pending(task_id)
            from Application.tool_runtime.processing_tool_handlers import PROCESSING_START_TOOLS
            status, message, counts = (
                ("cancelled", "Processing cancelled.", {}) if call.handler_name in PROCESSING_START_TOOLS
                else await self.items.aggregate(task_id)
            )
            if status == "running":
                status, message = "cancelled", "Task cancelled."
            canonical, payload = aggregate_completion(status, counts)
            await self.store.update_task(
                task_id, status=canonical, status_message=message, result=payload,
            )
            raise
        except Exception as exc:
            await self.store.update_task(
                task_id, status="failed", status_message="Tool execution failed.",
                error={"code": "execution_failed", "message": str(exc)[:500]},
            )
        finally:
            resumed = await self.portal.resume_blocker(task_id)
            if resumed:
                self.notify()

    async def cancel(self, task_id: str) -> bool:
        task = self._tasks.get(task_id)
        if task is None or task.done():
            cancelled = await self.dispatch_store.cancel_queued(task_id)
            if cancelled:
                await self.items.cancel_pending(task_id)
            return cancelled
        await self.handlers.cancel(task_id)
        task.cancel()
        await asyncio.gather(task, return_exceptions=True)
        await self.dispatch_store.cancel_queued(task_id)
        return True

    async def resolve_automation_hold(self, task_id: str, action: str) -> DispatchReceipt:
        blocker = await self.portal.blocker_for(task_id)
        if not blocker:
            return DispatchReceipt(task_id=task_id, status="cancelled", message="Automation hold not found.")
        blocker_task_id = str(blocker["blocker_task_id"])
        if action == "pause":
            await self.portal.request_pause(task_id)
            return DispatchReceipt(
                task_id=task_id,
                status="working",
                message="The automated run will pause after its current item.",
            )
        if action == "cancel":
            await self.cancel(blocker_task_id)
            await self.portal.release_after_cancel(task_id)
            self.notify()
            return DispatchReceipt(
                task_id=task_id,
                status="working",
                message="Automated run cancelled; interactive download queued.",
            )
        return DispatchReceipt(
            task_id=task_id,
            status="working",
            message="Interactive download remains on hold.",
        )

    async def retry_items(self, task_id: str, item_ids: tuple[str, ...] = ()) -> HandlerResult:
        result = await self.dispatch_store.retry_items_and_enqueue(task_id, item_ids)
        if result.status == "succeeded":
            self.notify()
        return result

    async def retry_target(self, task_id: str, client_id: str) -> HandlerResult:
        items = await self.items.list(task_id)
        item_ids = tuple(
            str(item["item_id"])
            for item in items
            if item["client_id"] == client_id and item["status"] in {"failed", "action_required"}
        )
        return await self.retry_items(task_id, item_ids)

    async def shutdown(self) -> None:
        if self._pump_task is not None:
            self._pump_task.cancel()
            await asyncio.gather(self._pump_task, return_exceptions=True)
        tasks = list(self._tasks.values())
        for task in tasks:
            task.cancel()
        if tasks:
            await asyncio.gather(*tasks, return_exceptions=True)
        for event in self._completion_events.values():
            event.set()
        self._completion_events.clear()


class RemoteDispatcher:
    """Portable dispatch boundary for a future Linux worker."""

    def __init__(
        self,
        submit_remote: Callable[[str, ResolvedToolCall], Awaitable[DispatchReceipt]],
        cancel_remote: Callable[[str], Awaitable[bool]],
    ) -> None:
        self._submit_remote = submit_remote
        self._cancel_remote = cancel_remote

    async def submit(self, task_id: str, call: ResolvedToolCall) -> DispatchReceipt:
        return await self._submit_remote(task_id, call)

    async def cancel(self, task_id: str) -> bool:
        return await self._cancel_remote(task_id)

    async def wait_for_completion(self, task_id: str, timeout_seconds: float):
        return None

    async def shutdown(self) -> None:
        return None
