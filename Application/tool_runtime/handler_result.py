from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Literal

HandlerStatus = Literal[
    "succeeded", "completed_with_issues", "failed", "action_required", "cancelled"
]


@dataclass(frozen=True)
class HandlerResult:
    status: HandlerStatus
    message: str = ""
    result: dict[str, Any] = field(default_factory=dict)
    error_code: str = ""
    retryable: bool = False
