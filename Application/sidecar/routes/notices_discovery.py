from __future__ import annotations

from Application.storage_paths import app_data_root

import asyncio
from typing import Any

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field, model_validator

from Application.notices.notice_state_repository import (
    NoticeStateError,
    NoticeStateRepository,
    StaleNoticeRevisionError,
    discovery_lock,
)
from Application.security.authentication.routes import current_user
from Application.sidecar.client_access import authorize_client
from Application.sidecar.config import resolve_app_root
from Application.tool_runtime.client_directory import ClientDirectory, ClientResolutionError

router = APIRouter(prefix="/api/notices/discovery", tags=["notices-discovery"])


class ReviewRequest(BaseModel):
    client_id: str = Field(pattern=r"^cl_[0-9a-f]{32}$")
    expected_revision: int = Field(ge=0)
    entry_ids: list[str] = Field(default_factory=list, max_length=1000)
    review_all_current: bool = False

    @model_validator(mode="after")
    def require_one_selection(self) -> "ReviewRequest":
        if bool(self.entry_ids) == bool(self.review_all_current):
            raise ValueError("Choose entry_ids or review_all_current, but not both.")
        return self


def _repository() -> NoticeStateRepository:
    return NoticeStateRepository(app_data_root() / "notices" / "discovery")


async def _require_client(user, client_id: str) -> None:
    try:
        await ClientDirectory().by_id(client_id)
    except ClientResolutionError as exc:
        raise HTTPException(status_code=404, detail="Saved client was not found.") from exc
    await authorize_client(user, client_id)


@router.get("")
async def get_discovery(client_id: str, user=Depends(current_user)) -> dict[str, Any]:
    await _require_client(user, client_id)
    try:
        state, recovered = await asyncio.to_thread(_repository().load, client_id)
    except NoticeStateError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    result = dict(state)
    result["state_recovered"] = recovered
    return result


@router.post("/review")
async def mark_discovery_reviewed(payload: ReviewRequest, user=Depends(current_user)) -> dict[str, Any]:
    await _require_client(user, payload.client_id)
    try:
        async with discovery_lock(payload.client_id):
            state, reviewed_count, reviewed_at = await asyncio.to_thread(
                _repository().mark_reviewed,
                payload.client_id,
                expected_revision=payload.expected_revision,
                entry_ids=tuple(payload.entry_ids),
                review_all=payload.review_all_current,
            )
    except StaleNoticeRevisionError as exc:
        raise HTTPException(
            status_code=409,
            detail="Notices changed since this page was loaded; review again.",
        ) from exc
    except NoticeStateError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    return {
        "reviewed_count": reviewed_count,
        "revision": state["revision"],
        "reviewed_at": reviewed_at,
    }
