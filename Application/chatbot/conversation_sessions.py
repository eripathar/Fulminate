from __future__ import annotations

import asyncio
import hashlib
import json
from dataclasses import dataclass, field
from typing import Any
from uuid import uuid4

from Application.chatbot.conversation_contracts import ConversationCreate, ConversationTurn


def _id(prefix: str) -> str:
    return f"{prefix}_{uuid4().hex}"


def request_hash(turn: ConversationTurn) -> str:
    payload = turn.model_dump(mode="json")
    encoded = json.dumps(payload, sort_keys=True, separators=(",", ":"), ensure_ascii=True)
    return hashlib.sha256(encoded.encode("utf-8")).hexdigest()


@dataclass
class PendingResponse:
    response_id: str
    kind: str
    interaction_id: str
    context_revision: int
    payload: dict[str, Any]


@dataclass
class ConversationSession:
    conversation_id: str
    panel_instance_id: str
    generation: int
    assistant_mode: str
    approval_mode: str
    client_id: str = ""
    context_revision: int = 0
    topbar_periods: tuple[str, ...] = ()
    history: list[dict[str, str]] = field(default_factory=list)
    turn_results: dict[str, tuple[str, dict[str, Any]]] = field(default_factory=dict)
    pending: PendingResponse | None = None
    pending_task_id: str = ""
    custom_pending_action: str = ""
    custom_pending_params: dict[str, Any] = field(default_factory=dict)
    custom_last_action: str = ""
    custom_last_params: dict[str, Any] = field(default_factory=dict)
    active_turn: bool = False
    lock: asyncio.Lock = field(default_factory=asyncio.Lock)


class ConversationSessionStore:
    def __init__(self) -> None:
        self._sessions: dict[str, ConversationSession] = {}
        self._panels: dict[str, ConversationSession] = {}
        self._lock = asyncio.Lock()

    async def create(self, request: ConversationCreate) -> ConversationSession:
        async with self._lock:
            current = self._panels.get(request.panel_instance_id)
            if current and current.generation == request.generation:
                return current
            session = ConversationSession(
                conversation_id=_id("conv"),
                panel_instance_id=request.panel_instance_id,
                generation=request.generation,
                assistant_mode=request.assistant_mode,
                approval_mode=request.approval_mode,
                client_id=request.selected_client_id,
                topbar_periods=request.topbar_periods,
            )
            self._panels[request.panel_instance_id] = session
            self._sessions[session.conversation_id] = session
            return session

    async def get(self, conversation_id: str) -> ConversationSession | None:
        async with self._lock:
            return self._sessions.get(conversation_id)

    async def delete(self, conversation_id: str, generation: int) -> None:
        async with self._lock:
            session = self._sessions.get(conversation_id)
            if session is None or session.generation != generation:
                return
            self._sessions.pop(conversation_id, None)
            current = self._panels.get(session.panel_instance_id)
            if current is session:
                self._panels.pop(session.panel_instance_id, None)
