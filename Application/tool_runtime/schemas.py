from __future__ import annotations

from datetime import date, datetime
from typing import Annotated, Any, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from Application.tool_runtime.artifacts import GST_RETURN_ARTIFACT_KEYS


MODEL_PERIOD_SELECTION_RULE = (
    "Choose exactly one selector: period, from_period with to_period, or periods; never combine them."
)
MODEL_PERIOD_DESCRIPTION = (
    'Preferred for one month. MMYYYY (e.g. "072026" for July 2026). '
    f"{MODEL_PERIOD_SELECTION_RULE} No dashes/slashes."
)
MODEL_FROM_PERIOD_DESCRIPTION = (
    'Start of an inclusive month range in MMYYYY format (e.g. "012026" with to_period "062026"). '
    "Use with to_period; equal endpoints are valid but period is preferred for one month. "
    f"{MODEL_PERIOD_SELECTION_RULE} No dashes/slashes."
)
MODEL_TO_PERIOD_DESCRIPTION = (
    'End of an inclusive month range in MMYYYY format (e.g. "062026" with from_period "012026"). '
    "Use with from_period; equal endpoints are valid but period is preferred for one month. "
    f"{MODEL_PERIOD_SELECTION_RULE} No dashes/slashes."
)
MODEL_PERIODS_DESCRIPTION = (
    'Specific months in MMYYYY format (e.g. ["012026", "032026"]), including non-contiguous months. '
    f"{MODEL_PERIOD_SELECTION_RULE} No dashes/slashes."
)
MODEL_RETURN_ARTIFACTS_DESCRIPTION = (
    "Return artifacts to retrieve. Valid values: "
    + ", ".join(repr(key) for key in GST_RETURN_ARTIFACT_KEYS)
    + "."
)


class StrictSchema(BaseModel):
    model_config = ConfigDict(extra="forbid")


class FlexibleSchema(BaseModel):
    model_config = ConfigDict(extra="allow")


class EmptyInput(StrictSchema):
    pass


class GenericResult(FlexibleSchema):
    ok: bool = True
    message: str = ""


class ClientTarget(StrictSchema):
    kind: Literal["client", "segment", "target", "current_client", "selection"]
    value: str = ""
    client_ids: tuple[str, ...] = ()
    segment_ids: tuple[str, ...] = ()

    @model_validator(mode="after")
    def validate_value(self) -> "ClientTarget":
        if self.kind == "selection":
            if not self.client_ids and not self.segment_ids:
                raise ValueError("Select at least one saved client or segment.")
            return self
        if self.client_ids or self.segment_ids:
            raise ValueError("Mixed target IDs are only valid for selection targets.")
        if self.kind != "current_client" and not self.value.strip():
            raise ValueError("Target value is required.")
        return self


class PeriodSelection(StrictSchema):
    policy: Literal["explicit", "topbar_snapshot", "previous_month", "current_month", "from_month_to_run_date"]
    periods: tuple[
        Annotated[
            str,
            Field(
                pattern=r"^(0[1-9]|1[0-2])20\d{2}$",
                description="GST return period in MMYYYY format.",
                examples=["072026"],
            ),
        ],
        ...,
    ] = ()

    @model_validator(mode="after")
    def validate_periods(self) -> "PeriodSelection":
        if self.policy in {"explicit", "from_month_to_run_date"} and not self.periods:
            raise ValueError("Concrete periods are required for this period policy.")
        return self


class SearchClientsInput(StrictSchema):
    query: str = Field(min_length=1, max_length=160)


class GetClientInput(StrictSchema):
    client_id: str = Field(pattern=r"^cl_[0-9a-f]{32}$")


class ModelClientNameInput(StrictSchema):
    client_name: str = Field(min_length=1, max_length=160)


class PortalStatusInput(StrictSchema):
    target: str = Field(min_length=1, max_length=160)


class ModelDownloadInput(StrictSchema):
    client_name: str = Field(default="", max_length=160)


class SegmentInput(StrictSchema):
    segment: str = Field(min_length=1, max_length=64)


class SetClientSegmentsInput(StrictSchema):
    client_id: str = Field(pattern=r"^cl_[0-9a-f]{32}$")
    segments: tuple[str, ...]


class DownloadGstReturnsInput(StrictSchema):
    target: ClientTarget
    period: PeriodSelection | None = None
    artifacts: tuple[str, ...] = ("gstr2b_json",)
    overwrite_policy: Literal["skip_existing", "replace"] = "skip_existing"
    target_resolution_note: str = Field(default="", max_length=240)

    @field_validator("artifacts")
    @classmethod
    def require_artifacts(cls, value: tuple[str, ...]) -> tuple[str, ...]:
        if not value:
            raise ValueError("At least one return artifact is required.")
        return value


class ReturnsDataInput(StrictSchema):
    """A server-resolved request for managed GST return artifacts."""

    target: ClientTarget
    period: PeriodSelection
    artifacts: tuple[str, ...] = ("gstr2b_json",)

    @field_validator("artifacts")
    @classmethod
    def require_artifacts(cls, value: tuple[str, ...]) -> tuple[str, ...]:
        if not value:
            raise ValueError("At least one return artifact is required.")
        return value


