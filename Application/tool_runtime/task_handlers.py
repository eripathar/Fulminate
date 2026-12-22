from __future__ import annotations

import asyncio
from functools import wraps
from hashlib import sha256
from time import perf_counter

from Application.mdlog import log_md

from Application.tool_runtime.handler_result import HandlerResult
from Application.tool_runtime.public_contracts import ApprovalReviewV1, TaskPublicResultV1, mcp_safe_artifacts, mcp_safe_review


def _without_resource_uris(value):
    if isinstance(value, dict):
        return {key: _without_resource_uris(item) for key, item in value.items() if key != "uri"}
    if isinstance(value, list):
        return [_without_resource_uris(item) for item in value]
    return value


def _schedule_log(reference: str, event: str) -> None:
    # Only caller-built fields: never pass adapter messages, targets or exceptions.
    try:
        log_md("info", f"Schedule run={reference} | {event}")
    except OSError:
        pass


def _logged_schedule_run(method):
    @wraps(method)
    async def run(self, call, *, task_id: str, **kwargs):
        reference = sha256(task_id.encode()).hexdigest()[:12]
        started = perf_counter()
        _schedule_log(reference, f"started | clients={len(call.targets)} | actions={len(call.arguments.get('tasks', ()))}")
        try:
            result = await method(self, call, task_id=task_id, **kwargs)
        except asyncio.CancelledError:
            _schedule_log(reference, f"cancelled | duration={perf_counter() - started:.2f}s")
            raise
        except Exception:
            _schedule_log(reference, f"failed | category=execution_error | duration={perf_counter() - started:.2f}s")
            raise
        counts = {}
        for row in result.result.get("tasks", ()):
            state = str(row.get("status", "failed"))
            counts[state] = counts.get(state, 0) + 1
        _schedule_log(reference, f"finished | outcome={result.status} | actions={counts} | duration={perf_counter() - started:.2f}s")
        return result
    return run


