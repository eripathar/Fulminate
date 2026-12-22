from __future__ import annotations

from collections.abc import Mapping
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

from Application.tool_runtime.contracts import TaskRecord, TaskStatus, ToolSource


class PublicContract(BaseModel):
    model_config = ConfigDict(extra="forbid")


_NON_PUBLIC_RESULT_KEYS = frozenset(
    {
        "authorization",
        "audit_reason",
        "cookie",
        "cookies",
        "credential",
        "credentials",
        "file",
        "file_path",
        "files",
        "login_id",
        "managed_relative_path",
        "output_path",
        "password",
        "path",
        "pwd",
        "resolved_json",
        "secret",
        "session",
        "session_id",
        "token",
        "username",
    }
)


def public_result_summary(value: Any) -> Any:
    """Drop internal transport, credential, session, and filesystem fields."""
    if isinstance(value, Mapping):
        return {
            str(key): public_result_summary(item)
            for key, item in value.items()
            if str(key).strip().lower() not in _NON_PUBLIC_RESULT_KEYS
            and not any(
                marker in str(key).strip().lower()
                for marker in ("password", "token", "cookie")
            )
        }
    if isinstance(value, (list, tuple)):
        return [public_result_summary(item) for item in value]
    return value


class McpErrorV1(PublicContract):
    status: Literal["error"] = "error"
    code: str = Field(min_length=1, max_length=96)
    message: str = Field(min_length=1, max_length=500)
    next_step: str = Field(min_length=1, max_length=500)
    limit: int | None = Field(default=None, ge=1)


class ApprovalTargetV1(PublicContract):
    client_id: str = Field(pattern=r"^cl_[0-9a-f]{32}$")
    client_name: str = Field(min_length=1, max_length=240)
    portal_type: Literal["", "GST", "IT", "TDS"]
    identifier_type: Literal["", "GSTIN", "PAN"]
    identifier_value: str = Field(default="", max_length=32)


class ApprovalReviewV1(PublicContract):
    schema_version: Literal[1] = 1
    source: ToolSource
    requester_label: str = Field(default="", max_length=48)
    tool_title: str = Field(min_length=1, max_length=160)
    tool_ref: str = Field(min_length=1, max_length=128)
    risk: Literal["low", "medium", "high"]
    created_at: str
    expires_at: str
    overwrite_policy: str = Field(default="", max_length=64)
    periods: tuple[str, ...] = ()
    artifact_labels: tuple[str, ...] = ()
    targets: tuple[ApprovalTargetV1, ...] = ()
    target_count: int = Field(ge=0, le=50)
    target_resolution_note: str = Field(default="", max_length=240)


def mcp_safe_review(review: ApprovalReviewV1 | None) -> ApprovalReviewV1 | None:
    """Keep GSTIN/PAN values on the desktop approval surface only."""
    if review is None:
        return None
    return review.model_copy(
        update={
            "targets": tuple(
                target.model_copy(update={"identifier_type": "", "identifier_value": ""})
                for target in review.targets
            )
        }
    )


class ArtifactDescriptorV1(PublicContract):
    artifact_id: str = Field(pattern=r"^artifact_[0-9a-f]{32}$")
    display_name: str = Field(min_length=1, max_length=300)
    artifact_type: str = Field(min_length=1, max_length=96)
    period: str = Field(pattern=r"^(0[1-9]|1[0-2])20\d{2}$")
    client_id: str = Field(pattern=r"^cl_[0-9a-f]{32}$")
    client_name: str = Field(min_length=1, max_length=240)
    portal_type: Literal["GST", "IT", "TDS"]
    identifier_type: Literal["", "GSTIN", "PAN"]
    identifier_value: str = Field(default="", max_length=32)
    mime_type: str = Field(min_length=1, max_length=160)
    byte_size: int = Field(ge=1)
    sha256: str = Field(pattern=r"^[0-9a-f]{64}$")
    modified_at: str
    resource_uri: str = Field(pattern=r"^fulminate://artifacts/artifact_[0-9a-f]{32}$")


