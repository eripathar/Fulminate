from __future__ import annotations

import asyncio

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import JSONResponse, Response
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from Application.security.authentication.routes import current_user, request_user
from Application.tool_runtime.contracts import InteractiveContext, SubmissionAuthority, ToolCallProposal
from Application.tool_runtime.principal_access import human_principal
from Application.tool_runtime.projection import ToolSchemaProjector
from Application.tool_runtime.resolver import ToolResolutionError
from Application.tool_runtime.runtime import ToolRuntime
from Application.tool_runtime.artifact_registry import RAW_ARTIFACT_BYTE_LIMIT
from Application.tool_runtime.period_resolution import PeriodResolutionError, validate_period
from Application.sidecar.security import require_scope, require_task_approval_access
from Application.sidecar.task_access import current_task_view, require_task_access, task_reader, task_visible
from Application.sidecar.routes.processing_inputs import router as processing_inputs_router

router = APIRouter(
    prefix="/api/tools",
    tags=["tools"],
    dependencies=[Depends(require_scope("ui:ordinary"))],
)

router.include_router(processing_inputs_router)


class ToolContextRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    selected_client_id: str = ""
    topbar_periods: tuple[str, ...] = ()


class ToolCallRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    tool_name: str = Field(min_length=1, max_length=96)
    tool_version: int = Field(default=1, ge=1)
    source_request_id: str = ""
    raw_target: str = ""
    raw_period: str = ""
    arguments: dict[str, object] = Field(default_factory=dict)
    context: ToolContextRequest | None = None


class WorkspacePeriodsRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    periods: tuple[str, ...] = ()


class AutomationHoldRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    action: Literal["pause", "cancel", "wait"]


def _runtime(request: Request) -> ToolRuntime:
    runtime = getattr(request.app.state, "tool_runtime", None)
    if not isinstance(runtime, ToolRuntime):
        raise HTTPException(status_code=503, detail="Tool Runtime is unavailable.")
    return runtime


@router.put("/workspace-periods")
async def set_workspace_periods(
    req: WorkspacePeriodsRequest,
    request: Request,
    _caller=Depends(require_scope("ui:ordinary")),
    _user=Depends(current_user),
) -> dict[str, object]:
    # L15: sign-in only; the shared range is decided with per-person MCP permissions.
    try:
        periods = tuple(validate_period(period) for period in req.periods)
    except PeriodResolutionError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    request.app.state.workspace_periods = periods
    return {"periods": list(periods)}


@router.get("")
async def list_tools(request: Request) -> dict[str, object]:
    runtime = _runtime(request)
    return {
        "tools": ToolSchemaProjector(runtime.registry).public_tools(
            source="ui",
            available_modules=tuple(runtime.resolver.available_modules),
        )
    }


@router.post("/calls")
async def submit_tool_call(req: ToolCallRequest, request: Request) -> dict[str, object]:
    user = await asyncio.to_thread(request_user, request)
    context = (
        InteractiveContext(
            selected_client_id=req.context.selected_client_id,
            topbar_periods=req.context.topbar_periods,
        )
        if req.context
        else None
    )
    proposal = ToolCallProposal.create(
        tool_name=req.tool_name,
        tool_version=req.tool_version,
        source="ui",
        source_request_id=req.source_request_id,
        raw_target=req.raw_target,
        raw_period=req.raw_period,
        arguments=req.arguments,
        context=context,
    )
    try:
        receipt = await _runtime(request).submit(
            proposal, authority=SubmissionAuthority(source="ui", principal_id=human_principal(user.user_id))
        )
    except ToolResolutionError as exc:
        if exc.code == "client_access_denied":
            raise HTTPException(status_code=403, detail=str(exc)) from exc
        raise HTTPException(
            status_code=422,
            detail={"code": exc.code, "message": str(exc), "candidates": list(exc.candidates)},
        ) from exc
    return receipt.model_dump(mode="json")


