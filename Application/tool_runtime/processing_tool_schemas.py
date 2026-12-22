"""Small, path-free contracts for the existing processing workflows."""
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from Application.tool_runtime.schemas import PeriodSelection, TaskInput


class ProcessingStart(BaseModel):
    model_config = ConfigDict(extra="forbid")
    client_id: str = Field(min_length=1)
    period: PeriodSelection

    @field_validator("period")
    @classmethod
    def explicit_periods(cls, value):
        if value.policy != "explicit" or not value.periods:
            raise ValueError("Choose explicit periods for this processing request.")
        return value


class PurchaseRecoStart(ProcessingStart):
    kind: Literal["purchase_2b", "annual_8a_2b"] = "purchase_2b"
    register_source: Literal["picker", "attachment"] = "picker"

    @model_validator(mode="after")
    def one_financial_year(self):
        from Application.processing.ingestion.periods import period_to_fy

        if self.kind == "annual_8a_2b" and len({period_to_fy(period) for period in self.period.periods}) != 1:
            raise ValueError("Choose periods from one financial year for GSTR 8A vs 2B.")
        return self


class ConsoStart(ProcessingStart):
    return_type: Literal["GSTR1", "GSTR2B", "GSTR3B"]
    validate_flag: bool = Field(default=False, alias="validate")


class ProcessingResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")
    action: Literal["set_columns", "use_available_columns", "answer", "run", "continue", "recheck_returns", "use_selected"]
    answers: dict[str, Any] = Field(default_factory=dict)
    selected_files: list[str] | None = Field(default=None, max_length=10)
    sheet_name: str | None = None
    header_row: int | None = Field(default=None, ge=1)
    data_start_row: int | None = Field(default=None, ge=1, le=1048576)
    column_mapping: dict[str, int] | None = None
    conso_action: str = ""


class ManageTaskInput(TaskInput):
    action: Literal["respond", "cancel"]
    question_id: str = ""
    response: ProcessingResponse | None = None

    @model_validator(mode="after")
    def require_response(self):
        if self.action == "respond" and (self.response is None or not self.question_id):
            raise ValueError("Respond requires the current question_id and a response.action.")
        return self

    @staticmethod
    def validation_message(exc):
        issue = exc.errors(include_input=False, include_context=False, include_url=False)[0]
        location = ".".join(map(str, issue["loc"]))
        if issue["type"] == "extra_forbidden":
            return "Use the fields shown in the current question's reply template."
        if location:
            return f"{location}: {issue['msg']}."
        return issue["msg"].removeprefix("Value error, ")
