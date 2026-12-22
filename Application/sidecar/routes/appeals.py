from __future__ import annotations
from Application.excel_metadata import save_export
from Application.sidecar.notice_paths import export_client_name

import asyncio
import calendar
import time
import uuid
from datetime import date
from io import BytesIO
from typing import Any, Literal

from fastapi import APIRouter, Depends, HTTPException, Response
from pydantic import BaseModel, ConfigDict, Field, model_validator

from Application.notices.appeal.portal import check_my_applications
from Application.notices.appeal.repository import APPLICATION_TYPES, ApplicationType, JsonApplicationRepository
from Application.notices.appeal.matrix import build_extended_matrix, validate_matrix_items
from Application.notices.notice_repository import NoticeRevisionError
from Application.resource_coordination import ResourceKey, local_resource_coordinator, resource_busy_detail
from Application.sidecar.notice_sync_jobs import _connect
from Application.sidecar.notice_paths import reject_request_controlled_notice_root, resolve_notice_root_sync
from Application.sidecar.folder_open import open_path_in_front
from Application.sidecar.models import DownloadsMatrixResponse
from Application.sidecar.security import require_scope
from Application.sidecar.temp_cleanup import temp_directory
from Application.security.authentication.routes import current_user
from Application.security.authorization.service import require_client_access
from Application.sidecar.client_access import authorize_client, require_owned

router = APIRouter(prefix="/api/appeals", tags=["appeals"], dependencies=[Depends(require_scope("ui:ordinary")), Depends(reject_request_controlled_notice_root)])
_JOBS: dict[str, dict[str, Any]] = {}


def _store() -> JsonApplicationRepository:
    return JsonApplicationRepository(lambda client_id, kind: resolve_notice_root_sync(client_id) / "appeal" / f"{kind}-state-v1.json", temp_directory("notice-locks"))


class SyncRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    client_id: str = Field(pattern=r"^cl_[0-9a-f]{32}$")
    session_id: str = ""
    application_type: Literal["appeal", "drc03"]
    months: list[str] = Field(default_factory=list, max_length=240)
    start_date: date | None = None
    end_date: date | None = None

    @model_validator(mode="after")
    def validate_selection(self) -> "SyncRequest":
        if bool(self.start_date) != bool(self.end_date):
            raise ValueError("Choose both a start date and an end date for an application range.")
        if self.months and self.start_date:
            raise ValueError("Choose either months or one application date range.")
        if self.start_date and self.start_date > self.end_date:
            raise ValueError("The application start date cannot be after the end date.")
        return self


class MatrixItem(BaseModel):
    model_config = ConfigDict(extra="forbid")
    period: str = Field(pattern=r"^\d{6}$")
    column_key: str = Field(min_length=1, max_length=80)


class MatrixSyncRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    client_id: str = Field(pattern=r"^cl_[0-9a-f]{32}$")
    session_id: str = ""
    conflict_action: Literal["skip", "overwrite"] = "skip"
    items: list[MatrixItem] = Field(default_factory=list, max_length=240)


class MatrixExportRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    client_id: str = Field(pattern=r"^cl_[0-9a-f]{32}$")
    items: list[MatrixItem] = Field(default_factory=list, max_length=240)


class EditRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    client_id: str = Field(pattern=r"^cl_[0-9a-f]{32}$")
    expected_edit_revision: int = Field(ge=0)
    edited_by: str = Field(min_length=1, max_length=120)
    updates: dict[str, str]


class ReadRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    client_id: str = Field(pattern=r"^cl_[0-9a-f]{32}$")
    arn_rfns: list[str] = Field(min_length=1, max_length=1000)
    read: bool


def _month_bounds(month: str) -> tuple[date, date]:
    try:
        year, value = (int(part) for part in month.split("-"))
        return date(year, value, 1), date(year, value, calendar.monthrange(year, value)[1])
    except Exception as exc:
        raise HTTPException(status_code=422, detail="Months must be YYYY-MM values.") from exc


