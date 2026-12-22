from __future__ import annotations

import base64
import json
import re
from typing import Any

import anyio
import mcp.types as types
from mcp.server.context import ServerRequestContext
from mcp.server.lowlevel import Server
from mcp.server.stdio import stdio_server

from Application.mcp_server.locator import RuntimeUnavailableError
from Application.mcp_server.sidecar_client import (
    BridgeConnectionError,
    FulminateMcpClient,
    SidecarResponseError,
)
from Application.mcp_server.tasks_adapter import FulminateTasksExtension
from Application.tool_runtime.public_contracts import (
    McpErrorV1,
    TargetResolutionRequiredV1,
    TaskListPublicResultV1,
    TaskPublicResultV1,
)
from Application.tool_runtime.schemas import McpNoticeListResult

SERVER_NAME = "fulminate"
SERVER_VERSION = "2.0.0"
STATUS_TOOL = "get_fulminate_status"
DISCOVERY_TIMEOUT_SECONDS = 5
STATUS_TOOL_SCHEMA = {
    "name": STATUS_TOOL,
    "description": "Check whether the local Fulminate desktop runtime is available.",
    "input_schema": {"type": "object", "properties": {}, "additionalProperties": False},
    "annotations": {"readOnlyHint": True},
}
MCP_INLINE_JSON_BYTE_LIMIT = 900 * 1024
SERVER_INSTRUCTIONS = (
    "Use list_* for ordinary show, check, list, or find requests. list_* reads only data already "
    "stored in Fulminate and never contacts the GST portal. Use fetch_* only when the user explicitly "
    "asks for fresh, latest, refreshed, fetched, synced, or downloaded data, or when list_* explicitly "
    "reports that required local data is unavailable. For 'April 2025 GSTR-3B PDF', use list_returns first. "
    "If the lookup reports missing returns, fetch only the client, period, and format combinations marked "
    "artifact_missing. An empty local result alone does not authorize portal activity. Portal fetches may require "
    "approval and GST login. After a legacy response returns "
    "task_id, use task_status with that identifier rather than repeating the original request. "
    "After opening Fulminate or changing MCP Access, manually refresh the tool list in your MCP client."
)

MCP_CLIENT_LABEL_LIMIT = 48

client = FulminateMcpClient()


def _bridge_error(exc: Exception) -> dict[str, Any]:
    if isinstance(exc, (RuntimeUnavailableError, BridgeConnectionError)):
        return {"status": "error", "code": exc.code, "message": str(exc), "next_step": exc.next_step}
    if isinstance(exc, SidecarResponseError):
        payload = exc.payload
        if {"status", "code", "message", "next_step"}.issubset(payload):
            return payload
        detail = payload.get("detail", {})
        if isinstance(detail, dict):
            return {
                "status": "error",
                "code": str(detail.get("code", "REQUEST_REJECTED")),
                "message": str(detail.get("message", "Fulminate rejected the request.")),
                "next_step": str(detail.get("next_step", "Review the request and try again.")),
            }
        return {"status": "error", "code": "REQUEST_REJECTED", "message": str(detail), "next_step": "Review the request and try again."}
    return {"status": "error", "code": "CONNECTION_FAILED", "message": "The connector could not reach Fulminate desktop.", "next_step": "Start Fulminate, then try again."}


def _annotations(raw: dict[str, Any]) -> types.ToolAnnotations:
    return types.ToolAnnotations(
        readOnlyHint=bool(raw.get("readOnlyHint")),
        destructiveHint=bool(raw.get("destructiveHint")),
        idempotentHint=bool(raw.get("idempotentHint")),
        openWorldHint=False,
    )


def _client_display_label(ctx: ServerRequestContext[Any, Any]) -> str:
    """Return the MCP client's safe, display-only name."""
    try:
        client_params = ctx.session.client_params
        client_info = getattr(client_params, "client_info", None)
        raw = str(getattr(client_info, "name", "") or "")
    except (AttributeError, LookupError):
        raw = ""
    cleaned = re.sub(r"[^A-Za-z0-9 .()_/-]+", " ", raw)
    cleaned = " ".join(cleaned.split())[:MCP_CLIENT_LABEL_LIMIT]
    return cleaned or "MCP client"


