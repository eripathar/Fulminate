from __future__ import annotations

from typing import Dict, Mapping, Sequence

from Application.business_records.chat_action_records import ChatActionRecord
from Application.business_workflows.client_records_workflow import client_display_name
from Application.processing.clients.folders import extract_gstin_from_folder


def resolve_chat_client_display(
    payload: Dict[str, object],
    clients: Sequence[dict],
    client_display_to_folder: Mapping[str, str],
) -> str:
    requested_client = str(payload.get("client") or "").strip()
    if requested_client:
        return requested_client

    requested_gstin = str(payload.get("gstin") or "").strip().upper()
    if not requested_gstin:
        return ""

    for client in clients:
        client_gstin = str(client.get("gstin") or "").strip().upper()
        if client_gstin == requested_gstin:
            return client_display_name(client)

    for display_value, folder in client_display_to_folder.items():
        folder_gstin = (extract_gstin_from_folder(folder) or "").strip().upper()
        if folder_gstin == requested_gstin:
            return str(display_value)
    return ""


def build_chat_action_record(
    action: str,
    payload: Dict[str, object],
    *,
    clients: Sequence[dict],
    client_display_to_folder: Mapping[str, str],
) -> ChatActionRecord:
    if action == "login":
        return ChatActionRecord(
            action=action,
            client_display=resolve_chat_client_display(payload, clients, client_display_to_folder),
        )
    if action == "navigate":
        return ChatActionRecord(action=action, page_id=str(payload.get("page_id") or "").strip())
    if action == "new_client_prepare":
        return ChatActionRecord(
            action=action,
            username=str(payload.get("username") or "").strip(),
            password=str(payload.get("password") or "").strip(),
        )
    return ChatActionRecord(action=action)
