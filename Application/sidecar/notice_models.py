from __future__ import annotations

from typing import Dict, List, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator


class DocumentRecord(BaseModel):
    doc_type: str
    ref_number: str
    issue_date: str
    section: str
    filename: str


class NoticeRecord(BaseModel):
    notice_order_id: str
    gstin: str
    pan: str
    notice_type: str
    issue_date: str
    fy: str
    due: str
    timeline: str
    status: str
    accent: str
    notice_rows: List[DocumentRecord] = Field(default_factory=list)


EditableField = Literal[
    "notice_type", "description", "period", "issue_date", "due_date",
    "status_mode", "custom_status", "follow_up_type", "follow_up_custom_text",
    "follow_up_due_date", "assigned_to", "notes",
    # Legacy overlay keys remain readable so existing notice edits are not lost.
    "status", "timeline", "fy", "due",
]


class EditOverrides(BaseModel):
    status: str | None = None
    timeline: str | None = None
    fy: str | None = None
    issue_date: str | None = None
    due: str | None = None
    notes: str | None = None


class HistoryEntry(BaseModel):
    edit_date: str
    edit_time: str
    daily_sequence: int = Field(ge=1)
    edited_by: str = Field(max_length=40)
    field_name: str
    old_value: str = ""
    new_value: str


class EditOverridesSave(BaseModel):
    overrides: EditOverrides
    edited_by: str = Field(max_length=40)
    new_history: List[HistoryEntry] | None = None


class NoticeEffectiveFieldsRequest(BaseModel):
    gstin: str
    gstin_folder: str = ""
    edited_by: str = Field(min_length=1, max_length=40)
    base_values: Dict[EditableField, str] = Field(default_factory=dict)
    expected_effective_values: Dict[EditableField, str] = Field(default_factory=dict)
    updates: Dict[EditableField, str] = Field(default_factory=dict)

    @field_validator("edited_by")
    @classmethod
    def normalize_editor(cls, value: str) -> str:
        normalized = str(value or "").strip()
        if not normalized:
            raise ValueError("Edited by is required.")
        return normalized


class NoticeEffectiveFieldsResponse(BaseModel):
    gstin: str
    case_id: str
    overrides: Dict[EditableField, str] = Field(default_factory=dict)
    effective_values: Dict[EditableField, str] = Field(default_factory=dict)
    history: List[HistoryEntry] = Field(default_factory=list)


class NoticeOverlaysResponse(BaseModel):
    gstin: str
    cases: Dict[str, Dict[EditableField, str]] = Field(default_factory=dict)


class NoticeReadStateRequest(BaseModel):
    gstin: str
    read: bool
    case_ids: List[str] = Field(default_factory=list, max_length=1000)

    @field_validator("case_ids")
    @classmethod
    def require_case_ids(cls, values: List[str]) -> List[str]:
        normalized = [str(value or "").strip() for value in values if str(value or "").strip()]
        if not normalized:
            raise ValueError("At least one notice is required.")
        return list(dict.fromkeys(normalized))


class NoticeReadStateResponse(BaseModel):
    gstin: str
    states: Dict[str, str | None] = Field(default_factory=dict)


class NoticeAiJobRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    client_id: str = Field(pattern=r"^cl_[0-9a-f]{32}$")
    case_id: str
    operation: Literal["summarize", "redact"]
    scope: Literal["case", "attachment"]
    attachment_path: str | None = None
    force: bool = False


class NoticeAiRevealRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    client_id: str = Field(pattern=r"^cl_[0-9a-f]{32}$")
    case_id: str
    attachment_path: str
    confirmed: bool = False


class NoticeArtifactRecord(BaseModel):
    source_name: str
    source_relative_path: str
    raw_exists: bool = False
    redacted_exists: bool = False
    redaction_key_exists: bool = False
    summary_exists: bool = False
    stale: bool = False
    raw_relative_path: str = ""
    redacted_relative_path: str = ""
    summary_relative_path: str = ""
    updated_at: str = ""
    redaction_counts: Dict[str, int] = Field(default_factory=dict)
    total_replacements: int = 0


class NoticeAiJobResponse(BaseModel):
    job_id: str
    status: str
    operation: str
    scope: str
    case_id: str
    completed: int = 0
    total: int = 0
    percent: int = 0
    message: str = ""
    messages: List[str] = Field(default_factory=list)
    artifacts: List[NoticeArtifactRecord] = Field(default_factory=list)
    errors: List[str] = Field(default_factory=list)
