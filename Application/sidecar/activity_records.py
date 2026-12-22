from __future__ import annotations

import re
from collections import deque
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any, Awaitable, Callable, Optional

from Application.tool_runtime.public_contracts import ApprovalReviewV1, TaskOutcomeV1

Action = Callable[..., Any | Awaitable[Any]]

_PRIVATE_IDENTIFIER_PATTERNS = (
    re.compile(r"\b\d{2}[A-Z]{5}\d{4}[A-Z][A-Z0-9]Z[A-Z0-9]\b", re.IGNORECASE),
    re.compile(r"\b[A-Z]{5}\d{4}[A-Z]\b", re.IGNORECASE),
    re.compile(r"\b[A-Z]{4}\d{5}[A-Z]\b", re.IGNORECASE),
)


def mcp_source_label(value: object) -> str:
    """Return a fixed display label that cannot carry prompt-like text."""
    raw = re.sub(r"[^A-Za-z0-9._-]+", "", str(value or ""))
    client = f"{raw[:15]}…" if len(raw) > 15 else raw
    return f"MCP · {client or 'unknown'}"


def _now() -> str:
    return datetime.now().isoformat(timespec="seconds")


def _safe_public_text(value: object) -> str:
    text = str(value or "")
    for pattern in _PRIVATE_IDENTIFIER_PATTERNS:
        text = pattern.sub("[identifier]", text)
    return text


@dataclass
class _Activity:
    activity_id: str
    source_type: str
    source_job_id: str
    client_gstin: str
    client_id: str
    portal_type: str
    safe_client_label: str
    source_label: str
    title: str
    status: str
    percent: int
    latest_message: str
    workspace_owner: str = ""
    starter: str = ""  # L4: the person who started this job, when recorded.
    messages: deque[str] = field(default_factory=lambda: deque(maxlen=100))
    started_at: str = field(default_factory=_now)
    updated_at: str = field(default_factory=_now)
    completed_at: str = ""
    cancel: Optional[Action] = None
    approve: Optional[Action] = None
    reject: Optional[Action] = None
    retry: Optional[Action] = None
    open_file: Optional[Action] = None
    open_folder: Optional[Action] = None
    approval_review: ApprovalReviewV1 | None = None
    outcomes: tuple[TaskOutcomeV1, ...] = ()


@dataclass
class _Notification:
    notification_id: int
    activity_id: str
    client_gstin: str
    client_id: str
    portal_type: str
    safe_client_label: str
    source_label: str
    event_type: str
    title: str
    message: str
    severity: str
    created_at: str = field(default_factory=_now)
    read: bool = False
    task_id: str = ""
    workspace_owner: str = ""
    starter: str = ""
    source_type: str = ""  # Kept so access is checked even after the card is cleared.

