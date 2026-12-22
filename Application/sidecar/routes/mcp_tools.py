from __future__ import annotations

import time
import re
from collections import OrderedDict

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from fastapi.responses import JSONResponse
from fastapi.responses import Response
from pydantic import BaseModel, ConfigDict, Field, field_validator

from Application.tool_runtime.contracts import SubmissionAuthority, ToolCallProposal
from Application.tool_runtime.permission_store import MCP_POLICY_KEY
from Application.tool_runtime.projection import ToolSchemaProjector
from Application.tool_runtime.resolver import MAX_GET_DATA_ITEMS, ToolResolutionError
from Application.tool_runtime.public_contracts import (
    AgentNextStepV1,
    TargetResolutionRequiredV1,
    TaskListPublicResultV1,
    TaskPublicResultV1,
    mcp_error,
)
from Application.tool_runtime.artifact_registry import ArtifactAccessError, RAW_ARTIFACT_BYTE_LIMIT
from Application.sidecar.security import CallerIdentity, require_scope
from Application.sidecar.mcp_artifact_delivery import _mcp_public_result, _mcp_task_payload

router = APIRouter(
    prefix="/api/mcp",
    tags=["mcp"],
    dependencies=[Depends(require_scope("tools:safe"))],
)

STATUS_COOLDOWN_SECONDS = 2.0
STATUS_COOLDOWN_RETENTION_SECONDS = 60.0
STATUS_COOLDOWN_MAX_ENTRIES = 256
_STATUS_CHECKS: "OrderedDict[tuple[str, str], float]" = OrderedDict()
BRIDGE_API_VERSION = 2
MCP_RESOURCE_BYTE_LIMIT = RAW_ARTIFACT_BYTE_LIMIT
MCP_READ_COMPLETION_TIMEOUT_SECONDS = 2.0


class McpToolCallRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    tool_name: str = Field(min_length=1, max_length=96)
    tool_version: int = Field(default=1, ge=1)
    request_id: str
    arguments: dict[str, object] = Field(default_factory=dict)
    client_label: str = Field(default="", max_length=48)

    @field_validator("client_label", mode="after")
    @classmethod
    def _safe_client_label(cls, value: object) -> str:
        cleaned = re.sub(r"[^A-Za-z0-9 .()_/-]+", " ", str(value or ""))
        return " ".join(cleaned.split())[:48]


class McpTaskInputResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")
    input_responses: dict[str, object]


def _runtime(request: Request):
    runtime = getattr(request.app.state, "tool_runtime", None)
    if runtime is None:
        raise HTTPException(status_code=503, detail="Tool Runtime is unavailable.")
    return runtime


async def _mcp_direct_tool_payload(runtime, record, tool_name: str) -> dict[str, object]:
    if (
        tool_name == "list_notices"
        and str(getattr(record, "tool_ref", "")) == "list_notices@1"
        and str(getattr(record, "status", "")) == "completed"
    ):
        from Application.tool_runtime.notice_tools import compact_mcp_list_result

        return compact_mcp_list_result(await _mcp_public_result(runtime, record))
    return await _mcp_task_payload(runtime, record)


def _status_rate_limit(caller: CallerIdentity, key: str) -> JSONResponse | None:
    now = time.monotonic()
    while _STATUS_CHECKS:
        oldest_key, oldest_at = next(iter(_STATUS_CHECKS.items()))
        if now - oldest_at <= STATUS_COOLDOWN_RETENTION_SECONDS:
            break
        _STATUS_CHECKS.pop(oldest_key, None)
    identity_key = (caller.principal_id or caller.caller_type, key)
    previous = _STATUS_CHECKS.get(identity_key)
    if previous is not None and now - previous < STATUS_COOLDOWN_SECONDS:
        return JSONResponse(
            status_code=429,
            content=mcp_error(
                code="RATE_LIMITED",
                message="Task status was checked too frequently.",
                next_step="Wait two seconds, then check the status again.",
            ),
        )
    _STATUS_CHECKS[identity_key] = now
    _STATUS_CHECKS.move_to_end(identity_key)
    while len(_STATUS_CHECKS) > STATUS_COOLDOWN_MAX_ENTRIES:
        _STATUS_CHECKS.popitem(last=False)
    return None


@router.get("/hello")
async def mcp_bridge_hello() -> dict[str, int]:
    return {"bridge_api_version": BRIDGE_API_VERSION}


@router.get("/tools")
async def list_mcp_tools(
    request: Request,
) -> dict[str, object]:
    runtime = _runtime(request)
    permissions = await runtime.store.tool_permissions(MCP_POLICY_KEY)
    return {
        "tools": ToolSchemaProjector(runtime.registry).public_tools(
            source="mcp",
            available_modules=tuple(runtime.resolver.available_modules),
            permissions=permissions,
        )
    }


