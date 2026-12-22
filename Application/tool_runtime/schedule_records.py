from __future__ import annotations

from typing import Any, Mapping

from pydantic import Field, field_serializer, field_validator

from Application.tool_runtime.contracts import FrozenContract, _freeze, thaw


class ScheduleRecord(FrozenContract):
    schedule_id: str
    name: str
    tool_ref: str
    target: Mapping[str, Any]
    period: Mapping[str, Any]
    arguments: Mapping[str, Any] = Field(default_factory=dict)
    cron: str
    trigger_kind: str = "cron"
    run_at: str = ""
    timezone: str
    misfire_policy: str
    revision: int
    enabled: bool
    reminder_enabled: bool = False
    reminder_minutes: int = 15
    created_at: str
    updated_at: str
    # L16: empty for schedules saved before owners were recorded; they stay paused.
    owner_id: str = ""

    @field_validator("target", "period", "arguments", mode="after")
    @classmethod
    def freeze_mappings(cls, value):
        return _freeze(value)

    @field_serializer("target", "period", "arguments")
    def serialize_mappings(self, value):
        return thaw(value)
