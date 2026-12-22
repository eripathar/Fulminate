from __future__ import annotations

import hashlib
import json
import uuid
from datetime import datetime, timezone
from types import MappingProxyType
from typing import Any, Literal, Mapping

from pydantic import BaseModel, ConfigDict, Field, field_serializer, field_validator, model_validator

from Application.tool_runtime.task_config import TASK_POLL_INTERVAL_MS

ToolSource = Literal["ui", "chat", "mcp", "schedule", "workflow", "agent"]
ApprovalMode = Literal["ask", "smart", "auto"]
ApprovalDecision = Literal["execute", "require_approval", "deny"]
ExecutionMode = Literal["async_native", "thread_worker", "remote_worker"]
TaskStatus = Literal[
    "working",
    "input_required",
    "completed",
    "failed",
    "cancelled",
]
ReceiptStatus = Literal[
    "working",
    "input_required",
    "completed",
    "failed",
    "cancelled",
]
ApprovalStatus = Literal["not_required", "pending", "approved", "rejected"]


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def new_id(prefix: str) -> str:
    return f"{prefix}_{uuid.uuid4().hex}"


def _freeze(value: Any) -> Any:
    if isinstance(value, Mapping):
        return MappingProxyType({str(key): _freeze(item) for key, item in value.items()})
    if isinstance(value, (list, tuple)):
        return tuple(_freeze(item) for item in value)
    return value


def thaw(value: Any) -> Any:
    if isinstance(value, Mapping):
        return {str(key): thaw(item) for key, item in value.items()}
    if isinstance(value, tuple):
        return [thaw(item) for item in value]
    return value


def canonical_json(value: Any) -> str:
    return json.dumps(thaw(value), ensure_ascii=True, separators=(",", ":"), sort_keys=True)