def _text_answer(payload: dict[str, Any]) -> str:
    if payload.get("status") == "error":
        return f"{payload['message']} ({payload['code']}) {payload['next_step']}"
    if "tasks" in payload:
        items = list(payload.get("tasks") or [])
        shown = ", ".join(f"{item.get('task_id')} ({item.get('status')})" for item in items[:5])
        cursor = payload.get("next_cursor")
        more = f" Pass next_cursor ({cursor}) as cursor to list_tasks for the next page." if cursor else ""
        return f"{len(items)} recent Tasks: {shown or 'none'}.{more}"
    if payload.get("approval_status") == "pending":
        return "Awaiting approval in Fulminate."
    summary = payload.get("safe_summary") or payload.get("result") or {}
    for key, label in (("clients", "clients"), ("segments", "segments"), ("profiles", "profiles")):
        if isinstance(summary.get(key), list):
            return f"Found {len(summary[key])} {label}."
    message = str(payload.get("status_message") or payload.get("message") or "Fulminate request completed.")
    if summary.get("response_accepted"):
        message = f"Response accepted. {message}"
    task_id = str(payload.get("task_id", ""))
    return f"{message}{f' Task: {task_id}.' if task_id else ''}"


def _call_result(payload: dict[str, Any], *, list_result: bool = False, manage_result: bool = False) -> types.CallToolResult:
    delivery = dict(payload.pop("_artifact_delivery", {}) or {})
    private_links = list(delivery.get("resources", ()) or ()) if delivery.get("kind") == "list_returns_v1" else []
    is_error = payload.get("status") == "error"
    if is_error:
        payload = McpErrorV1.model_validate(payload).model_dump(mode="json", exclude_none=True)
    elif payload.get("detail_status") == "target_resolution_required":
        payload = TargetResolutionRequiredV1.model_validate(payload).model_dump(mode="json")
    elif list_result:
        payload = TaskListPublicResultV1.model_validate(payload).model_dump(mode="json")
    elif "notices" in payload:
        payload = McpNoticeListResult.model_validate(payload).model_dump(mode="json", exclude_none=True)
    elif "available" not in payload:
        payload = TaskPublicResultV1.model_validate(payload).model_dump(mode="json")
        summary = payload["safe_summary"]
        if summary.get("managed_task"):
            payload = summary["managed_task"]
            payload["safe_summary"]["response_accepted"] = True
        elif summary.get("is_error"):
            is_error = True
            if manage_result:
                payload = McpErrorV1(
                    code=str(summary.get("error_code") or "RESPONSE_REJECTED").upper(),
                    message=payload["status_message"][:500],
                    next_step="Check task_status for the original task and correct the reported problem.",
                ).model_dump(mode="json", exclude_none=True)
        if (not is_error and payload["safe_summary"].get("mapping") and
                payload["result"] == {key: value for key, value in payload["safe_summary"].items()
                                      if key != "response_accepted"}):
            payload.pop("result")
    content: list[Any] = [
        types.TextContent(type="text", text=_text_answer(payload)),
        types.TextContent(type="text", text=json.dumps(payload, ensure_ascii=True, separators=(",", ":"))),
    ]
    if not is_error:
        artifacts = list(payload.get("artifacts") or ())
        workbook = (payload.get("safe_summary") or {}).get("workbook")
        if isinstance(workbook, dict) and workbook.get("type") in {"purchase_reco", "annual_8a_reco", "return_consolidation"}:
            uri = str(workbook.get("uri", ""))
            if re.fullmatch(r"fulminate://artifacts/artifact_[0-9a-f]{32}", uri) and not any(
                item.get("resource_uri") == uri for item in artifacts
            ):
                artifacts.append({
                    "uri": uri, "name": workbook.get("name", "Fulminate workbook.xlsx"),
                    "mime_type": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                    "byte_size": workbook.get("byte_size", 0),
                })
        for task in payload.get("tasks") or ():
            artifacts.extend(task.get("artifacts") or ())
        artifacts.extend(private_links)
        for artifact in artifacts:
            uri = str(artifact.get("resource_uri") or artifact.get("uri") or "")
            if uri:
                content.append(types.ResourceLink(
                    type="resource_link", name=str(artifact.get("display_name") or artifact.get("name") or "Fulminate artifact"),
                    uri=uri, mimeType=str(artifact.get("mime_type", "application/octet-stream")),
                    size=int(artifact.get("byte_size", 0)) or None,
                ))
    return types.CallToolResult(content=content, structuredContent=payload, isError=is_error)


