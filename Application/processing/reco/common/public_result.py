"""Shared path-free reconciliation results; native artifacts remain internal."""
from __future__ import annotations

from pydantic import BaseModel, ConfigDict, Field, JsonValue, RootModel, model_validator

from Application.business_records.output_records import OutputDescriptor
from Application.business_records.public_projection import public_business_value
from Application.processing.core.contracts import RecoBusinessData, RecoResult

class RecoPublicReview(RootModel[dict[str, JsonValue]]):
    @model_validator(mode="before")
    @classmethod
    def project_resources(cls, value):
        return public_business_value(value)


class RecoPublicSummary(RecoPublicReview):
    """Workflow-owned counter names stay intact, including status/tier maps."""


class RecoPublicData(RecoBusinessData):
    model_config = ConfigDict(extra="forbid")
    summary: RecoPublicSummary = Field(default_factory=lambda: RecoPublicSummary({}))
    review_state: RecoPublicReview = Field(default_factory=lambda: RecoPublicReview({}))
    details: RecoPublicReview = Field(default_factory=lambda: RecoPublicReview({}))
    outputs: list[OutputDescriptor] = Field(default_factory=list)




class RecoPublicResult(BaseModel):
    model_config = ConfigDict(extra="forbid")
    stage: str = "reco"
    status: str
    data: RecoPublicData | None = None
    message: str = ""
    errors: list[str] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)
    reason_codes: list[str] = Field(default_factory=list)
    available_actions: list[str] = Field(default_factory=list)
    outputs: list[OutputDescriptor] = Field(default_factory=list)
    artifacts: list[OutputDescriptor] = Field(default_factory=list)

    @model_validator(mode="before")
    @classmethod
    def project_messages(cls, value):
        value = dict(value)
        for key in ("message", "errors", "warnings"):
            if key in value:
                value[key] = public_business_value(value[key], diagnostic=True)
        return value


def public_reco_result(payload: dict, outputs: list[dict] = ()) -> dict:
    data = payload.get("data")
    public_data = None
    if isinstance(data, dict):
        native = RecoResult.model_validate(data)
        public_data = {**native.model_dump(mode="json", exclude={"output_path", "output_artifact"}),
                       "outputs": list(outputs)}
    status = str(payload.get("status") or "")
    # Exceptions are runtime text, not a business outcome. Preserve all completed
    # business values while giving failures one stable, transport-neutral message.
    message = str(payload.get("message") or "")
    if status in {"failed", "error"}:
        message = "Reconciliation could not finish. Review the selected inputs."
    return RecoPublicResult(status=status, data=public_data, message=message,
                            errors=[message] if payload.get("errors") else [],
                            warnings=list(payload.get("warnings") or []),
                            reason_codes=list(payload.get("reason_codes") or []),
                            available_actions=list(payload.get("available_actions") or []),
                            outputs=list(outputs), artifacts=list(outputs)).model_dump(mode="json")
