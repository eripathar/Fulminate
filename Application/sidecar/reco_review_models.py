from __future__ import annotations

from typing import Any

from pydantic import BaseModel, Field


class RecoReviewPageResponse(BaseModel):
    phase_id: str
    scope: str
    start: int
    limit: int
    total: int
    rows: list[dict[str, Any]] = Field(default_factory=list)


class RecoReviewGroupMembersResponse(BaseModel):
    scope: str
    member_ref: str
    start: int
    limit: int
    total: int
    rows: list[dict[str, Any]] = Field(default_factory=list)


__all__ = ["RecoReviewGroupMembersResponse", "RecoReviewPageResponse"]
