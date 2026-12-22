from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class ChatActionRecord:
    action: str
    client_display: str = ""
    page_id: str = ""
    username: str = ""
    password: str = ""