async def _run(job_id: str, downloader: Any, gstin: str, resource: Any) -> None:
    job = _JOBS[job_id]
    store = _store()
    try:
        if job.get("date_range"):
            start, end = job["date_range"]
            job["message"] = f"Checking {start.isoformat()} to {end.isoformat()}"
            scan = await check_my_applications(
                downloader, gstin, job["application_type"], start, end,
                progress=lambda message: job.update(message=message), checkpoint=lambda: _checkpoint(job),
            )
            store.apply_range_scan(job["client_id"], gstin, job["application_type"], start, end, {
                "succeeded": True, "rows": scan.rows, "pages_scanned": scan.pages_scanned,
            })
            job["completed_months"].append(start.strftime("%Y-%m"))
            job["pct"] = 100
            job["status"] = "done"
            job["message"] = "Application status check complete."
            return
        for index, month in enumerate(job["months"]):
            if job.get("cancelled"):
                job["status"] = "ended"
                return
            await _recheck_access(job)
            start, end = _month_bounds(month)
            job["message"] = f"Checking {month}"
            scan = await check_my_applications(downloader, gstin, job["application_type"], start, end, progress=lambda message: job.update(message=message), checkpoint=lambda: _checkpoint(job))
            store.apply_month_scan(job["client_id"], gstin, job["application_type"], month, {"succeeded": True, "rows": scan.rows, "pages_scanned": scan.pages_scanned})
            job["completed_months"].append(month)
            job["pct"] = round((index + 1) * 100 / len(job["months"]))
        job["status"] = "done"
        job["message"] = "Application status check complete."
    except asyncio.CancelledError:
        job["status"] = "ended"
        job["message"] = "Application status check ended safely."
    except Exception as exc:
        job["status"] = "error"
        job["message"] = str(exc)
    finally:
        job["completed_at"] = time.monotonic()
        await resource.release()


async def _run_matrix(job_id: str, downloader: Any, gstin: str, resource: Any) -> None:
    job = _JOBS[job_id]
    store = _store()
    try:
        for index, (month, column) in enumerate(job["items"]):
            if job.get("cancelled"):
                job["status"] = "ended"
                job["message"] = "Selected checks ended safely."
                return
            await _recheck_access(job)
            kind = column.application_type
            assert kind is not None
            existing = store.list_rows(job["client_id"], kind).get("months", {}).get(f"{month[2:]}-{month[:2]}", {})
            if job["conflict_action"] == "skip" and existing.get("scan_status") == "succeeded":
                job["skipped"] += 1
                job["completed_items"].append(f"{month}:{column.key}")
                continue
            start, end = _month_bounds(f"{month[2:]}-{month[:2]}")
            job["message"] = f"Checking {month} | {column.group_label} {column.label}"
            scan = await check_my_applications(
                downloader, gstin, kind, start, end,
                progress=lambda message: job.update(message=message),
                checkpoint=lambda: _checkpoint(job),
            )
            store.apply_month_scan(job["client_id"], gstin, kind, f"{month[2:]}-{month[:2]}", {
                "succeeded": True, "rows": scan.rows, "pages_scanned": scan.pages_scanned,
            })
            job["completed_items"].append(f"{month}:{column.key}")
            job["pct"] = round((index + 1) * 100 / len(job["items"]))
        job["status"] = "done"
        job["message"] = "Selected status checks complete."
    except asyncio.CancelledError:
        job["status"] = "ended"
        job["message"] = "Selected checks ended safely."
    except Exception as exc:
        job["status"] = "error"
        job["message"] = str(exc)
        job.setdefault("errors", []).append(str(exc))
    finally:
        job["completed_at"] = time.monotonic()
        await resource.release()


async def _recheck_access(job: dict[str, Any]) -> None:
    # By design (L5): access is rechecked at each month boundary, so a month in progress
    # finishes and the next one does not start once the starter loses the client.
    # Reads the starter's current account, role and grants, not the identity captured at start.
    from Application.tool_runtime.principal_access import human_principal, load_principal_access

    access = await asyncio.to_thread(load_principal_access, human_principal(job.get("owner", "")))
    if access is None or not access.allows((job["client_id"],)):
        raise PermissionError("Access to this client was removed, so the remaining months were not checked.")


async def _checkpoint(job: dict[str, Any]) -> None:
    if job.get("cancelled"):
        raise asyncio.CancelledError()


@router.get("")
async def list_applications(client_id: str, application_type: Literal["appeal", "drc03"], filter: str = "all", search: str = "",
                            user=Depends(current_user)) -> dict[str, Any]:
    await authorize_client(user, client_id)
    try:
        return await asyncio.to_thread(_store().list_rows, client_id, application_type, filter_name=filter, search=search)
    except ValueError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc


