from __future__ import annotations

from Application.tool_runtime.contracts import TaskRecord
from Application.tool_runtime.handler_result import HandlerResult


def task_completion(result: HandlerResult) -> tuple[str, dict[str, object]]:
    payload: dict[str, object] = dict(result.result)
    if result.status == "cancelled":
        return "cancelled", payload
    if result.status == "action_required":
        payload.update({"action_required": True, "error_code": result.error_code})
        return "working", payload
    if result.status == "failed":
        payload.update({"is_error": True, "error_code": result.error_code})
        return "completed", payload
    if result.status == "completed_with_issues":
        payload["has_issues"] = True
    return "completed", payload


def aggregate_completion(status: str, counts: dict[str, object]) -> tuple[str, dict[str, object]]:
    payload = dict(counts)
    if status == "cancelled":
        return "cancelled", payload
    if status == "action_required":
        payload["action_required"] = True
        return "working", payload
    if status == "failed":
        payload["is_error"] = True
        return "completed", payload
    if status == "completed_with_issues":
        payload["has_issues"] = True
    return "completed", payload


def stored_task_outcome(record: TaskRecord) -> str:
    if record.status == "cancelled" or record.approval_status == "rejected":
        return "cancelled"
    if record.approval_status == "pending":
        return "awaiting_approval"
    if record.status == "working" and record.result.get("action_required"):
        return "input_required"
    if record.status == "completed":
        if record.result.get("is_error"):
            return "failed"
        if record.result.get("has_issues"):
            return "completed_with_issues"
    return record.status