def mcp_safe_artifacts(
    artifacts: tuple[ArtifactDescriptorV1, ...],
) -> tuple[ArtifactDescriptorV1, ...]:
    """Keep GSTIN/PAN values in trusted runtime results, never MCP output."""
    return tuple(
        artifact.model_copy(update={"identifier_type": "", "identifier_value": ""})
        for artifact in artifacts
    )


class ActionRequiredV1(PublicContract):
    message: str = Field(min_length=1, max_length=1000)
    next_step: str = Field(min_length=1, max_length=500)
    execution_deadline: str = ""


class AgentNextStepV1(PublicContract):
    instruction: str = Field(min_length=1, max_length=500)
    tool: str = ""
    arguments: dict[str, Any] = Field(default_factory=dict)
    when: Literal["now", "after_user_approval", "after_wait", "after_user_action", "none"] = "none"


class TargetResolutionRequiredV1(PublicContract):
    status: Literal["action_required"] = "action_required"
    detail_status: Literal["target_resolution_required"] = "target_resolution_required"
    message: str = Field(min_length=1, max_length=500)
    candidates: tuple[str, ...] = ()
    agent_next_step: AgentNextStepV1


class TaskOutcomeV1(PublicContract):
    """Compact, lossless grouping of identical per-period item outcomes."""

    client_id: str = Field(pattern=r"^cl_[0-9a-f]{32}$")
    artifact: str = Field(min_length=1, max_length=96)
    status: Literal[
        "queued", "running", "retry_wait", "succeeded", "skipped_existing",
        "unavailable", "failed", "cancelled", "action_required",
    ]
    periods: tuple[str, ...] = ()
    count: int = Field(ge=1)
    error_code: str = Field(default="", max_length=96)
    message: str = Field(default="", max_length=1000)


def grouped_item_outcomes(items: list[Mapping[str, Any]]) -> tuple[TaskOutcomeV1, ...]:
    grouped: dict[tuple[str, str, str, str, str], list[str]] = {}
    for item in items:
        key = (
            str(item.get("client_id", "")),
            str(item.get("artifact", "")),
            str(item.get("status", "")),
            str(item.get("error_code", "")),
            str(item.get("message", ""))[:1000],
        )
        periods = grouped.setdefault(key, [])
        period = str(item.get("period", ""))
        if period and period not in periods:
            periods.append(period)
    return tuple(
        TaskOutcomeV1(
            client_id=client_id,
            artifact=artifact,
            status=status,
            periods=tuple(periods),
            count=len(periods),
            error_code=error_code,
            message=message,
        )
        for (client_id, artifact, status, error_code, message), periods in grouped.items()
    )


def _wants_attachment(result: Mapping[str, Any]) -> bool:
    """Purchase registers and annual Table 8A parts both arrive through CLI tasks attach."""
    questions = result.get("questions", {})
    return isinstance(questions, Mapping) and any(
        isinstance(question, Mapping) and question.get("source") == "attachment" for question in questions.values()
    )


def _next_step(status: TaskStatus, approval_status: str, result: Mapping[str, Any]) -> str:
    if approval_status == "pending":
        return "Approve this request in Fulminate."
    if status == "working" and result.get("action_required"):
        return "Open Fulminate Activity and complete the requested step."
    if status == "input_required" and result.get("question_id"):
        if _wants_attachment(result):
            return "Attach the files with Fulminate CLI tasks attach using the current question ID."
        if "purchase_register" in result.get("questions", {}):
            return "Ask the user to select the purchase register in Fulminate."
        return "Read the current question and submit an answer with manage_task."
    if status in {"working", "input_required"}:
        return "Check this Task again later using its task ID."
    return ""


