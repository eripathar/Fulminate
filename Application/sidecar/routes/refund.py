from __future__ import annotations

import asyncio
import uuid
from pathlib import Path
from typing import Any, Dict

from fastapi import APIRouter, Depends, HTTPException, Request
from Application.security.authentication.routes import current_user
from Application.sidecar.client_access import authorize_folder, require_default_root, require_owned, validate_folder_path

from Application.business_workflows.refund_workflow import build_inverted_refund_launch_record
from Application.processing.clients.folders import extract_gstin_from_folder
from Application.sidecar.folder_open import open_path_in_front
from Application.sidecar.models import RefundWorkbookJobStatusResponse, RefundWorkbookStartRequest

router = APIRouter(prefix="/api/refund", tags=["refund"])

_JOBS: Dict[str, Dict[str, Any]] = {}
_MONTH_NUMBER_TO_NAME = {
    "01": "Jan",
    "02": "Feb",
    "03": "Mar",
    "04": "Apr",
    "05": "May",
    "06": "Jun",
    "07": "Jul",
    "08": "Aug",
    "09": "Sep",
    "10": "Oct",
    "11": "Nov",
    "12": "Dec",
}


def _append_message(job_id: str, message: str) -> None:
    job = _JOBS[job_id]
    job["message"] = message
    job["last_message"] = message
    job["messages"].append(message)


def _month_name_from_period(period: str) -> str:
    normalized = str(period or "").strip()
    if len(normalized) != 6:
        raise HTTPException(status_code=400, detail=f"Invalid period: {period}")
    month_name = _MONTH_NUMBER_TO_NAME.get(normalized[:2])
    if not month_name:
        raise HTTPException(status_code=400, detail=f"Invalid period month: {period}")
    return month_name


def _normalize_periods(periods: list[str]) -> list[str]:
    normalized = [str(period or "").strip() for period in periods if str(period or "").strip()]
    if not normalized:
        raise HTTPException(status_code=400, detail="Select at least one month for refund workbook.")
    return normalized


@router.post("/workbook", response_model=RefundWorkbookJobStatusResponse)
async def start_refund_workbook(req: RefundWorkbookStartRequest, user=Depends(current_user),
                                request: Request = None) -> RefundWorkbookJobStatusResponse:
    gstin_folder = str(req.gstin_folder or "").strip()
    if not gstin_folder:
        raise HTTPException(status_code=400, detail="A GSTIN folder is required for refund workbook.")
    client_id = await authorize_folder(user, gstin_folder)
    require_default_root(request, req.base_dir)  # A custom root is a typed server path (L6/L9).
    validate_folder_path(Path(req.base_dir), gstin_folder)
    folder_gstin = str(extract_gstin_from_folder(gstin_folder) or "").strip()
    if req.gstin and str(req.gstin).strip().upper() != folder_gstin.upper():
        raise HTTPException(status_code=422, detail="The selected folder does not match the client.")

    periods = _normalize_periods(req.periods)
    from_month = _month_name_from_period(periods[0])
    to_month = _month_name_from_period(periods[-1])
    gstin = str(req.gstin or "").strip() or str(extract_gstin_from_folder(gstin_folder) or "").strip()

    launch = build_inverted_refund_launch_record(
        download_dir=Path(req.base_dir).expanduser(),
        gstin_folder=gstin_folder,
        gstin=gstin,
        fy=str(req.fy or "").strip(),
        from_month=from_month,
        to_month=to_month,
        higher_rate=float(req.higher_rate),
        lower_rate=float(req.lower_rate),
    )

    job_id = str(uuid.uuid4())

    def _progress(message: str) -> None:
        _append_message(job_id, message)

    async def _run() -> None:
        try:
            from Application.processing.refund_inverted import generate_inverted_refund_xlsx

            _append_message(job_id, "Refund workbook: preparing run...")
            output_path = await asyncio.to_thread(
                generate_inverted_refund_xlsx,
                base_dir=launch.download_dir,
                gstin_folder=launch.gstin_folder,
                gstin=launch.gstin,
                periods=list(launch.periods),
                higher_rate=float(launch.higher_rate),
                lower_rate=float(launch.lower_rate),
                db_path=launch.download_dir,
                progress_callback=_progress,
            )
            _JOBS[job_id]["status"] = "done"
            _JOBS[job_id]["output_path"] = str(output_path)
            _append_message(job_id, f"Refund workbook saved: {Path(output_path).name}")
            try:
                open_path_in_front(Path(output_path).parent)
            except Exception:
                pass
        except Exception:
            _JOBS[job_id]["status"] = "error"
            _JOBS[job_id]["errors"].append("Refund workbook could not be generated.")
            _append_message(job_id, "Refund workbook could not be generated.")

    _JOBS[job_id] = {
        "client_id": client_id,
        "owner": user.user_id,
        "status": "running",
        "gstin_folder": gstin_folder,
        "gstin": gstin,
        "portal_type": "GST",
        "message": "Refund workbook: queued",
        "last_message": "Refund workbook: queued",
        "messages": ["Refund workbook: queued"],
        "output_path": None,
        "errors": [],
    }
    asyncio.create_task(_run())
    return RefundWorkbookJobStatusResponse(
        job_id=job_id,
        status="running",
        message="Refund workbook: queued",
        last_message="Refund workbook: queued",
        messages=["Refund workbook: queued"],
    )


@router.get("/workbook/{job_id}", response_model=RefundWorkbookJobStatusResponse)
async def get_refund_workbook_job(job_id: str, user=Depends(current_user)) -> RefundWorkbookJobStatusResponse:
    job = _JOBS.get(job_id)
    if job is None:
        raise HTTPException(status_code=404, detail="Refund workbook job not found")
    require_owned(user, job, not_found="Refund workbook job not found")
    return RefundWorkbookJobStatusResponse(
        job_id=job_id,
        status=str(job.get("status", "running")),
        message=str(job.get("message", "")),
        last_message=str(job.get("last_message", "")),
        messages=list(job.get("messages", [])),
        output_path=job.get("output_path"),
        errors=list(job.get("errors", [])),
    )