@router.get("/tasks")
async def list_tasks(request: Request, limit: int = 50) -> dict[str, object]:
    runtime = _runtime(request)
    records = await runtime.store.list_tasks(limit)
    visible = [record for record in records if await task_visible(request, record.task_id)]
    reader = await task_reader(request) if visible else None
    return {
        "tasks": [
            await current_task_view((await runtime.public_result(record)).model_dump(mode="json"),
                                    reader, getattr(runtime, "clients", None))
            for record in visible
        ]
    }


@router.get("/tasks/{task_id}")
async def task_status(task_id: str, request: Request) -> dict[str, object]:
    runtime = _runtime(request)
    record = await require_task_access(request, task_id)
    targets = await runtime.store.list_task_targets(task_id)
    return {
        "task": await current_task_view((await runtime.public_result(record)).model_dump(mode="json"),
                                        await task_reader(request), getattr(runtime, "clients", None)),
        "targets": [
            {key: value for key, value in target.items() if key != "login_id"}
            for target in targets
        ],
        "items": await runtime.dispatcher.items.list(task_id),
        "automation_blocker": await runtime.dispatcher.portal.blocker_for(task_id),
    }


@router.get("/artifacts/{artifact_id}")
async def read_chat_artifact(artifact_id: str, request: Request):
    """Authenticated desktop access for raw artifacts prepared by local chat."""
    from Application.security.authentication.routes import request_user
    from Application.security.authorization.service import require_client_access

    artifact = await _runtime(request).artifacts.store.get(artifact_id)
    if artifact is None:
        raise HTTPException(status_code=404, detail="The requested artifact was not found.")
    await require_task_access(request, str(artifact.get("task_id") or ""))
    require_client_access(request_user(request), str(artifact.get("client_id") or ""))
    try:
        content, row, filename = await _runtime(request).artifacts.read_artifact(
            artifact_id, byte_limit=RAW_ARTIFACT_BYTE_LIMIT, expected_source="chat"
        )
    except Exception as exc:
        from Application.tool_runtime.artifact_registry import ArtifactAccessError

        if not isinstance(exc, ArtifactAccessError):
            raise
        status_code = 413 if exc.code == "ARTIFACT_TOO_LARGE" else 404
        return JSONResponse(
            status_code=status_code,
            content={"code": exc.code, "message": str(exc), "next_step": exc.next_step},
        )
    return Response(
        content=content,
        media_type=str(row["mime_type"]),
        headers={"Content-Disposition": f'inline; filename="{filename}"'},
    )


@router.post("/tasks/{task_id}/approve")
async def approve_task(task_id: str, request: Request) -> dict[str, object]:
    await require_task_approval_access(request, task_id)
    return (await _runtime(request).approve(task_id)).model_dump(mode="json")


@router.post("/tasks/{task_id}/reject")
async def reject_task(task_id: str, request: Request) -> dict[str, object]:
    await require_task_approval_access(request, task_id)
    return (await _runtime(request).reject(task_id)).model_dump(mode="json")


@router.post("/tasks/{task_id}/cancel")
async def cancel_task(task_id: str, request: Request) -> dict[str, object]:
    await require_task_access(request, task_id)
    return (await _runtime(request).cancel(task_id)).model_dump(mode="json")


@router.post("/tasks/{task_id}/automation-hold")
async def resolve_automation_hold(
    task_id: str,
    body: AutomationHoldRequest,
    request: Request,
) -> dict[str, object]:
    await require_task_access(request, task_id)
    if body.action != "wait":
        # Pause and cancel act on the blocking scheduled run, so L4 applies to it too.
        blocker = await _runtime(request).dispatcher.portal.blocker_for(task_id)
        if blocker and blocker.get("blocker_task_id"):
            await require_task_access(request, str(blocker["blocker_task_id"]))
    return (
        await _runtime(request).dispatcher.resolve_automation_hold(task_id, body.action)
    ).model_dump(mode="json")