class FrozenContract(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")


class InteractiveContext(FrozenContract):
    selected_client_id: str = ""
    topbar_periods: tuple[str, ...] = ()


class ApprovalSnapshot(FrozenContract):
    mode: ApprovalMode
    decision: ApprovalDecision
    policy_version: int = Field(ge=1)
    tool_safety_fingerprint: str = Field(min_length=64, max_length=64)
    model_profile: str = Field(default="custom", max_length=96)
    created_at: str


class SubmissionAuthority(FrozenContract):
    source: ToolSource
    approval_mode: ApprovalMode = "ask"
    model_profile: str = Field(default="custom", max_length=96)
    schedule_grant: bool = False
    standing_schedule_grant: bool = False
    approval_expires_at: str = ""
    caller_label: str = Field(default="", max_length=48)
    principal_id: str = Field(default="", max_length=128)


class ToolCallProposal(FrozenContract):
    schema_version: int = 1
    proposal_id: str = Field(default_factory=lambda: new_id("tc"))
    proposal_hash: str = ""
    tool_name: str
    tool_version: int = Field(default=1, ge=1)
    source: ToolSource
    source_request_id: str = ""
    raw_target: str = ""
    raw_period: str = ""
    arguments: Mapping[str, Any] = Field(default_factory=dict)
    context: InteractiveContext | None = None
    created_at: str = Field(default_factory=utc_now)

    @field_validator("arguments", mode="after")
    @classmethod
    def freeze_arguments(cls, value: Any) -> Mapping[str, Any]:
        frozen = _freeze(value or {})
        if not isinstance(frozen, Mapping):
            raise ValueError("Tool arguments must be an object.")
        return frozen

    @field_serializer("arguments")
    def serialize_arguments(self, value: Mapping[str, Any]) -> dict[str, Any]:
        return thaw(value)

    @classmethod
    def create(
        cls,
        *,
        tool_name: str,
        source: ToolSource,
        tool_version: int = 1,
        source_request_id: str = "",
        raw_target: str = "",
        raw_period: str = "",
        arguments: Mapping[str, Any] | None = None,
        context: InteractiveContext | None = None,
    ) -> "ToolCallProposal":
        proposal_id = new_id("tc")
        created_at = utc_now()
        payload = {
            "schema_version": 1,
            "proposal_id": proposal_id,
            "tool_name": str(tool_name),
            "tool_version": int(tool_version),
            "source": source,
            "source_request_id": str(source_request_id),
            "raw_target": str(raw_target),
            "raw_period": str(raw_period),
            "arguments": dict(arguments or {}),
            "context": context.model_dump(mode="json") if context else None,
            "created_at": created_at,
        }
        proposal_hash = hashlib.sha256(canonical_json(payload).encode("utf-8")).hexdigest()
        return cls(**payload, proposal_hash=proposal_hash)

    @property
    def tool_ref(self) -> str:
        return f"{self.tool_name}@{self.tool_version}"


class ResolvedToolTarget(FrozenContract):
    """The exact saved portal identity that a resolved run is allowed to use."""

    client_id: str = Field(pattern=r"^cl_[0-9a-f]{32}$")
    login_id: str = ""
    portal_type: Literal["", "GST", "IT", "TDS"] = ""
    identifier_value: str = ""

    @model_validator(mode="after")
    def validate_portal_binding(self) -> "ResolvedToolTarget":
        if self.login_id and not self.portal_type:
            raise ValueError("A resolved login requires a portal_type.")
        if self.login_id and not self.identifier_value:
            raise ValueError("A resolved login requires its approved portal identifier.")
        return self


class ResolvedToolCall(FrozenContract):
    call_id: str = Field(default_factory=lambda: new_id("call"))
    proposal_id: str
    proposal_hash: str
    tool_name: str
    tool_version: int = Field(ge=1)
    source: ToolSource
    client_ids: tuple[str, ...] = ()
    targets: tuple[ResolvedToolTarget, ...] = ()
    periods: tuple[str, ...] = ()
    arguments: Mapping[str, Any] = Field(default_factory=dict)
    approval_fingerprint: str = ""
    idempotency_key: str = ""
    handler_name: str
    execution_mode: ExecutionMode
    created_at: str = Field(default_factory=utc_now)

    @field_validator("arguments", mode="after")
    @classmethod
    def freeze_arguments(cls, value: Any) -> Mapping[str, Any]:
        frozen = _freeze(value or {})
        if not isinstance(frozen, Mapping):
            raise ValueError("Resolved arguments must be an object.")
        return frozen

    @field_serializer("arguments")
    def serialize_arguments(self, value: Mapping[str, Any]) -> dict[str, Any]:
        return thaw(value)

    @model_validator(mode="after")
    def require_matching_target_authority(self) -> "ResolvedToolCall":
        if self.targets and tuple(target.client_id for target in self.targets) != self.client_ids:
            raise ValueError("Resolved portal targets must exactly match client_ids in order.")
        return self

    @property
    def tool_ref(self) -> str:
        return f"{self.tool_name}@{self.tool_version}"


class DispatchReceipt(FrozenContract):
    task_id: str
    status: ReceiptStatus
    message: str = ""
    approval_status: ApprovalStatus = "not_required"


class TaskRecord(FrozenContract):
    task_id: str
    call_id: str
    tool_ref: str
    source: ToolSource
    caller_label: str = Field(default="", max_length=48)
    principal_id: str = Field(default="", max_length=128)
    status: TaskStatus
    status_message: str = ""
    approval_status: ApprovalStatus = "not_required"
    input_requests: Mapping[str, Any] = Field(default_factory=dict)
    result: Mapping[str, Any] = Field(default_factory=dict)
    error: Mapping[str, Any] = Field(default_factory=dict)
    target_results: tuple[Mapping[str, Any], ...] = ()
    ttl_ms: int | None = None
    poll_interval_ms: int = Field(default=TASK_POLL_INTERVAL_MS, ge=100)
    approval_snapshot: ApprovalSnapshot | None = None
    approved_at: str = ""
    execution_deadline: str = ""
    created_at: str
    last_updated_at: str

    @field_validator("result", mode="after")
    @classmethod
    def freeze_result(cls, value: Any) -> Mapping[str, Any]:
        frozen = _freeze(value or {})
        if not isinstance(frozen, Mapping):
            raise ValueError("Tool result must be an object.")
        return frozen

    @field_serializer("result")
    def serialize_result(self, value: Mapping[str, Any]) -> dict[str, Any]:
        return thaw(value)

    def public_dump(self) -> dict[str, Any]:
        payload = self.model_dump(mode="json", exclude={"approval_snapshot"})
        if self.approval_snapshot is not None:
            payload["approval"] = {
                "mode": self.approval_snapshot.mode,
                "decision": self.approval_snapshot.decision,
                "model_profile": self.approval_snapshot.model_profile,
                "created_at": self.approval_snapshot.created_at,
            }
        return payload
