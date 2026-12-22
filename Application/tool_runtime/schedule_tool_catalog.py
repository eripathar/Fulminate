from __future__ import annotations

from Application.tool_runtime.definitions import ToolDefinition, ToolRef
from Application.tool_runtime.schemas import (
    EmptyInput,
    GenericResult,
    ScheduleAuthorizeInput,
    ScheduleConflictInput,
    ScheduleCreateInput,
    ScheduleDeleteInput,
    ScheduleIdInput,
    ScheduleOccurrenceRetryInput,
    ScheduleUpdateInput,
)

ALL_SOURCES = frozenset({"ui", "chat", "mcp", "schedule", "workflow", "agent"})
DESKTOP_SOURCES = frozenset({"ui"})


def schedule_tool_definitions() -> tuple[ToolDefinition, ...]:
    shared = {
        "result_model": GenericResult,
        "effect": "write",
        "risk": "medium",
        "allowed_sources": DESKTOP_SOURCES,
    }
    return (
        ToolDefinition(ToolRef("create_schedule"), "Create schedule", "Create a disabled reviewed schedule.", ScheduleCreateInput, **shared, approval_policy="always", handler_name="create_schedule", supports_batch=True),
        ToolDefinition(ToolRef("update_schedule"), "Update schedule", "Update a schedule and revoke its old grant.", ScheduleUpdateInput, **shared, approval_policy="always", handler_name="update_schedule", supports_batch=True),
        ToolDefinition(ToolRef("delete_schedule"), "Delete schedule", "Permanently delete a schedule and its schedule-only history.", ScheduleDeleteInput, **shared, approval_policy="always", handler_name="delete_schedule"),
        ToolDefinition(ToolRef("authorize_schedule"), "Authorize schedule", "Grant a specific schedule revision permission to run.", ScheduleAuthorizeInput, **shared, approval_policy="always", handler_name="authorize_schedule"),
        ToolDefinition(ToolRef("revoke_schedule_authorization"), "Revoke schedule authorization", "Revoke the current schedule grant.", ScheduleIdInput, **shared, approval_policy="always", handler_name="revoke_schedule_authorization"),
        ToolDefinition(ToolRef("enable_schedule"), "Enable schedule", "Enable an authorized schedule.", ScheduleIdInput, **shared, approval_policy="always", handler_name="enable_schedule"),
        ToolDefinition(ToolRef("disable_schedule"), "Disable schedule", "Disable a schedule.", ScheduleIdInput, **shared, approval_policy="never", handler_name="disable_schedule"),
        ToolDefinition(ToolRef("run_schedule_now"), "Run schedule now", "Create a manual occurrence through the normal tool pipeline.", ScheduleIdInput, **shared, approval_policy="always", handler_name="run_schedule_now"),
        ToolDefinition(ToolRef("retry_schedule_occurrence"), "Retry schedule occurrence", "Retry eligible failed items from a schedule occurrence.", ScheduleOccurrenceRetryInput, **shared, approval_policy="always", handler_name="retry_schedule_occurrence"),
        ToolDefinition(ToolRef("get_schedule"), "Get schedule", "Get one schedule.", ScheduleIdInput, GenericResult, "read", allowed_sources=ALL_SOURCES - {"mcp"}, handler_name="get_schedule"),
        ToolDefinition(ToolRef("list_schedules"), "List schedules", "List schedules.", EmptyInput, GenericResult, "read", allowed_sources=ALL_SOURCES - {"mcp"}, handler_name="list_schedules"),
        ToolDefinition(ToolRef("list_schedule_occurrences"), "List schedule occurrences", "List recent occurrences.", ScheduleIdInput, GenericResult, "read", allowed_sources=ALL_SOURCES - {"mcp"}, handler_name="list_schedule_occurrences"),
        ToolDefinition(ToolRef("list_schedule_events"), "List schedule events", "List readable reminder and approval events.", EmptyInput, GenericResult, "read", allowed_sources=ALL_SOURCES - {"mcp"}, handler_name="list_schedule_events"),
        ToolDefinition(ToolRef("resolve_schedule_conflict"), "Resolve schedule conflict", "Wait, stop and review, or skip a waiting occurrence.", ScheduleConflictInput, GenericResult, "write", allowed_sources=ALL_SOURCES - {"mcp"}, approval_policy="always", handler_name="resolve_schedule_conflict"),
    )
