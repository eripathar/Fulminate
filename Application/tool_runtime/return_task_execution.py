from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable

from Application.downloads.index.register_saved_files import INDEX_FAILURE_CODE
from Application.resource_coordination import ResourceKey, local_resource_coordinator
from Application.tool_runtime.contracts import ResolvedToolCall
from Application.tool_runtime.download_adapter import _failure_metadata
from Application.tool_runtime.handler_result import HandlerResult
from Application.tool_runtime.principal_access import principal_may_run
from Application.tool_runtime.task_completion import aggregate_completion


ITEM_ACCESS_CHANGED = "Not started: the person who started this task no longer has access to this client."


class ReturnTaskExecutionMixin:
    async def _starter_may_run(self, task_id: str, call: ResolvedToolCall, client_id: str) -> bool:
        record = await self.store.get_task(task_id)
        if record is None:
            return False
        return await asyncio.to_thread(
            principal_may_run, record.source, record.principal_id, call.tool_name,
            (client_id,), self.dispatch_store.clients,
        )

    async def _execute_download_items(self, task_id: str, call: ResolvedToolCall) -> None:
        await self.store.add_task_targets(task_id, call.targets)
        await self.items.ensure_manifest(task_id, call)
        while True:
            item = await self.items.next_ready(task_id)
            if item is None:
                status, message, counts = await self.items.aggregate(task_id)
                if status == "running":
                    await asyncio.sleep(0.5)
                    continue
                canonical, payload = aggregate_completion(status, counts)
                await self.store.update_task(
                    task_id, status=canonical, status_message=message, result=payload,
                )
                return
            client_id = str(item["client_id"])
            if not await self._starter_may_run(task_id, call, client_id):
                if not await self.items.start(str(item["item_id"])):
                    continue
                # By design: access is rechecked before each item (L5); the item already running finished.
                await self._record_item_result(task_id, item, HandlerResult(
                    "failed", ITEM_ACCESS_CHANGED, error_code="client_access_denied"))
                await self._sync_client_target(task_id, client_id)
                continue
            batch = (
                await self.items.start_mixed_gstr1_period(task_id, item)
                if call.source == "mcp" and "gstr1_zip" in call.arguments.get("artifacts", ()) else []
            )
            if not batch:
                if not await self.items.start(str(item["item_id"])):
                    continue
                batch = [item]
            item_call = call.model_copy(
                update={
                    "client_ids": (client_id,),
                    "targets": tuple(target for target in call.targets if target.client_id == client_id),
                    "periods": (str(item["period"]),),
                    "arguments": {
                        **dict(call.arguments),
                        "artifacts": tuple(str(row["artifact"]) for row in batch),
                    },
                }
            )
            batch_by_artifact = {str(row["artifact"]): row for row in batch}
            completed: set[str] = set()

            async def report_progress(message: str) -> None:
                if len(batch) == 1:
                    await self.items.update_progress(str(item["item_id"]), message)
                await self.store.update_task(task_id, status="working", status_message=message)

            async def item_completed(period: str, artifact: str) -> None:
                if period != item["period"] or artifact not in batch_by_artifact or artifact in completed:
                    return
                await self._finish_download_item(task_id, item_call, batch_by_artifact[artifact],
                    HandlerResult("succeeded", "Download complete."))
                completed.add(artifact)

            result = await self._execute_handler(
                item_call, task_id=task_id, client_id=client_id,
                progress_callback=report_progress,
                item_completed=item_completed if len(batch) > 1 else None,
            )
            for row in batch:
                if str(row["artifact"]) not in completed:
                    outcome = self._batch_item_result(row, result) if len(batch) > 1 else result
                    await self._finish_download_item(task_id, item_call, row, outcome)
            await self._sync_client_target(task_id, client_id)
            manual_run = await self.portal.pause_requested(task_id)
            if manual_run:
                await self.portal.apply_pause(task_id, manual_run)
                self.notify()
                return

    async def _finish_download_item(self, task_id, call, item, result: HandlerResult) -> None:
        if (
            self.artifact_registry is not None and call.targets and result.status == "succeeded"
            and result.result.get("item_status") != "unavailable"
        ):
            await self.artifact_registry.register_item(
                task_id=task_id, target=call.targets[0], period=str(item["period"]),
                artifact_type=str(item["artifact"]),
            )
        await self._record_item_result(task_id, item, result)

    @staticmethod
    def _batch_item_result(item: dict[str, object], result: HandlerResult) -> HandlerResult:
        key = f"{item['artifact']}:{item['period']}"
        status = result.result.get("artifact_statuses", {}).get(key)
        detail = result.result.get("artifact_messages", {}).get(key) or result.message
        if status in {"succeeded", "skipped_existing", "unavailable"}:
            return HandlerResult("succeeded", detail, {"item_status": status})
        if status == "cancelled" or result.status == "cancelled":
            return HandlerResult("cancelled", result.message)
        if not status or result.status == "action_required" or result.error_code == INDEX_FAILURE_CODE:
            return result
        if status == "pending":
            return HandlerResult("failed", "GST has not finished generating this return.",
                                 error_code="generation_pending", retryable=True)
        if status == "failed":
            state, retryable, error_code = _failure_metadata(detail)
            return HandlerResult(state, detail, error_code=error_code, retryable=retryable)
        return result

    async def _execute_handler(
        self, call: ResolvedToolCall, *, task_id: str, client_id: str,
        progress_callback: Callable[[str], Awaitable[None]],
        item_completed: Callable[[str, str], Awaitable[None]] | None = None,
    ) -> HandlerResult:
        async def execute() -> HandlerResult:
            return await self.handlers.execute(
                call, task_id=task_id, client_id=client_id, progress_callback=progress_callback,
                **({"item_completed": item_completed} if item_completed is not None else {}),
            )

        target = call.targets[0] if len(call.targets) == 1 else None
        if call.handler_name == "list_returns" or target is None or not target.login_id or not target.portal_type:
            return await execute()
        # These handlers start the established portal jobs, which acquire and own
        # their own lease. Acquiring again here would deadlock on a non-reentrant key.
        from Application.tool_runtime.processing_tool_handlers import PROCESSING_TOOLS
        if call.handler_name in PROCESSING_TOOLS or call.handler_name in {"gst_login", "fetch_notices", "fetch_appeals", "fetch_drc03s", "fetch_refunds", "task_scheduled_tasks"}:
            return await execute()
        lease = await local_resource_coordinator.acquire(
            ResourceKey.portal(target.login_id, target.portal_type)
        )
        async with lease:
            return await execute()

    async def _sync_client_target(self, task_id: str, client_id: str) -> None:
        items = [
            item for item in await self.items.list(task_id) if item["client_id"] == client_id
        ]
        statuses = {str(item["status"]) for item in items}
        if "action_required" in statuses:
            status = "action_required"
        elif statuses & {"queued", "running", "retry_wait"}:
            status = "running"
        elif "failed" in statuses:
            status = "completed_with_issues" if statuses & {
                "succeeded", "skipped_existing", "unavailable"
            } else "failed"
        elif "cancelled" in statuses:
            status = "cancelled"
        else:
            status = "succeeded"
        await self.store.update_task_target(task_id, client_id, status)

    async def _record_item_result(
        self,
        task_id: str,
        item: dict[str, object],
        result: HandlerResult,
    ) -> None:
        item_id = str(item["item_id"])
        item_status = str(result.result.get("item_status", ""))
        if result.status == "succeeded":
            status = item_status if item_status in {"skipped_existing", "unavailable"} else "succeeded"
            await self.items.finish(item_id, status=status, message=result.message)
            return
        if result.status == "action_required":
            await self.items.finish(
                item_id,
                status="action_required",
                message=result.message,
                error_code=result.error_code or "client_session_required",
            )
            await self.items.block_client(task_id, str(item["client_id"]), result.message)
            return
        if result.status == "cancelled":
            await self.items.finish(item_id, status="cancelled", message=result.message)
            return
        await self.items.retry_or_finish(
            item,
            message=result.message,
            error_code=result.error_code or "download_failed",
            retryable=result.retryable,
        )