@router.get("/tasks")
async def list_mcp_tasks(
    request: Request,
    limit: int = 12,
    cursor: str = "",
    caller: CallerIdentity = Depends(require_scope("tools:safe")),
):
    limited = _status_rate_limit(caller, "list")
    if limited is not None:
        return limited
    runtime = _runtime(request)
    records, has_more = await runtime.store.list_tasks_page(
        limit, cursor, source="mcp", principal_id=caller.principal_id,
    )
    public = tuple([await _mcp_public_result(runtime, record) for record in records])
    next_cursor = records[-1].task_id if has_more else ""
    return TaskListPublicResultV1(tasks=public, next_cursor=next_cursor).model_dump(mode="json")


@router.get("/tasks/{task_id}")
async def get_mcp_task(
    task_id: str,
    request: Request,
    caller: CallerIdentity = Depends(require_scope("tools:safe")),
    phase_id: str = "",
    member_ref: str = "",
    start: int = Query(0, ge=0),
    limit: int = Query(100, ge=1, le=500),
):
    limited = _status_rate_limit(caller, task_id)
    if limited is not None:
        return limited
    record = await _runtime(request).store.get_task(task_id)
    if record is None or record.source != "mcp" or record.principal_id != caller.principal_id:
        return JSONResponse(
            status_code=404,
            content=mcp_error(
                code="TASK_NOT_FOUND",
                message="No matching Fulminate request was found.",
                next_step="Confirm the request was prepared through this connector, or prepare it again.",
            ),
        )
    runtime = _runtime(request)
    payload = await _mcp_task_payload(runtime, record)
    if phase_id or member_ref:
        try:
            page = await runtime.handlers.processing_review_page(
                record, phase_id=phase_id, member_ref=member_ref, start=start, limit=limit,
            )
        except (LookupError, ValueError):
            raise HTTPException(404, "This review page is unavailable.") from None
        payload["safe_summary"]["review_page"] = page
    return {"task": payload}


@router.post("/tasks/{task_id}/cancel")
async def cancel_mcp_task(
    task_id: str,
    request: Request,
    caller: CallerIdentity = Depends(require_scope("tools:safe")),
):
    runtime = _runtime(request)
    record = await runtime.store.get_task(task_id)
    if record is None or record.source != "mcp" or record.principal_id != caller.principal_id:
        return JSONResponse(
            status_code=404,
            content=mcp_error(
                code="TASK_NOT_FOUND",
                message="No matching Fulminate request was found.",
                next_step="Confirm the request was prepared through this connector.",
            ),
        )
    await runtime.cancel_mcp(task_id)
    updated = await runtime.store.get_task(task_id)
    if updated is None:
        return JSONResponse(
            status_code=404,
            content=mcp_error(
                code="TASK_NOT_FOUND",
                message="No matching Fulminate request was found.",
                next_step="Confirm the request was prepared through this connector.",
            ),
        )
    return await _mcp_task_payload(runtime, updated)


@router.post("/tasks/{task_id}/input")
async def update_mcp_task(
    task_id: str,
    payload: McpTaskInputResponse,
    request: Request,
    caller: CallerIdentity = Depends(require_scope("tools:safe")),
):
    runtime = _runtime(request)
    record = await runtime.store.get_task(task_id)
    if (
        record is None or record.source != "mcp"
        or record.principal_id != caller.principal_id
    ):
        return JSONResponse(
            status_code=404,
            content=mcp_error(
                code="TASK_NOT_FOUND", message="No matching Fulminate Task was found.",
                next_step="Confirm the task ID and try again.",
            ),
        )
    if record.status != "input_required" or record.tool_ref in {"reconciliation@1", "consolidation@1"}:
        return JSONResponse(
            status_code=409,
            content=mcp_error(
                code="TASK_INPUT_NOT_REQUIRED",
                message="This Task is not waiting for MCP client input.",
                next_step="Poll the Task or continue the original workflow.",
            ),
        )
    unknown = set(payload.input_responses) - set(record.input_requests)
    if unknown:
        return JSONResponse(
            status_code=422,
            content=mcp_error(
                code="UNKNOWN_INPUT_REQUEST",
                message="One or more input responses do not match an outstanding request.",
                next_step="Respond only to keys returned by tasks/get.",
            ),
        )
    updated = await runtime.store.update_task(
        task_id,
        status="working",
        status_message="Client input received; Task resumed.",
        input_requests={},
        result={**dict(record.result), "input_responses": payload.input_responses},
    )
    return {"task": await _mcp_task_payload(runtime, updated)}


