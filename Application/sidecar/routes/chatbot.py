from __future__ import annotations

from Application.storage_paths import logs_root

import asyncio
from typing import TYPE_CHECKING

from fastapi import APIRouter, HTTPException, Request, Response
from pydantic import BaseModel, ConfigDict, Field

from Application.business_workflows.settings_workflow import load_settings, save_settings
from Application.chatbot.command_parser import normalize_approval_mode
from Application.chatbot.conversation import parse_conversation_command
from Application.chatbot.tool_history import append_task
from Application.chatbot.tools import public_tool_specs
from Application.chatbot.conversation_contracts import ConversationCreate, ConversationTurn
from Application.tool_runtime.client_directory import ClientResolutionError
from Application.sidecar.config import resolve_app_root
from Application.sidecar.task_access import require_task_access

if TYPE_CHECKING:
    from Application.chatbot.conversation_service import ConversationError, ConversationService


router = APIRouter(prefix="/api/chatbot", tags=["chatbot"])
_SETTINGS_LOCK = asyncio.Lock()

_APP_ROOT = resolve_app_root()
_SETTINGS_FILE = _APP_ROOT / "app_settings.txt"
_LEGACY_SETTINGS_FILE = _APP_ROOT / "app_settings.json"
_LOCAL_AI_UNAVAILABLE_CODE = "local_ai_unavailable"
_LOCAL_AI_UNAVAILABLE_MESSAGE = "Local AI is not installed in this build."


class ChatParseRequest(BaseModel):
    message: str
    client_names: list[str] = Field(default_factory=list)
    selected_client: str = ""
    approval_mode: str = "ask"
    pending_action: str = ""
    pending_params: dict[str, object] = Field(default_factory=dict)
    last_action: str = ""
    last_params: dict[str, object] = Field(default_factory=dict)


class ApprovalModeRequest(BaseModel):
    approval_mode: str
    expected_current_mode: str = ""
    confirm_auto: bool = True


class AssistantModeRequest(BaseModel):
    assistant_mode: str


class ChatRouteRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    message: str = Field(min_length=1, max_length=1200)
    assistant_mode: str = "custom"
    approval_mode: str = "ask"
    selected_client_id: str = ""
    topbar_periods: tuple[str, ...] = ()
    source_request_id: str = Field(min_length=1, max_length=120)
    pending_action: str = ""
    pending_params: dict[str, object] = Field(default_factory=dict)
    last_action: str = ""
    last_params: dict[str, object] = Field(default_factory=dict)


class TaskRequest(BaseModel):
    tool_name: str
    status: str
    input: dict[str, object] = Field(default_factory=dict)
    result: dict[str, object] = Field(default_factory=dict)


@router.post("/parse")
async def parse_message(req: ChatParseRequest) -> dict[str, object]:
    plan = parse_conversation_command(
        req.message,
        client_names=req.client_names,
        selected_client=req.selected_client,
        approval_mode=req.approval_mode,
        pending_action=req.pending_action,
        pending_params=req.pending_params,
        last_action=req.last_action,
        last_params=req.last_params,
    )
    return {
        "action": plan.action,
        "message": plan.message,
        "params": plan.params,
        "approval_required": plan.approval_required,
    }


@router.get("/tools")
async def get_tools() -> dict[str, object]:
    return {"tools": public_tool_specs()}


@router.post("/tasks")
async def record_task(req: TaskRequest) -> dict[str, object]:
    known_names = {str(spec["name"]) for spec in public_tool_specs()}
    if req.tool_name not in known_names:
        raise HTTPException(status_code=400, detail="Unknown chat tool.")
    record = append_task(
        logs_root(_APP_ROOT) / "chat_tasks.v1.jsonl",
        tool_name=req.tool_name,
        status=req.status,
        input_data=req.input,
        result=req.result,
    )
    return {"task_id": record["task_id"]}


@router.post("/attachments")
async def upload_attachment() -> None:
    raise HTTPException(status_code=404, detail="Chat attachments are unavailable.")


def _require_local_ai(request: Request) -> None:
    registry = getattr(request.app.state, "module_registry", None)
    if registry is None or not registry.has_module("local-ai"):
        raise HTTPException(
            status_code=503,
            detail={
                "code": _LOCAL_AI_UNAVAILABLE_CODE,
                "module_id": "local-ai",
                "message": _LOCAL_AI_UNAVAILABLE_MESSAGE,
            },
        )


@router.get("/approval-mode")
async def get_approval_mode() -> dict[str, str]:
    snapshot = load_settings(_SETTINGS_FILE, _LEGACY_SETTINGS_FILE)
    return {
        "approval_mode": normalize_approval_mode(
            str(snapshot.values.get("chatbot_approval_mode") or "ask")
        )
    }


@router.put("/approval-mode")
async def set_approval_mode(req: ApprovalModeRequest) -> dict[str, str]:
    async with _SETTINGS_LOCK:
        snapshot = load_settings(_SETTINGS_FILE, _LEGACY_SETTINGS_FILE)
        current = normalize_approval_mode(
            str(snapshot.values.get("chatbot_approval_mode") or "ask")
        )
        expected = (
            normalize_approval_mode(req.expected_current_mode)
            if req.expected_current_mode
            else current
        )
        if expected != current:
            raise HTTPException(
                status_code=409,
                detail={"code": "stale_approval_mode", "approval_mode": current},
            )
        mode = normalize_approval_mode(req.approval_mode)
        if mode == "auto" and not req.confirm_auto:
            raise HTTPException(status_code=422, detail="Auto Approval requires explicit confirmation.")
        settings = dict(snapshot.values)
        baseline = dict(settings)
        settings["chatbot_approval_mode"] = mode
        save_settings(_SETTINGS_FILE, settings, baseline=baseline)
        return {"approval_mode": mode}


def _saved_assistant_mode(request: Request) -> str:
    _require_local_ai(request)
    from Application.local_ai.interactive_router import normalize_assistant_mode

    snapshot = load_settings(_SETTINGS_FILE, _LEGACY_SETTINGS_FILE)
    return normalize_assistant_mode(
        snapshot.values.get("chatbot_assistant_mode")
        or snapshot.values.get("chatbot assistant mode")
        or "custom"
    )


def _interactive_router(request: Request):
    _require_local_ai(request)
    runtime = getattr(request.app.state, "tool_runtime", None)
    if runtime is None:
        raise HTTPException(status_code=503, detail="Tool Runtime is unavailable.")
    from Application.local_ai.interactive_router import InteractiveChatRouter

    return InteractiveChatRouter(runtime)


def _conversation_service(request: Request) -> ConversationService:
    _require_local_ai(request)
    from Application.chatbot.conversation_service import ConversationService

    service = getattr(request.app.state, "conversation_service", None)
    if isinstance(service, ConversationService):
        return service
    runtime = getattr(request.app.state, "tool_runtime", None)
    if runtime is None:
        raise HTTPException(status_code=503, detail="Tool Runtime is unavailable.")
    service = ConversationService(runtime)
    request.app.state.conversation_service = service
    return service


def _conversation_http_error(exc: ConversationError) -> HTTPException:
    return HTTPException(
        status_code=exc.status,
        detail={"code": exc.code, "message": str(exc), **exc.details},
    )


@router.get("/router-options")
async def get_router_options(request: Request) -> dict[str, object]:
    _require_local_ai(request)
    options = await _interactive_router(request).options()
    enabled = {str(item["mode"]) for item in options if item.get("enabled") is True}
    selected = _saved_assistant_mode(request)
    return {
        "assistant_mode": selected if selected in enabled else "custom",
        "options": options,
    }


@router.get("/assistant-mode")
async def get_assistant_mode(request: Request) -> dict[str, str]:
    response = await get_router_options(request)
    return {"assistant_mode": str(response["assistant_mode"])}


