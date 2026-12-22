from __future__ import annotations

from dataclasses import dataclass, field
from typing import Literal

from pydantic import BaseModel

from Application.tool_runtime.contracts import ExecutionMode, ToolSource

ToolEffect = Literal["read", "write"]
ToolRisk = Literal["low", "medium", "high", "restricted"]
ToolLifecycle = Literal["draft", "active", "deprecated", "blocked", "sunset"]
ApprovalPolicy = Literal["never", "interactive_policy", "always", "grant_required", "blocked"]
ToolPermission = Literal["allow", "ask", "off"]
IdempotencyPolicy = Literal["none", "deduplicate_running", "deduplicate_completed", "resume_partial", "occurrence"]

MCP_FIXED_ALLOW_TOOLS = frozenset({"get_fulminate_status"})
_MCP_DEFAULT_ALLOW_TOOLS = MCP_FIXED_ALLOW_TOOLS | {"list_tasks", "task_status", "manage_task"}


def effective_mcp_permission(tool_name: str, saved_permission: str | None) -> str:
    if tool_name in MCP_FIXED_ALLOW_TOOLS:
        return "allow"
    if saved_permission is not None:
        return saved_permission
    return "allow" if tool_name in _MCP_DEFAULT_ALLOW_TOOLS else "off"


@dataclass(frozen=True)
class ToolRef:
    name: str
    version: int = 1

    def __str__(self) -> str:
        return f"{self.name}@{self.version}"


@dataclass(frozen=True)
class ToolDefinition:
    ref: ToolRef
    title: str
    description: str
    input_model: type[BaseModel]
    result_model: type[BaseModel]
    effect: ToolEffect
    risk: ToolRisk = "low"
    lifecycle: ToolLifecycle = "active"
    allowed_sources: frozenset[ToolSource] = field(
        default_factory=lambda: frozenset({"ui", "chat", "mcp", "schedule", "workflow", "agent"})
    )
    required_modules: tuple[str, ...] = ()
    approval_policy: ApprovalPolicy = "never"
    idempotency_policy: IdempotencyPolicy = "none"
    execution_mode: ExecutionMode = "async_native"
    handler_name: str = ""
    aliases: tuple[str, ...] = ()
    examples: tuple[str, ...] = ()
    sensitive_fields: tuple[str, ...] = ()
    supports_batch: bool = False
    auto_approval_eligible: bool = False
    model_visible: bool = False
    model_input_model: type[BaseModel] | None = None
    model_intent_terms: tuple[str, ...] = ()
    portal_type: Literal["", "GST", "IT", "TDS"] = ""
    requires_portal_login: bool = False
    default_permission: ToolPermission = "allow"
    replacement: str = ""

    @property
    def mcp_default_permission(self) -> ToolPermission:
        return "allow" if self.ref.name in _MCP_DEFAULT_ALLOW_TOOLS else "off"

    @property
    def public_name(self) -> str:
        return self.ref.name

    @property
    def is_advertised(self) -> bool:
        return self.lifecycle in {"active", "deprecated"}
