from __future__ import annotations

import asyncio
from typing import Any

from Application.tool_runtime.automation_contracts import WorkflowRun
from Application.tool_runtime.contracts import ToolCallProposal, new_id
from Application.tool_runtime.task_completion import stored_task_outcome
from Application.tool_runtime.workflow_catalog import REVIEWED_WORKFLOWS


class WorkflowProcessManager:
    def __init__(self, runtime) -> None:
        self.runtime = runtime

    async def run(
        self,
        workflow_ref: str,
        step_arguments: dict[str, dict[str, Any]],
        *,
        timeout_seconds: int = 3600,
    ) -> WorkflowRun:
        definition = REVIEWED_WORKFLOWS.get(workflow_ref)
        if definition is None:
            raise ValueError("Unknown or unreviewed workflow.")
        for step in definition.steps:
            tool_name, version = step.tool_ref.rsplit("@", 1)
            tool = self.runtime.registry.resolve(tool_name, int(version))
            if (
                tool is None
                or not tool.is_advertised
                or "workflow" not in tool.allowed_sources
                or not set(tool.required_modules).issubset(self.runtime.resolver.available_modules)
            ):
                raise ValueError(f"Workflow step is not currently available: {step.step_id}.")
        workflow_task_id = new_id("workflow")
        task_ids: list[str] = []
        had_issues = False
        for index, step in enumerate(definition.steps):
            tool_name, version = step.tool_ref.rsplit("@", 1)
            receipt = await self.runtime.submit(
                ToolCallProposal.create(
                    tool_name=tool_name,
                    tool_version=int(version),
                    source="workflow",
                    source_request_id=f"{workflow_task_id}:{step.step_id}",
                    arguments=step_arguments.get(step.step_id, {}),
                )
            )
            if receipt.task_id:
                task_ids.append(receipt.task_id)
            status, message = receipt.status, receipt.message
            if status == "cancelled" or receipt.approval_status == "rejected":
                status = "cancelled"
            elif not receipt.task_id:
                status, message = "failed", message or "Workflow step did not return a task."
            elif receipt.approval_status == "pending":
                status, message = "awaiting_approval", "Workflow stopped at an approval boundary."
            elif status != "failed":
                record, status = await self._wait(receipt.task_id, timeout_seconds)
                message = record.status_message
                if status == "completed":
                    continue
                if step.continue_on_failure and status in {"failed", "completed_with_issues"}:
                    had_issues = True
                    continue
            return WorkflowRun(
                workflow_task_id=workflow_task_id,
                workflow_ref=workflow_ref,
                status=status,
                current_step=index,
                task_ids=tuple(task_ids),
                message=message,
            )
        return WorkflowRun(
            workflow_task_id=workflow_task_id,
            workflow_ref=workflow_ref,
            status="completed_with_issues" if had_issues else "succeeded",
            current_step=len(definition.steps),
            task_ids=tuple(task_ids),
            message="Workflow completed with issues." if had_issues else "Workflow completed.",
        )

    async def _wait(self, task_id: str, timeout_seconds: int):
        async def poll():
            while True:
                record = await self.runtime.store.get_task(task_id)
                if record is None:
                    raise RuntimeError("Workflow task was not found.")
                status = stored_task_outcome(record)
                if status != "working":
                    return record, status
                await asyncio.sleep(0.5)

        return await asyncio.wait_for(poll(), timeout=max(5, timeout_seconds))
