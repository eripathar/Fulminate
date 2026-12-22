from __future__ import annotations
from Application.excel_metadata import save_export
from Application.sidecar.notice_paths import export_client_name

import asyncio
import time
import uuid
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Response
from pydantic import BaseModel, ConfigDict, Field

from Application.notices.appeal.repository import JsonApplicationRepository
from Application.notices.refund_status_portal import available_filing_years, scan_refund_status
from Application.resource_coordination import ResourceKey, local_resource_coordinator, resource_busy_detail
from Application.sidecar.notice_paths import reject_request_controlled_notice_root, resolve_notice_root_sync
from Application.sidecar.notice_sync_jobs import _connect
from Application.security.authentication.routes import current_user
from Application.security.authorization.service import require_client_access
from Application.sidecar.security import require_scope
from Application.sidecar.temp_cleanup import temp_directory

router = APIRouter(prefix="/api/refund-status", tags=["refund-status"], dependencies=[Depends(require_scope("ui:ordinary")), Depends(reject_request_controlled_notice_root)])
_JOBS: dict[str, dict[str, Any]] = {}


def _store() -> JsonApplicationRepository:
    return JsonApplicationRepository(lambda client_id, _kind: resolve_notice_root_sync(client_id) / "appeal" / "refund-status-state-v1.json", temp_directory("notice-locks"))


class RefundSyncRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    client_id: str = Field(pattern=r"^cl_[0-9a-f]{32}$")
    session_id: str = ""


async def _checkpoint(job: dict[str, Any]) -> None:
    if job.get("cancelled"):
        raise asyncio.CancelledError()


async def _run(job_id: str, downloader: Any, gstin: str, resource: Any) -> None:
    job, store = _JOBS[job_id], _store()
    try:
        page = getattr(downloader, "page", None)
        years = await available_filing_years(page)
        job["filing_years"] = years
        for index, year in enumerate(years):
            await _checkpoint(job)
            scan = await scan_refund_status(page, year, progress=lambda message: job.update(message=message), checkpoint=lambda: _checkpoint(job))
            store.apply_refund_scan(job["client_id"], gstin, year, {"succeeded": True, "rows": scan.rows, "pages_scanned": scan.pages_scanned})
            job["completed_years"].append(year)
            job["pct"] = round((index + 1) * 100 / len(years)) if years else 100
        job.update(status="done", message="Refund-status check complete.")
    except asyncio.CancelledError:
        job.update(status="ended", message="Refund-status check ended safely.")
    except Exception as exc:
        job.update(status="error", message=str(exc))
    finally:
        job["completed_at"] = time.monotonic()
        await resource.release()


@router.get("")
async def list_refund_status(client_id: str, filter: str = "all", search: str = "", cursor: str = "", user=Depends(current_user)) -> dict[str, Any]:
    require_client_access(user, client_id)
    try:
        return await asyncio.to_thread(_store().list_rows, client_id, "refund", filter_name=filter, search=search, cursor=cursor)
    except ValueError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc


@router.post("/sync")
async def start_sync(payload: RefundSyncRequest, user=Depends(current_user)) -> dict[str, Any]:
    require_client_access(user, payload.client_id)
    return await start_refund_sync(payload)


async def start_refund_sync(payload: RefundSyncRequest) -> dict[str, Any]:
    """Start one refund-status check; callers own client authorization."""
    downloader, session_id, client, gstin, _root, _folder = await _connect(payload)
    resource_key = ResourceKey.portal(client.gst_login_id, "GST")
    resource = await local_resource_coordinator.try_acquire(resource_key)
    if resource is None:
        raise HTTPException(status_code=409, detail=resource_busy_detail(resource_key))
    job_id = str(uuid.uuid4())
    _JOBS[job_id] = {"job_id": job_id, "status": "running", "client_id": payload.client_id, "session_id": session_id, "filing_years": [], "completed_years": [], "pct": 0, "message": "Preparing refund-status check.", "cancelled": False}
    _JOBS[job_id]["task"] = asyncio.create_task(_run(job_id, downloader, gstin, resource))
    return {"job_id": job_id, "status": "started", "session_id": session_id}


@router.get("/sync/{job_id}")
async def sync_status(job_id: str, user=Depends(current_user)) -> dict[str, Any]:
    job = _JOBS.get(job_id)
    if not job:
        raise HTTPException(status_code=404, detail="Refund-status job was not found.")
    require_client_access(user, job["client_id"])
    return {key: value for key, value in job.items() if key != "task"}


@router.post("/sync/{job_id}/end")
async def end_sync(job_id: str, user=Depends(current_user)) -> dict[str, str]:
    job = _JOBS.get(job_id)
    if not job:
        raise HTTPException(status_code=404, detail="Refund-status job was not found.")
    require_client_access(user, job["client_id"])
    job["cancelled"] = True
    return {"status": "ending"}


@router.patch("/read")
async def set_read(payload: dict[str, Any], user=Depends(current_user)) -> dict[str, Any]:
    client_id = str(payload.get("client_id") or "")
    require_client_access(user, client_id)
    arns = [str(value) for value in list(payload.get("arns") or [])]
    if not arns:
        raise HTTPException(status_code=422, detail="Select at least one refund application.")
    return await asyncio.to_thread(_store().set_read, client_id, "refund", arns, bool(payload.get("read", True)))


@router.get("/export")
async def export_refund_status(client_id: str, filter: str = "all", search: str = "", user=Depends(current_user)) -> Response:
    require_client_access(user, client_id)
    page = await asyncio.to_thread(_store().list_rows, client_id, "refund", filter_name=filter, search=search)
    from openpyxl import Workbook
    from openpyxl.styles import Font

    workbook = Workbook(); sheet = workbook.active; sheet.title = "Refund Status"
    headers = ["GSTIN", "ARN", "ARN Date", "Category", "Tax Period", "Jurisdiction Information", "Refund Amount Claimed", "Action/Status"]
    sheet.append(headers)
    for cell in sheet[1]: cell.font = Font(bold=True)
    for row in page["rows"]:
        portal = row["portal"]
        sheet.append([portal.get("gstin", ""), portal.get("arn", ""), portal.get("arn_date", ""), portal.get("category", ""), portal.get("tax_period", ""), portal.get("jurisdiction_information", ""), portal.get("refund_amount_claimed", ""), portal.get("action_status", "")])
    from io import BytesIO
    stream = BytesIO(); save_export(workbook, stream, 'refund', names=(await export_client_name(client_id),))
    return Response(stream.getvalue(), media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet", headers={"Content-Disposition": 'attachment; filename="refund-status.xlsx"'})