def _agent_next_step(record: TaskRecord) -> AgentNextStepV1:
    if record.result.get("is_error"):
        return AgentNextStepV1(instruction="Correct the reported problem before retrying.")
    if record.approval_status == "pending":
        return AgentNextStepV1(instruction="Wait for approval in Fulminate, then check this task again.", tool="task_status", arguments={"task_id": record.task_id}, when="after_user_approval")
    if record.status == "working" and record.result.get("action_required"):
        return AgentNextStepV1(instruction="Complete the required action in Fulminate, then check this task again.", tool="task_status", arguments={"task_id": record.task_id}, when="after_user_action")
    if record.status == "input_required" and record.result.get("question_id"):
        if _wants_attachment(record.result):
            return AgentNextStepV1(instruction="Attach the files with Fulminate CLI tasks attach using the current question ID.", when="now")
        if "purchase_register" in record.result.get("questions", {}):
            return AgentNextStepV1(instruction="Ask the user to select the purchase register in Fulminate.",
                                   tool="task_status", arguments={"task_id": record.task_id}, when="after_user_action")
        return AgentNextStepV1(instruction="Read the current question. Ask the user when a decision is needed, then submit the answer with manage_task.",
                               tool="task_status", arguments={"task_id": record.task_id}, when="now")
    if record.status in {"working", "input_required"}:
        return AgentNextStepV1(instruction="Wait briefly, then check this task again.", tool="task_status", arguments={"task_id": record.task_id}, when="after_wait")
    if record.status == "completed":
        return AgentNextStepV1(instruction="No further action is needed.")
    return AgentNextStepV1(instruction="Review the failure details and retry only after correcting the problem.")


class TaskPublicResultV1(PublicContract):
    schema_version: Literal[1] = 1
    task_id: str = Field(pattern=r"^task_[0-9a-f]{32}$")
    status: TaskStatus
    status_message: str = Field(default="", max_length=1000)
    approval_status: Literal["not_required", "pending", "approved", "rejected"]
    input_requests: dict[str, Any] = Field(default_factory=dict)
    result: dict[str, Any] = Field(default_factory=dict)
    error: dict[str, Any] = Field(default_factory=dict)
    target_results: tuple[dict[str, Any], ...] = ()
    next_step: str = Field(default="", max_length=500)
    agent_next_step: AgentNextStepV1 = Field(default_factory=lambda: AgentNextStepV1(instruction="No further action is needed."))
    review: ApprovalReviewV1 | None = None
    safe_summary: dict[str, Any] = Field(default_factory=dict)
    action_required: ActionRequiredV1 | None = None
    outcomes: tuple[TaskOutcomeV1, ...] = ()
    artifacts: tuple[ArtifactDescriptorV1, ...] = ()
    created_at: str
    last_updated_at: str

    @classmethod
    def from_record(
        cls,
        record: TaskRecord,
        review: ApprovalReviewV1 | None = None,
        artifacts: tuple[ArtifactDescriptorV1, ...] = (),
        item_rows: list[Mapping[str, Any]] | None = None,
    ) -> "TaskPublicResultV1":
        supplied_next = record.result.get("agent_next_step")
        next_step = (
            AgentNextStepV1.model_validate(supplied_next)
            if isinstance(supplied_next, Mapping)
            else _agent_next_step(record)
        )
        return cls(
            task_id=record.task_id,
            status=record.status,
            status_message=record.status_message,
            approval_status=record.approval_status,
            input_requests=dict(record.input_requests),
            result=public_result_summary(dict(record.result)),
            error=public_result_summary(dict(record.error)),
            target_results=tuple(public_result_summary(item) for item in record.target_results),
            next_step=_next_step(record.status, record.approval_status, record.result),
            agent_next_step=next_step,
            review=review,
            safe_summary=public_result_summary(dict(record.result)),
            action_required=(
                ActionRequiredV1(
                    message=record.status_message or "This request needs attention in Fulminate.",
                    next_step="Open Fulminate Activity and complete the requested step, then retry.",
                    execution_deadline=record.execution_deadline,
                )
                if record.status == "working" and record.result.get("action_required")
                else None
            ),
            outcomes=grouped_item_outcomes(item_rows or []),
            artifacts=artifacts,
            created_at=record.created_at,
            last_updated_at=record.last_updated_at,
        )


class TaskListPublicResultV1(PublicContract):
    schema_version: Literal[1] = 1
    tasks: tuple[TaskPublicResultV1, ...] = ()
    next_cursor: str = ""


def mcp_error(*, code: str, message: str, next_step: str) -> dict[str, Any]:
    return McpErrorV1(code=code, message=message, next_step=next_step).model_dump(
        mode="json", exclude_none=True
    )