@router.get("/matrix", response_model=DownloadsMatrixResponse)
async def appeals_matrix(client_id: str, user=Depends(current_user)) -> DownloadsMatrixResponse:
    try:
        require_client_access(user, client_id)
        appeal_page = await asyncio.to_thread(_store().list_rows, client_id, "appeal")
        drc03_page = await asyncio.to_thread(_store().list_rows, client_id, "drc03")
        from Application.processing.clients.identity import resolve_client_identity
        from Application.sidecar.config import resolve_app_root, resolve_default_download_dir
        from Application.sidecar.notice_paths import _has_reparse_or_symlink
        from Application.tool_runtime.client_directory import ClientDirectory
        downloads = resolve_default_download_dir(resolve_app_root()).resolve()
        saved_client = ClientDirectory().by_id_sync(client_id)
        identity = resolve_client_identity(downloads, gstin=saved_client.gstin)
        client_dir = downloads / (identity.gstin_folder or saved_client.gstin)
        if _has_reparse_or_symlink(downloads, client_dir) or not client_dir.resolve().is_relative_to(downloads):
            raise HTTPException(status_code=403, detail="The selected client folder is not available.")
        folder = client_dir.name
        from Application.sidecar.annual_8a_matrix import add_table8a_column
        return DownloadsMatrixResponse.model_validate(add_table8a_column(build_extended_matrix(
            gstin_folder=folder, appeal_page=appeal_page, drc03_page=drc03_page,
        ), client_dir))
    except ValueError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc


@router.post("/sync")
async def start_sync(payload: SyncRequest, user=Depends(current_user)) -> dict[str, Any]:
    await authorize_client(user, payload.client_id)
    if not payload.months and payload.start_date is None:
        return {"status": "requires_period_selection", "message": "Select periods in the Appeals matrix, then Download to begin."}
    downloader, session_id, client, gstin, _root, _folder = await _connect(payload)
    resource = await local_resource_coordinator.try_acquire(ResourceKey.portal(client.gst_login_id, "GST"))
    if resource is None:
        raise HTTPException(status_code=409, detail=resource_busy_detail(ResourceKey.portal(client.gst_login_id, "GST")))
    job_id = str(uuid.uuid4())
    months = list(dict.fromkeys(payload.months))
    job = {"job_id": job_id, "status": "running", "client_id": payload.client_id, "application_type": payload.application_type, "months": months, "date_range": (payload.start_date, payload.end_date) if payload.start_date else None, "completed_months": [], "pct": 0, "message": "Preparing application status check.", "session_id": session_id, "cancelled": False,
           "owner": user.user_id}
    _JOBS[job_id] = job
    job["task"] = asyncio.create_task(_run(job_id, downloader, gstin, resource))
    return {"job_id": job_id, "status": "started", "session_id": session_id}


@router.post("/matrix/sync")
async def start_matrix_sync(payload: MatrixSyncRequest, user=Depends(current_user)) -> dict[str, Any]:
    await authorize_client(user, payload.client_id)
    try:
        items = validate_matrix_items([item.model_dump() for item in payload.items])
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    downloader, session_id, client, gstin, _root, _folder = await _connect(payload)
    resource_key = ResourceKey.portal(client.gst_login_id, "GST")
    resource = await local_resource_coordinator.try_acquire(resource_key)
    if resource is None:
        raise HTTPException(status_code=409, detail=resource_busy_detail(resource_key))
    job_id = str(uuid.uuid4())
    job = {
        "job_id": job_id, "status": "running", "client_id": payload.client_id,
        "items": items, "completed_items": [], "skipped": 0, "pct": 0,
        "message": "Preparing selected status checks.", "session_id": session_id,
        "conflict_action": payload.conflict_action, "cancelled": False, "errors": [],
        "owner": user.user_id,
    }
    _JOBS[job_id] = job
    job["task"] = asyncio.create_task(_run_matrix(job_id, downloader, gstin, resource))
    return {"job_id": job_id, "status": "started", "session_id": session_id}


@router.post("/matrix/open-folder")
async def open_matrix_folder(payload: MatrixExportRequest, user=Depends(current_user)) -> dict[str, bool]:
    await authorize_client(user, payload.client_id)
    folder = resolve_notice_root_sync(payload.client_id) / "appeal"
    if not folder.is_dir():
        raise HTTPException(status_code=404, detail="No page-2 data folder exists yet.")
    open_path_in_front(folder)
    return {"opened": True}