async def _list_returns_result(payload: dict[str, Any]) -> types.CallToolResult:
    delivery = dict(payload.get("_artifact_delivery", {}) or {})
    resources = list(delivery.get("resources", ()) or ()) if delivery.get("kind") == "list_returns_v1" else []
    inline: list[types.TextContent] = []
    for artifact in resources:
        if str(artifact.get("mime_type", "")).split(";", 1)[0] != "application/json" or int(artifact.get("byte_size", 0)) > MCP_INLINE_JSON_BYTE_LIMIT:
            continue
        try:
            content, _mime = await client.read_artifact(str(artifact.get("uri", "")).rsplit("/", 1)[-1])
            if len(content) <= MCP_INLINE_JSON_BYTE_LIMIT:
                inline.append(types.TextContent(type="text", text=content.decode("utf-8")))
        except (UnicodeDecodeError, RuntimeUnavailableError, BridgeConnectionError, SidecarResponseError):
            continue
    result = _call_result(payload)
    result.content = [*inline, *result.content]
    return result


async def _discover_tools() -> list[dict[str, Any]]:
    try:
        with anyio.fail_after(DISCOVERY_TIMEOUT_SECONDS):
            projected = await client.list_tools()
            permitted = [item for item in projected if item["name"] != STATUS_TOOL]
            if all(
                isinstance(item["name"], str)
                and isinstance(item.get("input_schema", {}), dict)
                and isinstance(item.get("annotations", {}), dict)
                for item in permitted
            ):
                return [STATUS_TOOL_SCHEMA, *permitted]
    except Exception:
        pass
    return [STATUS_TOOL_SCHEMA]


async def list_tools() -> list[types.Tool]:
    return [types.Tool(
        name=str(item["name"]), title=str(item["name"]).replace("_", " ").title(),
        description=str(item.get("description", "")), inputSchema=dict(item.get("input_schema", {})),
        annotations=_annotations(dict(item.get("annotations", {}))),
    ) for item in await _discover_tools()]


async def call_tool(
    name: str, arguments: dict[str, Any], *, client_label: str = "MCP client", request_id: str | None = None,
    inline_artifacts: bool = True,
) -> types.CallToolResult:
    try:
        if name == STATUS_TOOL:
            if arguments:
                return _call_result({
                    "status": "error", "code": "REQUEST_REJECTED",
                    "message": "get_fulminate_status takes no arguments.",
                    "next_step": "Call it with no arguments.",
                })
            with anyio.fail_after(DISCOVERY_TIMEOUT_SECONDS):
                await client.check_status()
            return _call_result({"available": True, "message": "Fulminate desktop is available."})
        client.set_client_label(client_label)
        request = {"request_id": request_id} if request_id is not None else {}
        payload = await client.call_tool(name, arguments, **request)
        if inline_artifacts and payload.get("_artifact_delivery"):
            return await _list_returns_result(payload)
        return _call_result(payload, list_result=name == "list_tasks", manage_result=name == "manage_task")
    except (RuntimeUnavailableError, BridgeConnectionError, SidecarResponseError, TimeoutError) as exc:
        return _call_result(_bridge_error(exc))


async def _handle_list_tools(_ctx, _params) -> types.ListToolsResult:
    return types.ListToolsResult(tools=await list_tools())


async def _handle_call_tool(ctx: ServerRequestContext[Any, Any], params: types.CallToolRequestParams):
    client_label = _client_display_label(ctx)

    async def complete(_inner_ctx):
        return await call_tool(params.name, dict(params.arguments or {}), client_label=client_label)

    return await tasks_extension.intercept_tool_call(params, ctx, complete, client_label=client_label)