class TaskHandlers:
    @_logged_schedule_run
    async def run_scheduled_tasks(self, call, *, task_id: str, **_kwargs) -> HandlerResult:
        """Run the frozen composite snapshot without taking a dispatcher portal lease.

        Each existing portal adapter/job owns its own non-reentrant lease. Return
        artifacts with identical resolved periods are deliberately grouped so the
        adapter receives the same selected-cell shape as a matrix batch.
        """
        task_rows = [dict(item) for item in call.arguments.get("tasks", ())]
        progress_callback = _kwargs.get("progress_callback")
        results: list[dict[str, object]] = []
        reference = sha256(task_id.encode()).hexdigest()[:12]
        action_started = perf_counter()
        client_ordinal = 0

        def record_result(row):
            results.append(row)
            message = str(row.get("message", "")).lower()
            reason = next((label for fragment, label in (
                ("strict mode violation", "portal_navigation_failed"),
                ("draft", "return_not_filed"), ("not available", "unavailable_on_portal"),
                ("navigation", "portal_navigation_failed"), ("login", "login_required"),
                ("not found after", "downloaded_file_missing"), ("timeout", "portal_timeout"),
            ) if fragment in message), "action_failed") if row["status"] in {"failed", "unavailable", "action_required"} else "none"
            _schedule_log(reference, f"client={client_ordinal} | action={row['task']} | periods={row['periods']} | outcome={row['status']} | reason={reason} | batch_duration={perf_counter() - action_started:.2f}s")

        hard_stop_codes = {"portal_identity_mismatch", "client_session_required", "invalid_portal_target"}
        for client_ordinal, target in enumerate(call.targets, 1):
            returns: dict[tuple[tuple[str, ...], str], list[dict[str, object]]] = {}
            proceedings: list[dict[str, object]] = []
            for task in task_rows:
                key = str(task.get("key", ""))
                if key.startswith("gstr"):
                    policy = dict(task.get("period") or {})
                    periods = tuple(str(item) for item in policy.get("periods", ()))
                    returns.setdefault((periods, str(task.get("overwrite_policy", "skip_existing"))), []).append(task)
                else:
                    proceedings.append(task)
            stopped = False
            for (periods, overwrite_policy), grouped in returns.items():
                artifacts = tuple(str(task["key"]) for task in grouped)
                child = call.model_copy(update={
                    "targets": (target,), "client_ids": (target.client_id,), "periods": periods,
                    "arguments": {"artifacts": artifacts, "overwrite_policy": overwrite_policy},
                })
                action_started = perf_counter()
                _schedule_log(reference, f"client={client_ordinal} | actions={artifacts} | periods={periods} | policy={overwrite_policy} | started")
                result = await self.fetch_returns(
                    child, task_id=task_id, client_id=target.client_id, target=target,
                    progress_callback=progress_callback, defer_browser_gstr1=True,
                )
                _schedule_log(reference, f"client={client_ordinal} | downloaded={int(result.result.get('downloaded', 0))} | existing={int(result.result.get('skipped_existing', 0))} | failed={int(result.result.get('failed', 0))}")
                item_status = str(result.result.get("item_status", ""))
                artifact_statuses = dict(result.result.get("artifact_statuses", {}))
                missing_artifacts: set[tuple[str, str]] = set()
                if artifact_statuses or (result.status == "succeeded" and item_status != "unavailable"):
                    for task in grouped:
                        for period in periods:
                            status = artifact_statuses.get(f"{task['key']}:{period}", item_status or result.status)
                            if status not in {"succeeded", "skipped_existing"}:
                                continue
                            if self.artifact_registry is None or not await self.artifact_registry.register_item(
                                task_id=task_id,
                                target=target,
                                period=period,
                                artifact_type=str(task["key"]),
                            ):
                                missing_artifacts.add((str(task["key"]), period))
                task_status = item_status if item_status in {"skipped_existing", "unavailable"} else result.status
                for task in grouped:
                    key = str(task["key"])
                    states = {artifact_statuses.get(f"{key}:{period}", task_status) for period in periods}
                    row_status = next((status for status in ("action_required", "cancelled", "failed", "unavailable", "pending", "succeeded", "skipped_existing") if status in states), task_status)
                    messages = result.result.get("artifact_messages", {})
                    message = "Requested files are already available." if row_status == "skipped_existing" else next((str(messages[f"{key}:{period}"]) for period in periods if messages.get(f"{key}:{period}") and artifact_statuses.get(f"{key}:{period}") == row_status), result.message)
                    if any((key, period) in missing_artifacts for period in periods):
                        record_result({"client_id": target.client_id, "task": key, "periods": list(periods), "status": "failed", "message": "The expected downloaded file was not found after the portal job finished."})
                    else:
                        record_result({"client_id": target.client_id, "task": key, "periods": list(periods), "status": row_status, "message": message})
                if result.status in {"cancelled", "action_required"} or result.error_code in hard_stop_codes:
                    stopped = True
                    break
            if stopped:
                continue
            for task in proceedings:
                key = str(task.get("key", ""))
                action_started = perf_counter()
                _schedule_log(reference, f"client={client_ordinal} | action={key} | started")
                if progress_callback:
                    await progress_callback(f"Checking {key.replace('_', ' ')}.")
                policy = dict(task.get("period") or {})
                date_range = dict(task.get("date_range") or {})
                child = call.model_copy(update={
                    "targets": (target,), "client_ids": (target.client_id,),
                    "periods": tuple(str(item) for item in policy.get("periods", ())),
                    "arguments": {"date_range": date_range} if date_range else {},
                })
                if key == "fetch_notices":
                    result = await self.fetch_notices(child, task_id=task_id, client_id=target.client_id, target=target)
                elif key == "fetch_appeals":
                    result = await self.fetch_appeals(child, client_id=target.client_id, target=target)
                else:
                    result = await self.fetch_drc03s(child, client_id=target.client_id, target=target)
                record_result({"client_id": target.client_id, "task": key, "periods": list(child.periods), "status": result.status, "message": result.message})
                if result.status in {"cancelled", "action_required"} or result.error_code in hard_stop_codes:
                    break
        statuses = {str(item["status"]) for item in results}
        successful = {"succeeded", "skipped_existing"}
        incomplete = {"failed", "unavailable"}
        if "action_required" in statuses:
            status = "action_required"
        elif "cancelled" in statuses:
            status = "cancelled"
        elif statuses & incomplete:
            status = "completed_with_issues" if statuses & successful else "failed"
        elif "pending" in statuses:
            status = "completed_with_issues"
        else:
            status = "succeeded"
        return HandlerResult(status, "Scheduled GST tasks completed." if status == "succeeded" else "Scheduled GST tasks completed with issues.", {"tasks": results})

    task_scheduled_tasks = run_scheduled_tasks

    async def task_status(self, call, *, task_id: str, **_kwargs) -> HandlerResult:
        if call.source != "mcp":
            return HandlerResult("failed", "Task tools are available only to the MCP connector.")
        record = await self.store.get_task(str(call.arguments.get("task_id", "")))
        if call.source == "mcp":
            requester = await self.store.get_task(task_id)
            if (
                record is None or requester is None or record.source != "mcp"
                or record.principal_id != requester.principal_id
            ):
                record = None
        approval = await self.store.get_latest_approval(record.task_id) if record else None
        review_data = (approval or {}).get("payload", {}).get("review")
        review = ApprovalReviewV1.model_validate(review_data) if review_data else None
        artifacts = (
            await self.artifact_registry.descriptors(record.task_id, review)
            if record and self.artifact_registry is not None
            and not str(record.tool_ref).startswith("list_returns@") else ()
        )
        items = await self.dispatcher.items.list(record.task_id) if record else []
        public = TaskPublicResultV1.from_record(
            record, mcp_safe_review(review), mcp_safe_artifacts(artifacts), items
        ) if record else None
        if public and self.artifact_registry is not None and str(record.tool_ref).startswith("list_returns@") and not await self.artifact_registry.has_session_artifacts(record.task_id):
            public = public.model_copy(update={"safe_summary": _without_resource_uris(public.safe_summary)})
        if public and (call.arguments.get("phase_id") or call.arguments.get("member_ref")):
            try:
                page = await self.processing_review_page(record, phase_id=call.arguments["phase_id"],
                    member_ref=call.arguments["member_ref"], start=call.arguments["start"], limit=call.arguments["limit"])
            except (LookupError, ValueError):
                return HandlerResult("failed", "This review page is unavailable.")
            public.safe_summary["review_page"] = page
        return HandlerResult(
            "succeeded",
            result={"task": public.model_dump(mode="json") if public else None},
        )

    async def list_tasks(self, call, *, task_id: str, **_kwargs) -> HandlerResult:
        if call.source != "mcp":
            return HandlerResult("failed", "Task tools are available only to the MCP connector.")
        records = await self.store.list_tasks()
        if call.source == "mcp":
            requester = await self.store.get_task(task_id)
            principal_id = requester.principal_id if requester else ""
            records = [
                record for record in records
                if record.source == "mcp" and record.principal_id == principal_id
                and record.task_id != task_id
            ]
        public_records = []
        for record in records:
            approval = await self.store.get_latest_approval(record.task_id)
            review_data = (approval or {}).get("payload", {}).get("review")
            review = ApprovalReviewV1.model_validate(review_data) if review_data else None
            artifacts = (
                await self.artifact_registry.descriptors(record.task_id, review)
                if self.artifact_registry is not None
                and not str(record.tool_ref).startswith("list_returns@") else ()
            )
            items = await self.dispatcher.items.list(record.task_id)
            public = TaskPublicResultV1.from_record(
                record, mcp_safe_review(review), mcp_safe_artifacts(artifacts), items
            )
            if self.artifact_registry is not None and str(record.tool_ref).startswith("list_returns@") and not await self.artifact_registry.has_session_artifacts(record.task_id):
                public = public.model_copy(update={"safe_summary": _without_resource_uris(public.safe_summary)})
            public_records.append(public.model_dump(mode="json"))
        return HandlerResult(
            "succeeded",
            result={"tasks": public_records},
        )

    async def cancel(self, task_id: str) -> None:
        await self.downloads.cancel(task_id)

    async def list_model_profiles(self, _call, **_kwargs) -> HandlerResult:
        if self.local_ai_service is None:
            return HandlerResult("failed", "Local AI module is unavailable.")
        profiles = await self.local_ai_service.profiles.list()
        return HandlerResult(
            "succeeded",
            result={"profiles": [item.model_dump(mode="json") for item in profiles]},
        )

    async def set_model_profile(self, call, **_kwargs) -> HandlerResult:
        if self.local_ai_service is None:
            return HandlerResult("failed", "Local AI module is unavailable.")
        from Application.local_ai.contracts import ModelProfile
        profile = ModelProfile(**dict(call.arguments), shadow_only=True)
        saved = await self.local_ai_service.save_profile(profile)
        return HandlerResult("succeeded", "Model profile saved in shadow mode.", {"profile": saved.model_dump(mode="json")})

    async def manage_task(self, call, **_kwargs) -> HandlerResult:
        if call.source != "mcp":
            return HandlerResult("failed", "Task tools are available only to the MCP connector.")
        if self.dispatcher is None:
            return HandlerResult("failed", "Dispatcher is unavailable.")
        task_id = str(call.arguments.get("task_id", ""))
        if task_id == _kwargs.get("task_id"):
            return HandlerResult("failed", "Choose the original task to manage.")
        target = await self.store.get_task(task_id)
        if call.source == "mcp":
            requester = await self.store.get_task(str(_kwargs.get("task_id", "")))
            if (
                target is None or requester is None or target.source != "mcp"
                or target.principal_id != requester.principal_id
            ):
                return HandlerResult("failed", "No matching MCP task was found.")
        if call.arguments["action"] == "respond":
            from Application.tool_runtime.contracts import thaw
            try:
                await self.respond_processing(target, call.arguments["question_id"], thaw(call.arguments["response"]))
            except LookupError:
                return HandlerResult("failed", "This processing task is unavailable.", error_code="task_unavailable")
            except ValueError as exc:
                return HandlerResult("failed", str(exc), error_code="response_rejected")
            original = await self.task_status(call, task_id=_kwargs["task_id"])
            return HandlerResult("succeeded", "Response accepted.", {"managed_task": original.result["task"]})
        receipt = await self.cancel_mcp_task(task_id)
        cancelled = receipt.message != "Task is not active."
        return HandlerResult(
            "succeeded" if cancelled else "failed",
            "Cancellation requested." if cancelled else "Task is not active.",
        )
