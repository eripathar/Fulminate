from __future__ import annotations

import asyncio
from datetime import date
from typing import Any

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import Response
from pydantic import BaseModel, ConfigDict, Field, model_validator

from Application.notices.notice_repository import NoticeSelection
from Application.sidecar.notice_export import build_notice_export
from Application.sidecar.notice_paths import create_client_notice_repository, export_client_name, open_target_path, reject_request_controlled_notice_root, resolve_notice_root
from Application.sidecar.security import require_scope
from Application.security.authentication.routes import current_user
from Application.security.authorization.service import require_client_access
from Application.sidecar.routes.notices import _require_client

router = APIRouter(
    prefix="/api/notices", tags=["notices-files"],
    dependencies=[Depends(require_scope("ui:ordinary")), Depends(reject_request_controlled_notice_root)],
)
_STORE = create_client_notice_repository()


class ClientRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    client_id: str = Field(pattern=r"^cl_[0-9a-f]{32}$")


class ExportRequest(ClientRequest):
    notice_keys: list[str] = Field(default_factory=list, max_length=1000)
    filter: str = ""

    @model_validator(mode="after")
    def exactly_one(self) -> "ExportRequest":
        if bool(self.notice_keys) == bool(self.filter):
            raise ValueError("Choose notice_keys or a filter, but not both.")
        return self


@router.post("/open-folder")
@router.post("/open-active-folder")
async def open_folder(req: ClientRequest, user=Depends(current_user)) -> dict[str, Any]:
    await _require_client(req.client_id)
    require_client_access(user, req.client_id)
    root = await resolve_notice_root(req.client_id)
    root.mkdir(parents=True, exist_ok=True)
    try:
        open_target_path(root)
    except Exception as exc:
        raise HTTPException(status_code=500, detail="Could not open the Notices folder.") from exc
    return {"opened": True}


@router.post("/export")
async def export_notices(req: ExportRequest, user=Depends(current_user)) -> Response:
    client = await _require_client(req.client_id)
    require_client_access(user, req.client_id)
    selection = NoticeSelection(tuple(req.notice_keys), req.filter)
    records = await asyncio.to_thread(_STORE.build_export, req.client_id, selection)
    workbook = await asyncio.to_thread(build_notice_export, records, client_name=await export_client_name(req.client_id, client))
    filename = f"GST_Notices_Orders_{date.today():%Y%m%d}.xlsx"
    return Response(
        content=workbook, media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )
