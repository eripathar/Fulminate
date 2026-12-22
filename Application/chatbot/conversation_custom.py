from __future__ import annotations

from typing import Any

from Application.chatbot.conversation import parse_conversation_command
from Application.chatbot.conversation_sessions import ConversationSession
from Application.tool_runtime.download_intent import (
    DownloadIntentError,
    artifacts_from_legacy,
    resolve_download_artifacts,
    resolve_download_periods,
)


async def run_custom_turn(
    runtime,
    router,
    session: ConversationSession,
    message: str,
    interaction_id: str,
    events: list[dict[str, Any]],
) -> None:
    clients = await runtime.clients.all()
    selected = ""
    if session.client_id:
        selected_client = await runtime.clients.by_id(session.client_id)
        selected = selected_client.name or selected_client.username
    plan = parse_conversation_command(
        message,
        client_names=[item.name for item in clients if item.name],
        selected_client=selected,
        approval_mode=session.approval_mode,
        pending_action=session.custom_pending_action,
        pending_params=session.custom_pending_params,
        last_action=session.custom_last_action,
        last_params=session.custom_last_params,
    )
    if plan.action == "download":
        client_name = str(plan.params.get("client_name") or "")
        if client_name:
            client = await runtime.clients.resolve_exact(client_name)
        elif session.client_id:
            client = await runtime.clients.by_id(session.client_id)
        else:
            events.append(
                {
                    "type": "assistant_message",
                    "message": "Select or name a client, then send the download request again.",
                }
            )
            return
        try:
            periods = resolve_download_periods(message, session.topbar_periods)
            artifacts = (
                artifacts_from_legacy(plan.params.get("formats"))
                or resolve_download_artifacts(message)
            )
        except DownloadIntentError as exc:
            events.append(
                {
                    "type": "model_error",
                    "code": exc.code,
                    "message": str(exc),
                    "retryable": False,
                }
            )
            return
        receipt = await router._prepare(
            client=client,
            periods=periods,
            artifacts=artifacts,
            source_request_id=interaction_id,
            requested_router="custom",
            router_used="custom",
            approval_mode=session.approval_mode,
        )
        if receipt["approval_status"] == "pending":
            session.pending_task_id = str(receipt["task_id"])
        events.append({"type": receipt["kind"], **receipt})
        return
    if plan.action in {"prompt_format", "prompt_conso"}:
        session.custom_pending_action = plan.action
        session.custom_pending_params = dict(plan.params)
    else:
        session.custom_pending_action = ""
        session.custom_pending_params = {}
    if plan.action not in {
        "message", "status", "client_suggestions", "select_client", "set_period",
        "open_route", "open_reco", "add_client", "prompt_format", "prompt_conso",
    }:
        session.custom_last_action = plan.action
        session.custom_last_params = dict(plan.params)
    events.append(
        {
            "type": "legacy_plan",
            "action": plan.action,
            "message": plan.message,
            "params": plan.params,
            "approval_required": plan.approval_required,
        }
    )
