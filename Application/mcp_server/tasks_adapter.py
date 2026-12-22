from __future__ import annotations

from collections.abc import Callable
from typing import Any

from mcp.server.context import CallNext, HandlerResult, ServerRequestContext
from mcp.server.extension import Extension, MethodBinding
from mcp.shared.exceptions import MCPError
from mcp.types import INTERNAL_ERROR, CallToolRequestParams, CallToolResult, RequestParams

from Application.mcp_server.locator import RuntimeUnavailableError
from Application.mcp_server.sidecar_client import BridgeConnectionError, FulminateMcpClient, SidecarResponseError
from Application.tool_runtime.task_config import TASK_POLL_INTERVAL_MS

TASKS_EXTENSION_ID = "io.modelcontextprotocol/tasks"
TASKS_PROTOCOL_VERSION = "2026-07-28"
ASYNC_TOOLS = frozenset({"gst_login", "fetch_returns", "fetch_notices", "fetch_appeals", "fetch_drc03s", "fetch_refunds"})


class TaskIdParams(RequestParams):
    task_id: str


class TaskUpdateParams(TaskIdParams):
    input_responses: dict[str, Any]


def _client_supports_tasks(params: CallToolRequestParams) -> bool:
    meta = params.meta if isinstance(params.meta, dict) else {}
    capabilities = meta.get("io.modelcontextprotocol/clientCapabilities", {})
    extensions = capabilities.get("extensions", {}) if isinstance(capabilities, dict) else {}
    return isinstance(extensions, dict) and TASKS_EXTENSION_ID in extensions


def _require_tasks_capability(meta: Any) -> None:
    raw = meta if isinstance(meta, dict) else {}
    capabilities = raw.get("io.modelcontextprotocol/clientCapabilities", {})
    extensions = capabilities.get("extensions", {}) if isinstance(capabilities, dict) else {}
    if not isinstance(extensions, dict) or TASKS_EXTENSION_ID not in extensions:
        raise MCPError(
            code=-32021,
            message="Missing required client capability",
            data={"requiredCapabilities": {"extensions": {TASKS_EXTENSION_ID: {}}}},
        )


def _task_shape(payload: dict[str, Any], *, result_type: str) -> dict[str, Any]:
    status = str(payload.get("status", "working"))
    result: dict[str, Any] = {
        "resultType": result_type,
        "taskId": str(payload["task_id"]),
        "status": status,
        "statusMessage": str(payload.get("status_message", "")),
        "createdAt": str(payload.get("created_at", "")),
        "lastUpdatedAt": str(payload.get("last_updated_at", "")),
        "ttlMs": None,
        "pollIntervalMs": int(payload.get("poll_interval_ms", TASK_POLL_INTERVAL_MS)),
    }
    if status == "input_required":
        result["inputRequests"] = dict(payload.get("input_requests") or {})
    elif status == "completed":
        business_result = dict(payload.get("result") or payload.get("safe_summary") or {})
        result["result"] = {
            "content": [{"type": "text", "text": str(payload.get("status_message", "Task completed."))}],
            "structuredContent": business_result,
            "isError": bool(business_result.get("is_error")),
        }
    elif status == "failed":
        error = dict(payload.get("error") or {})
        result["error"] = {
            "code": int(error.get("code", -32603)) if str(error.get("code", "")).lstrip("-").isdigit() else -32603,
            "message": str(error.get("message") or payload.get("status_message") or "Task execution failed."),
        }
    return result


class FulminateTasksExtension(Extension):
    """Narrow SEP-2663 boundary over Fulminate's protocol-neutral Task store."""

    identifier = TASKS_EXTENSION_ID

    def __init__(
        self,
        client: FulminateMcpClient,
        format_result: Callable[[dict[str, Any]], CallToolResult],
        bridge_error: Callable[[Exception], dict[str, Any]],
    ) -> None:
        self.client = client
        self._format_result = format_result
        self._bridge_error = bridge_error

    def methods(self) -> tuple[MethodBinding, ...]:
        versions = frozenset({TASKS_PROTOCOL_VERSION})
        return (
            MethodBinding("tasks/get", TaskIdParams, self._get, versions),
            MethodBinding("tasks/update", TaskUpdateParams, self._update, versions),
            MethodBinding("tasks/cancel", TaskIdParams, self._cancel, versions),
        )

    async def intercept_tool_call(
        self,
        params: CallToolRequestParams,
        ctx: ServerRequestContext[Any, Any],
        call_next: CallNext,
        *,
        client_label: str,
    ) -> HandlerResult:
        if params.name not in ASYNC_TOOLS or not _client_supports_tasks(params):
            return await call_next(ctx)
        self.client.set_client_label(client_label)
        try:
            payload = await self.client.call_tool(params.name, dict(params.arguments or {}))
        except (RuntimeUnavailableError, BridgeConnectionError, SidecarResponseError) as exc:
            return self._format_result(self._bridge_error(exc))
        if not payload.get("task_id"):
            return self._format_result(payload)
        return _task_shape(payload, result_type="task")

    async def _get(
        self, ctx: ServerRequestContext[Any, Any], params: TaskIdParams
    ) -> dict[str, Any]:
        _require_tasks_capability(params.meta)
        response = await self.client.get_task(params.task_id)
        return _task_shape(dict(response.get("task") or {}), result_type="complete")

    async def _update(
        self, ctx: ServerRequestContext[Any, Any], params: TaskUpdateParams
    ) -> dict[str, Any]:
        _require_tasks_capability(params.meta)
        try:
            await self.client.update_task(params.task_id, params.input_responses)
        except BridgeConnectionError as exc:
            raise self._mutation_error(exc) from None
        return {"resultType": "complete"}

    async def _cancel(
        self, ctx: ServerRequestContext[Any, Any], params: TaskIdParams
    ) -> dict[str, Any]:
        _require_tasks_capability(params.meta)
        try:
            payload = await self.client.cancel_task(params.task_id)
        except BridgeConnectionError as exc:
            raise self._mutation_error(exc) from None
        return _task_shape(payload, result_type="complete")

    def _mutation_error(self, exc: BridgeConnectionError) -> BridgeConnectionError | MCPError:
        if exc.code != "SUBMISSION_OUTCOME_UNKNOWN":
            return exc
        return MCPError(code=INTERNAL_ERROR, message=str(exc), data=self._bridge_error(exc))