@router.get("/artifacts/{artifact_id}")
async def read_mcp_artifact(artifact_id: str, request: Request):
    runtime = _runtime(request)
    try:
        await runtime.artifacts.authorize_mcp_artifact(artifact_id, request.state.caller_identity.principal_id)
        artifact = await runtime.artifacts.read_mcp_artifact(
            artifact_id, byte_limit=MCP_RESOURCE_BYTE_LIMIT
        )
        if len(artifact) == 2:  # Compatibility with lightweight test doubles.
            path, row = artifact
            content, filename = path.read_bytes(), path.name
        else:
            content, row, filename = artifact
    except Exception as exc:
        if not isinstance(exc, ArtifactAccessError):
            raise
        status_code = 413 if exc.code == "ARTIFACT_TOO_LARGE" else 404
        return JSONResponse(
            status_code=status_code,
            content=mcp_error(
                code=exc.code, message=str(exc), next_step=exc.next_step
            ),
        )
    return Response(
        content=content,
        media_type=str(row["mime_type"]),
        headers={"Content-Disposition": f'inline; filename="{filename}"'},
    )


@router.post("/calls")
async def call_mcp_tool(body: McpToolCallRequest, request: Request) -> dict[str, object]:
    caller = getattr(getattr(request, "state", None), "caller_identity", None)
    if isinstance(caller, CallerIdentity) and body.tool_name in {"task_status", "list_tasks"}:
        key = str(body.arguments.get("task_id", "list")) if body.tool_name == "task_status" else "list"
        limited = _status_rate_limit(caller, key)
        if limited is not None:
            return limited
    # Agent calls name their periods; the resolver rejects omitted or empty selections.
    arguments = dict(body.arguments)
    proposal = ToolCallProposal.create(
        tool_name=body.tool_name,
        tool_version=body.tool_version,
        source="mcp",
        source_request_id=body.request_id,
        arguments=arguments,
    )
    try:
        authority = SubmissionAuthority(
            source="mcp",
            caller_label=body.client_label,
            principal_id=caller.principal_id if isinstance(caller, CallerIdentity) else "",
        )
        runtime = _runtime(request)
        receipt = await runtime.submit(proposal, authority=authority)
    except ToolResolutionError as exc:
        if exc.code == "clarification_required":
            query = exc.target_query if exc.audit_reason else (exc.target_query or str(arguments.get("target", "")).strip())
            next_step = (
                AgentNextStepV1(
                    instruction="Ask the user to choose a saved client or segment, then retry with that exact selection.",
                    when="after_user_action",
                )
                if exc.audit_reason
                else AgentNextStepV1(
                    instruction="Search for the requested client or inspect saved segments, then retry with the exact target name.",
                    tool="search_clients",
                    arguments={"query": query},
                    when="now",
                )
            )
            result = TargetResolutionRequiredV1(
                message=str(exc),
                candidates=tuple(
                    str(item.get("display_name", ""))
                    for item in exc.candidates
                    if isinstance(item, dict) and item.get("display_name")
                ),
                agent_next_step=next_step,
            )
            return JSONResponse(status_code=200, content=result.model_dump(mode="json"))
        if exc.code == "too_many_items":
            return JSONResponse(
                status_code=422,
                content={
                    "status": "error", "code": "too_many_items", "limit": MAX_GET_DATA_ITEMS,
                    "message": str(exc),
                    "next_step": "Split the stored-return lookup as described above.",
                },
            )
        return JSONResponse(
            status_code=422,
            content=mcp_error(
                code=exc.code.upper(),
                message=str(exc),
                next_step="Correct the request using the concrete client and period details, then try again.",
            ),
        )
    if not receipt.task_id:
        return JSONResponse(
            status_code=422,
            content=mcp_error(
                code="REQUEST_REJECTED",
                message=receipt.message or "Fulminate rejected the request.",
                next_step="Review the request and try again.",
            ),
        )
    runtime = _runtime(request)
    registry = getattr(runtime, "registry", None)
    definition = registry.resolve(body.tool_name, body.tool_version) if registry is not None else None
    if definition is not None and (definition.effect == "read" or
                                   body.tool_name == "manage_task" and receipt.approval_status != "pending"):
        record = await runtime.dispatcher.wait_for_completion(
            receipt.task_id, MCP_READ_COMPLETION_TIMEOUT_SECONDS
        )
    else:
        record = await runtime.store.get_task(receipt.task_id)
    if record is None:
        return JSONResponse(
            status_code=500,
            content=mcp_error(
                code="TASK_UNAVAILABLE",
                message="Fulminate could not load the prepared request.",
                next_step="Try preparing the request again.",
            ),
        )
    return await _mcp_direct_tool_payload(runtime, record, body.tool_name)