@router.post("/matrix/export")
async def export_matrix(payload: MatrixExportRequest, user=Depends(current_user)) -> Response:
    await authorize_client(user, payload.client_id)
    try:
        items = validate_matrix_items([item.model_dump() for item in payload.items])
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    by_kind: dict[str, set[str]] = {"appeal": set(), "drc03": set()}
    for period, column in items:
        if column.application_type:
            by_kind[column.application_type].add(f"{period[2:]}-{period[:2]}")
    from openpyxl import Workbook
    from openpyxl.styles import Font

    workbook = Workbook()
    workbook.remove(workbook.active)
    for kind in ("appeal", "drc03"):
        if not by_kind[kind]:
            continue
        page = await asyncio.to_thread(_store().list_rows, payload.client_id, kind)
        sheet = workbook.create_sheet("Appeal" if kind == "appeal" else "DRC-03")
        headers = ["ARN/RFN", "Form No.", "Form Description", "Date of Filing", "Portal Status", "Period", "Due Date", "Workflow Status", "Follow-up", "Assigned To", "Notes / Comments"]
        sheet.append(headers)
        for cell in sheet[1]:
            cell.font = Font(bold=True)
        for row in page["rows"]:
            if not set(row.get("months", [])) & by_kind[kind]:
                continue
            portal, local = row["portal"], row["local"]
            sheet.append([row["arn_rfn"], portal.get("form_no", ""), portal.get("description", ""), portal.get("filing_date", ""), portal.get("portal_status", ""), local.get("period", ""), local.get("due_date", ""), local.get("workflow_status", ""), local.get("follow_up", ""), local.get("assigned_to", ""), local.get("notes", "")])
    stream = BytesIO()
    save_export(workbook, stream, 'matrix', periods=[period for period, _ in items], names=(await export_client_name(payload.client_id),))
    return Response(stream.getvalue(), media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet", headers={"Content-Disposition": 'attachment; filename="more-downloads.xlsx"'})


@router.get("/sync/{job_id}")
async def sync_status(job_id: str, user=Depends(current_user)) -> dict[str, Any]:
    job = _JOBS.get(job_id)
    await asyncio.to_thread(require_owned, user, job, not_found="Application status job not found.")
    return {key: value for key, value in job.items() if key not in {"task", "user"}}


@router.post("/sync/{job_id}/end")
async def end_sync(job_id: str, user=Depends(current_user)) -> dict[str, Any]:
    job = _JOBS.get(job_id)
    await asyncio.to_thread(require_owned, user, job, not_found="Application status job not found.")
    job["cancelled"] = True
    return {"status": "ending"}


@router.get("/{application_type}/{arn_rfn}/history")
async def history(application_type: Literal["appeal", "drc03"], arn_rfn: str, client_id: str,
                  user=Depends(current_user)) -> dict[str, Any]:
    await authorize_client(user, client_id)
    try:
        return {"history": await asyncio.to_thread(_store().history, client_id, application_type, arn_rfn)}
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@router.patch("/{application_type}/read")
async def read(application_type: Literal["appeal", "drc03"], payload: ReadRequest, user=Depends(current_user)) -> dict[str, Any]:
    await authorize_client(user, payload.client_id)
    return await asyncio.to_thread(_store().set_read, payload.client_id, application_type, payload.arn_rfns, payload.read)


@router.patch("/{application_type}/{arn_rfn}")
async def edit(application_type: Literal["appeal", "drc03"], arn_rfn: str, payload: EditRequest,
               user=Depends(current_user)) -> dict[str, Any]:
    await authorize_client(user, payload.client_id)
    try:
        return {"row": await asyncio.to_thread(_store().update_fields, payload.client_id, application_type, arn_rfn, payload.expected_edit_revision, edited_by=payload.edited_by, updates=payload.updates)}
    except NoticeRevisionError as exc:
        raise HTTPException(status_code=409, detail={"code": "appeal_revision_conflict", "message": str(exc), "current": exc.current}) from exc
    except ValueError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc


@router.get("/{application_type}/export")
async def export(application_type: Literal["appeal", "drc03"], client_id: str, filter: str = "all", search: str = "",
                 user=Depends(current_user)) -> Response:
    await authorize_client(user, client_id)
    page = await asyncio.to_thread(_store().list_rows, client_id, application_type, filter_name=filter, search=search)
    from openpyxl import Workbook
    from openpyxl.styles import Font

    workbook = Workbook()
    sheet = workbook.active
    sheet.title = "Appeals" if application_type == "appeal" else "DRC-03"
    headers = ["ARN/RFN", "Form No.", "Form Description", "Date of Filing", "Portal Status", "Period", "Due Date", "Workflow Status", "Follow-up", "Assigned To", "Notes / Comments"]
    sheet.append(headers)
    for cell in sheet[1]: cell.font = Font(bold=True)
    for row in page["rows"]:
        portal, local = row["portal"], row["local"]
        sheet.append([row["arn_rfn"], portal.get("form_no", ""), portal.get("description", ""), portal.get("filing_date", ""), portal.get("portal_status", ""), local.get("period", ""), local.get("due_date", ""), local.get("workflow_status", ""), local.get("follow_up", ""), local.get("assigned_to", ""), local.get("notes", "")])
    stream = BytesIO(); save_export(workbook, stream, "appeals" if application_type == "appeal" else "drc03", names=(await export_client_name(client_id),))
    name = "appeals" if application_type == "appeal" else "drc03"
    return Response(stream.getvalue(), media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet", headers={"Content-Disposition": f'attachment; filename="{name}.xlsx"'})
