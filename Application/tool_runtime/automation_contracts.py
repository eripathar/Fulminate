from __future__ import annotations

from typing import Any, Literal, Mapping

from pydantic import Field

from Application.tool_runtime.contracts import FrozenContract

AgentStopReason = Literal[
    "completed",
    "approval_required",
    "task_pending",
    "no_tool_proposed",
    "maximum_steps",
    "timeout",
    "tool_forbidden",
    "invalid_model_output",
    "cancelled",
    "failed",
]


class WorkflowStep(FrozenContract):
    step_id: str
    tool_ref: str
    arguments: Mapping[str, Any] = Field(default_factory=dict)
    continue_on_failure: bool = False


class WorkflowDefinition(FrozenContract):
    workflow_ref: str
    title: str
    steps: tuple[WorkflowStep, ...]


class WorkflowRun(FrozenContract):
    workflow_task_id: str
    workflow_ref: str
    status: str
    current_step: int = 0
    task_ids: tuple[str, ...] = ()
    message: str = ""


class AgentDefinition(FrozenContract):
    agent_ref: str
    title: str
    model_profile_id: str
    tool_allowlist: tuple[str, ...]
    maximum_steps: int = Field(default=8, ge=1, le=32)
    timeout_seconds: int = Field(default=120, ge=5, le=1800)
    stop_on_approval: bool = True


class AgentRun(FrozenContract):
    agent_task_id: str
    agent_ref: str
    status: str
    step_count: int = 0
    task_ids: tuple[str, ...] = ()
    stop_reason: AgentStopReason
    message: str = ""


class ModelBundle(FrozenContract):
    bundle_ref: str
    provider_profile: Mapping[str, Any]
    prompt_template: str
    codec: str
    lora_metadata: Mapping[str, Any] = Field(default_factory=dict)
    training_manifest: Mapping[str, Any] = Field(default_factory=dict)
    evaluation_version: str