class ReturnArtifactSelectionInput(StrictSchema):
    """Flat target, period, and artifact selection shared by GST return tools."""

    target: str = Field(min_length=1, max_length=160)
    period: str = Field(default="", pattern=r"^(|(?:0[1-9]|1[0-2])20\d{2})$", description=MODEL_PERIOD_DESCRIPTION)
    from_period: str = Field(default="", pattern=r"^(|(?:0[1-9]|1[0-2])20\d{2})$", description=MODEL_FROM_PERIOD_DESCRIPTION)
    to_period: str = Field(default="", pattern=r"^(|(?:0[1-9]|1[0-2])20\d{2})$", description=MODEL_TO_PERIOD_DESCRIPTION)
    periods: tuple[Annotated[str, Field(pattern=r"^(0[1-9]|1[0-2])20\d{2}$")], ...] = Field(
        default=(), description=MODEL_PERIODS_DESCRIPTION
    )
    artifacts: tuple[str, ...] = Field(description=MODEL_RETURN_ARTIFACTS_DESCRIPTION)

    @model_validator(mode="after")
    def validate_flat_selection(self) -> "ReturnArtifactsInput":
        selectors = int(bool(self.period)) + int(bool(self.from_period or self.to_period)) + int(bool(self.periods))
        if selectors != 1:
            raise ValueError("Provide exactly one of period, from_period/to_period, or periods.")
        if bool(self.from_period) != bool(self.to_period):
            raise ValueError("from_period and to_period must be provided together.")
        if not self.artifacts:
            raise ValueError("At least one return artifact is required.")
        return self


class ReturnArtifactsInput(ReturnArtifactSelectionInput):
    """Portal-fetch request for GST return artifacts."""

    overwrite_policy: Literal["skip_existing", "replace"] = "skip_existing"


class ListReturnsInput(ReturnArtifactSelectionInput):
    """Read-only request for GST return artifacts already stored in Fulminate."""


class NoticeSyncInput(StrictSchema):
    target: ClientTarget

    @model_validator(mode="after")
    def require_one_client(self) -> "NoticeSyncInput":
        if self.target.kind not in {"client", "segment", "target"}:
            raise ValueError("Notice sync requires a saved client, segment, or target name.")
        return self


class ProceedingSyncInput(StrictSchema):
    """A month-scoped Appeal or DRC-03 portal sync."""

    target: ClientTarget
    period: PeriodSelection = Field(default_factory=lambda: PeriodSelection(policy="previous_month"))


class ScheduleTaskDateRange(StrictSchema):
    start_date: date
    end_date: date

    @model_validator(mode="after")
    def validate_order(self) -> "ScheduleTaskDateRange":
        if self.start_date > self.end_date:
            raise ValueError("The proceeding start date cannot be after its run date.")
        return self


class ScheduledTaskInput(StrictSchema):
    """One immutable child task in a composite schedule."""

    key: Literal[
        "gstr1_zip", "gstr1_pdf", "gstr2b_json", "gstr2b_excel", "gstr2a_json",
        "gstr3b_json", "gstr3b_pdf", "gstr3b_sysgen_pdf", "fetch_notices",
        "fetch_appeals", "fetch_drc03s",
    ]
    period: PeriodSelection | None = None
    date_range: ScheduleTaskDateRange | None = None
    overwrite_policy: Literal["skip_existing", "replace"] = "skip_existing"

    @model_validator(mode="after")
    def validate_task_period(self) -> "ScheduledTaskInput":
        if self.key == "fetch_notices" and self.period is not None:
            raise ValueError("Basic Notice Sync does not use a period.")
        if self.key != "fetch_notices" and self.period is None:
            raise ValueError("This scheduled task requires a period policy.")
        if self.period and self.period.policy == "from_month_to_run_date" and self.key not in {"fetch_appeals", "fetch_drc03s"}:
            raise ValueError("Only Appeals and DRC-03s can sync from a start month through the run date.")
        if self.date_range is not None and self.key not in {"fetch_appeals", "fetch_drc03s"}:
            raise ValueError("A schedule date range is only valid for Appeals and DRC-03s.")
        return self


class ScheduledTasksInput(StrictSchema):
    """Schedule-only wrapper that executes reviewed GST tasks in order."""

    target: ClientTarget
    # Kept for the durable ScheduleRecord contract; child tasks own their actual periods.
    period: PeriodSelection
    tasks: tuple[ScheduledTaskInput, ...]
    target_resolution_note: str = Field(default="", max_length=240)

    @field_validator("tasks")
    @classmethod
    def require_tasks(cls, value: tuple[ScheduledTaskInput, ...]) -> tuple[ScheduledTaskInput, ...]:
        if not value:
            raise ValueError("Select at least one scheduled task.")
        if len({item.key for item in value}) != len(value):
            raise ValueError("A scheduled task can only be selected once.")
        return value


class ListNoticesInput(StrictSchema):
    """Flat model-facing request for stored Basic Notice data."""

    target: str = Field(min_length=1, max_length=160)
    cursor: str = Field(default="", max_length=512)