def _resources() -> list[types.Resource]:
    return [
        types.Resource(name="Fulminate instructions", uri="fulminate://instructions", description="Local-first tool guidance.", mimeType="text/plain"),
        types.Resource(name="Fulminate tool catalog", uri="fulminate://tools", description="Current MCP tool catalog.", mimeType="application/json"),
        types.Resource(name="Recent Fulminate tasks", uri="fulminate://tasks/recent", description="Sanitized recent Tasks.", mimeType="application/json"),
    ]


async def list_resources() -> list[types.Resource]:
    return _resources()


async def read_resource(uri: str) -> list[types.TextResourceContents | types.BlobResourceContents]:
    result = await _handle_read_resource(
        None, types.ReadResourceRequestParams(uri=uri)  # type: ignore[arg-type]
    )
    return list(result.contents)


async def _handle_list_resources(_ctx, _params) -> types.ListResourcesResult:
    return types.ListResourcesResult(resources=_resources())


async def _handle_read_resource(_ctx, params: types.ReadResourceRequestParams) -> types.ReadResourceResult:
    uri = str(params.uri)
    if uri == "fulminate://instructions":
        contents = [types.TextResourceContents(uri=uri, mimeType="text/plain", text=SERVER_INSTRUCTIONS)]
    elif uri == "fulminate://tools":
        contents = [types.TextResourceContents(uri=uri, mimeType="application/json", text=json.dumps({"tools": await _discover_tools()}, ensure_ascii=True))]
    elif uri == "fulminate://tasks/recent":
        contents = [types.TextResourceContents(uri=uri, mimeType="application/json", text=json.dumps(await client.list_tasks(), ensure_ascii=True))]
    elif re.fullmatch(r"fulminate://artifacts/artifact_[0-9a-f]{32}", uri):
        data, mime_type = await client.read_artifact(uri.rsplit("/", 1)[-1])
        if mime_type.split(";", 1)[0] == "application/json":
            contents = [types.TextResourceContents(uri=uri, mimeType=mime_type, text=data.decode("utf-8"))]
        else:
            contents = [types.BlobResourceContents(uri=uri, mimeType=mime_type, blob=base64.b64encode(data).decode("ascii"))]
    else:
        raise ValueError("Unknown Fulminate resource.")
    return types.ReadResourceResult(contents=contents)


async def _handle_list_prompts(_ctx, _params) -> types.ListPromptsResult:
    return types.ListPromptsResult(prompts=[types.Prompt(
        name="monthly_gstr2b_download", title="Monthly GSTR-2B download",
        description="Prepare a reviewed request for the previous month's GSTR-2B JSON files.",
        arguments=[types.PromptArgument(name="segment", description="Exact configured segment name.", required=True)],
    )])


async def _handle_get_prompt(_ctx, params: types.GetPromptRequestParams) -> types.GetPromptResult:
    if params.name != "monthly_gstr2b_download":
        raise ValueError("Unknown Fulminate prompt.")
    segment = str((params.arguments or {}).get("segment", "")).strip()
    if not segment:
        raise ValueError("segment is required.")
    return types.GetPromptResult(
        description="Reviewed monthly GSTR-2B request.",
        messages=[types.PromptMessage(role="user", content=types.TextContent(type="text", text=f"Fetch previous month GSTR-2B JSON for segment {segment}."))],
    )


tasks_extension = FulminateTasksExtension(client, _call_result, _bridge_error)
server = Server(
    SERVER_NAME, version=SERVER_VERSION, instructions=SERVER_INSTRUCTIONS,
    on_list_tools=_handle_list_tools, on_call_tool=_handle_call_tool,
    on_list_resources=_handle_list_resources, on_read_resource=_handle_read_resource,
    on_list_prompts=_handle_list_prompts, on_get_prompt=_handle_get_prompt,
)
server.extensions[tasks_extension.identifier] = tasks_extension.settings()
for binding in tasks_extension.methods():
    server.add_request_handler(binding.method, binding.params_type, binding.handler)


async def run_server() -> None:
    async with stdio_server() as (read_stream, write_stream):
        await server.run(read_stream, write_stream, server.create_initialization_options())


def main() -> None:
    anyio.run(run_server)


if __name__ == "__main__":
    main()