@router.put("/assistant-mode")
async def set_assistant_mode(req: AssistantModeRequest, request: Request) -> dict[str, str]:
    _require_local_ai(request)
    from Application.local_ai.interactive_router import normalize_assistant_mode

    mode = normalize_assistant_mode(req.assistant_mode)
    options = await _interactive_router(request).options()
    enabled = {str(item["mode"]) for item in options if item.get("enabled") is True}
    if mode not in enabled:
        raise HTTPException(status_code=409, detail="That Assistant mode is not currently available.")
    snapshot = load_settings(_SETTINGS_FILE, _LEGACY_SETTINGS_FILE)
    settings = dict(snapshot.values)
    baseline = dict(settings)
    settings["chatbot_assistant_mode"] = mode
    save_settings(_SETTINGS_FILE, settings, baseline=baseline)
    return {"assistant_mode": mode}


@router.post("/route")
async def route_message(req: ChatRouteRequest, request: Request) -> dict[str, object]:
    _require_local_ai(request)
    from Application.local_ai.router_contracts import RouterError

    try:
        return await _interactive_router(request).route(
            message=req.message,
            selected_client_id=req.selected_client_id,
            topbar_periods=req.topbar_periods,
            assistant_mode=req.assistant_mode,
            approval_mode=normalize_approval_mode(req.approval_mode),
            source_request_id=req.source_request_id,
        )
    except RouterError as exc:
        if exc.code == "unsupported_in_selected_mode" and req.assistant_mode == "custom":
            runtime = getattr(request.app.state, "tool_runtime", None)
            clients = await runtime.clients.all()
            selected = ""
            if req.selected_client_id:
                try:
                    selected_client = await runtime.clients.by_id(req.selected_client_id)
                    selected = selected_client.name or ""
                except Exception:
                    selected = ""
            plan = parse_conversation_command(
                req.message,
                client_names=[item.name for item in clients if item.name],
                selected_client=selected,
                approval_mode=normalize_approval_mode(req.approval_mode),
                pending_action=req.pending_action,
                pending_params=req.pending_params,
                last_action=req.last_action,
                last_params=req.last_params,
            )
            return {
                "kind": "legacy_plan",
                "action": plan.action,
                "message": plan.message,
                "params": plan.params,
                "approval_required": plan.approval_required,
            }
        raise HTTPException(
            status_code=422,
            detail={
                "code": exc.code,
                "message": str(exc),
                "candidates": list(exc.candidates),
            },
        ) from exc


@router.post("/conversations")
async def create_conversation(
    req: ConversationCreate,
    request: Request,
) -> dict[str, object]:
    _require_local_ai(request)
    try:
        return await _conversation_service(request).create(req)
    except ClientResolutionError as exc:
        raise HTTPException(
            status_code=422,
            detail={"code": "client_not_found", "message": str(exc)},
        ) from exc


@router.post("/conversations/{conversation_id}/turns")
async def create_conversation_turn(
    conversation_id: str,
    req: ConversationTurn,
    request: Request,
) -> dict[str, object]:
    _require_local_ai(request)
    from Application.chatbot.conversation_service import ConversationError
    from Application.local_ai.router_contracts import RouterError

    try:
        return await _conversation_service(request).turn(conversation_id, req)
    except ConversationError as exc:
        raise _conversation_http_error(exc) from exc
    except RouterError as exc:
        raise HTTPException(
            status_code=422,
            detail={"code": exc.code, "message": str(exc), "candidates": list(exc.candidates)},
        ) from exc


@router.delete("/conversations/{conversation_id}", status_code=204)
async def delete_conversation(
    conversation_id: str,
    generation: int,
    request: Request,
) -> Response:
    _require_local_ai(request)
    await _conversation_service(request).delete(conversation_id, generation)
    return Response(status_code=204)


@router.get("/turns/{turn_id}")
async def get_assistant_turn(turn_id: str, request: Request) -> dict[str, object]:
    runtime = getattr(request.app.state, "tool_runtime", None)
    if runtime is None:
        raise HTTPException(status_code=503, detail="Tool Runtime is unavailable.")
    record = await runtime.store.find_task_by_source_request(turn_id, source="chat")
    if record is None:
        raise HTTPException(status_code=404, detail="Assistant turn was not found.")
    await require_task_access(request, record.task_id)
    return {"task": record.public_dump()}