class NoticeListInput(StrictSchema):
    target: ClientTarget
    cursor: str = Field(default="", max_length=512)


class NoticeListItemResult(StrictSchema):
    notice_id: str | None = None
    period: str | None = None
    type: str | None = None
    description: str | None = None
    issued_on: str | None = None
    due_on: str | None = None
    due_status: str | None = None
    status_mode: str = "auto_due"
    custom_status: str | None = None
    notice_status: Literal["new", "updated", "seen"]
    follow_up: str | None = None
    follow_up_type: str = "none"
    follow_up_custom_text: str | None = None
    follow_up_due_on: str | None = None
    days_left: int | None = None
    assigned_to: str | None = None
    notes: str | None = None


class ListNoticesResult(StrictSchema):
    client: str
    last_checked_at: str | None = None
    scan_status: Literal["never_checked", "complete", "partial"]
    total: int = Field(ge=0)
    notices: tuple[NoticeListItemResult, ...] = ()
    next_cursor: str | None = None
    agent_next_step: dict[str, Any] | None = None


class McpNoticeListResult(StrictSchema):
    """Compact direct MCP response for a completed stored-notices read."""

    task_id: str = Field(pattern=r"^task_[0-9a-f]{32}$")
    status: Literal["completed"]
    message: str = Field(min_length=1, max_length=1000)
    client: str = Field(min_length=1, max_length=240)
    synced_at: str | None = None
    scan_status: Literal["never_checked", "complete", "partial"]
    total: int = Field(ge=0)
    notices: tuple[NoticeListItemResult, ...] = ()
    next_cursor: str | None = None
    agent_next_step: dict[str, Any]


class OpenReconciliationViewInput(StrictSchema):
    target: ClientTarget
    period: PeriodSelection | None = None
    reconciliation: Literal["purchase_gstr2b", "sales_gstr1", "random", "outward"] = "purchase_gstr2b"


class TaskInput(StrictSchema):
    task_id: str = Field(pattern=r"^task_[0-9a-f]{32}$")


class TaskStatusInput(TaskInput):
    phase_id: str = ""
    member_ref: str = ""
    start: int = Field(default=0, ge=0)
    limit: int = Field(default=100, ge=1, le=500)


class ListTasksInput(StrictSchema):
    limit: int = Field(default=12, ge=1, le=12)
    cursor: str = Field(default="", max_length=64)


class TaskTargetInput(TaskInput):
    client_id: str = Field(pattern=r"^cl_[0-9a-f]{32}$")


class ScheduleCreateInput(StrictSchema):
    name: str = Field(min_length=1, max_length=120)
    tool_name: str = Field(min_length=1, max_length=96)
    target: ClientTarget
    period: PeriodSelection
    arguments: dict[str, Any] = Field(default_factory=dict)
    cron: str = Field(default="", max_length=160)
    trigger_kind: Literal["cron", "date", "manual"] = "cron"
    run_at: datetime | None = None
    timezone: str = "Asia/Kolkata"
    misfire_policy: Literal["skip", "run_once"] = "run_once"
    reminder_enabled: bool = False
    reminder_minutes: Literal[5, 10, 15, 30, 60] = 15


class ScheduleIdInput(StrictSchema):
    schedule_id: str = Field(pattern=r"^sch_[0-9a-f]{32}$")


class ScheduleUpdateInput(ScheduleIdInput):
    expected_revision: int = Field(ge=1)
    name: str | None = Field(default=None, min_length=1, max_length=120)
    cron: str | None = Field(default=None, max_length=160)
    trigger_kind: Literal["cron", "date", "manual"] | None = None
    run_at: datetime | None = None
    timezone: str | None = None
    target: ClientTarget | None = None
    arguments: dict[str, Any] | None = None
    reminder_enabled: bool | None = None
    reminder_minutes: Literal[5, 10, 15, 30, 60] | None = None


class ScheduleDeleteInput(ScheduleIdInput):
    expected_revision: int = Field(ge=1)


class ScheduleAuthorizeInput(ScheduleIdInput):
    expected_revision: int = Field(ge=1)
    dynamic_segment_membership: bool = False


class ScheduleConflictInput(StrictSchema):
    occurrence_id: str = Field(pattern=r"^occ_[0-9a-f]{32}$")
    action: Literal["wait", "stop_and_review", "skip"]


class ScheduleOccurrenceRetryInput(StrictSchema):
    schedule_id: str = Field(pattern=r"^sch_[0-9a-f]{32}$")
    occurrence_id: str = Field(pattern=r"^occ_[0-9a-f]{32}$")


class ModelProfileInput(StrictSchema):
    profile_id: str = Field(min_length=1, max_length=64)


class SetModelProfileInput(StrictSchema):
    profile_id: str = Field(min_length=1, max_length=64)
    provider: Literal["ollama", "openai_compatible", "transformers"]
    model: str = Field(min_length=1, max_length=240)
    role: Literal["tool_router", "reasoner", "summarizer"]
    enabled: bool = True


class ModelNameInput(StrictSchema):
    model: str = Field(min_length=1, max_length=240)
