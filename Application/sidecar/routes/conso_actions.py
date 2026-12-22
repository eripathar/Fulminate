from __future__ import annotations

import asyncio
import uuid
from pathlib import Path
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, Field

from Application.modules.registry import has_module
from Application.processing.pdf_merge import merge_return_pdfs, prepare_pdf_merge
from Application.security.authentication.routes import current_user
from Application.sidecar.client_access import (
    authorize_folder,
    authorize_managed_path,
    authorize_session,
    require_default_root,
    require_owned,
)
from Application.sidecar.folder_open import open_path_in_front
from Application.sidecar.routes.conso import _download_missing_returns


router = APIRouter(prefix="/api/conso-actions", tags=["conso-actions"])
_PDF_JOBS: dict[str, dict[str, Any]] = {}


class PdfMergeStartRequest(BaseModel):
    base_dir: str
    gstin_folder: str
    periods: list[str] = Field(default_factory=list)
    return_type: str
    session_id: str = ""


class PdfMergeActionRequest(BaseModel):
    action: str
    session_id: str = ""


class Gstr2bHsnCopyRequest(BaseModel):
    base_dir: str
    source_path: str


@router.post("/pdf-merge")
async def start_pdf_merge(req: PdfMergeStartRequest, request: Request, user=Depends(current_user)) -> dict[str, Any]:
    return_type = str(req.return_type or "").strip().upper()
    if return_type not in {"GSTR1", "GSTR3B"}:
        raise HTTPException(status_code=400, detail="PDF merge is available only for GSTR 1 and GSTR 3B.")
    if not req.gstin_folder.strip() or not req.periods:
        raise HTTPException(status_code=400, detail="Select a client and topbar period range first.")
    require_default_root(request, req.base_dir)
    client_id = await authorize_folder(user, req.gstin_folder.strip(), Path(req.base_dir).expanduser().resolve())
    if str(req.session_id or "").strip():
        await authorize_session(user, req.session_id.strip())

    job_id = str(uuid.uuid4())
    job = {
        "status": "running",
        "message": f"Preparing {return_type} PDF merge...",
        "missing_payload": None,
        "awaiting_action": None,
        "awaiting_event": asyncio.Event(),
        "result": None,
        "errors": [],
        "session_id": str(req.session_id or "").strip(),
        "gstin_folder": str(req.gstin_folder or "").strip(),
        "owner": user.user_id,
        "client_id": client_id,
    }
    _PDF_JOBS[job_id] = job
    asyncio.create_task(_run_pdf_merge(job, req))
    return _job_response(job_id, job)


@router.get("/pdf-merge/{job_id}")
async def get_pdf_merge(job_id: str, user=Depends(current_user)) -> dict[str, Any]:
    job = _PDF_JOBS.get(job_id)
    require_owned(user, job, not_found="PDF merge job not found.")
    return _job_response(job_id, job)


@router.post("/pdf-merge/{job_id}/missing-action")
async def submit_pdf_merge_action(job_id: str, req: PdfMergeActionRequest, request: Request,
                                  user=Depends(current_user)) -> dict[str, Any]:
    job = _PDF_JOBS.get(job_id)
    require_owned(user, job, not_found="PDF merge job not found.")
    if req.session_id.strip():
        await authorize_session(user, req.session_id.strip())
    if job["status"] != "awaiting_input":
        raise HTTPException(status_code=400, detail="PDF merge job is not waiting for input.")
    requested_action = str(req.action or "").strip().lower() or "cancel"
    registry = getattr(request.app.state, "module_registry", None)
    download_available = registry.has_module("download-pw") if registry else has_module("download-pw")
    if requested_action.startswith("download_") and not download_available:
        raise HTTPException(status_code=409, detail="Portal Downloads module is not installed.")
    if req.session_id.strip():
        job["session_id"] = req.session_id.strip()
    job["awaiting_action"] = requested_action
    job["awaiting_event"].set()
    return _job_response(job_id, job)


@router.post("/gstr2b-hsn-copy")
async def create_hsn_copy(req: Gstr2bHsnCopyRequest, request: Request, user=Depends(current_user)) -> dict[str, str]:
    from Application.processing.gstr2b_client_export import create_gstr2b_hsn_copy

    base_dir = Path(req.base_dir).expanduser().resolve()
    source = Path(req.source_path).expanduser().resolve()
    if base_dir not in source.parents:
        raise HTTPException(status_code=400, detail="The Conso workbook is outside the configured Downloads folder.")
    require_default_root(request, req.base_dir)
    await authorize_managed_path(user, source, base_dir)
    try:
        output_path = await asyncio.to_thread(create_gstr2b_hsn_copy, source)
        folder_error = _open_folder(output_path.parent)
        return {
            "output_path": str(output_path),
            "message": f"GSTR 2B HSN export complete: {output_path.name}",
            "folder_open_error": folder_error,
        }
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


async def _run_pdf_merge(job: dict[str, Any], req: PdfMergeStartRequest) -> None:
    base_dir = Path(req.base_dir).expanduser().resolve()
    return_type = req.return_type.strip().upper()
    try:
        prepared = await asyncio.to_thread(
            prepare_pdf_merge,
            base_dir=base_dir,
            gstin_folder=req.gstin_folder,
            periods=req.periods,
            return_type=return_type,
            format_type="pdf",
        )
        allow_missing = False
        if prepared.missing_periods:
            action = await _wait_for_action(job, return_type, prepared.missing_periods, prepared.message)
            if action == "cancel":
                job["status"] = "done"
                job["result"] = {"cancelled": True, "message": "PDF merge cancelled."}
                return
            allow_missing = action == "proceed"
            if not allow_missing:
                await _download_missing_returns(
                    session_id=str(job.get("session_id") or ""),
                    download_dir=base_dir,
                    gstin_folder=req.gstin_folder,
                    missing=_missing_payload(return_type, prepared.missing_periods),
                    action=action,
                    report_cb=lambda message: _set_message(job, message),
                )

        result = await asyncio.to_thread(
            merge_return_pdfs,
            base_dir=base_dir,
            gstin_folder=req.gstin_folder,
            periods=req.periods,
            return_type=return_type,
            format_type="pdf",
            allow_missing_periods=allow_missing,
        )
        if result.status != "success" or not result.output_path:
            raise RuntimeError(result.error or result.message)
        output_path = Path(result.output_path)
        job["result"] = {
            "output_path": result.output_path,
            "message": result.message,
            "folder_open_error": _open_folder(output_path.parent),
        }
        job["message"] = result.message
        job["status"] = "done"
    except Exception as exc:
        job["status"] = "error"
        job["errors"] = [str(exc)]
        job["message"] = str(exc)


async def _wait_for_action(
    job: dict[str, Any],
    return_type: str,
    periods: list[str],
    message: str,
) -> str:
    job["missing_payload"] = _missing_payload(return_type, periods)
    job["message"] = message
    job["status"] = "awaiting_input"
    job["awaiting_action"] = None
    job["awaiting_event"] = asyncio.Event()
    await job["awaiting_event"].wait()
    action = str(job.get("awaiting_action") or "cancel")
    job["status"] = "running"
    job["missing_payload"] = None
    return action


def _missing_payload(return_type: str, periods: list[str]) -> dict[str, list[str]]:
    label = "GSTR1 PDF" if return_type == "GSTR1" else "GSTR3B PDF"
    return {label: list(periods)}


def _set_message(job: dict[str, Any], message: str) -> None:
    job["message"] = str(message)


def _open_folder(folder: Path) -> str:
    try:
        open_path_in_front(folder)
        return ""
    except Exception as exc:
        return str(exc)


def _job_response(job_id: str, job: dict[str, Any]) -> dict[str, Any]:
    return {
        "job_id": job_id,
        "status": job["status"],
        "message": job["message"],
        "missing_payload": job["missing_payload"],
        "result": job["result"],
        "errors": list(job["errors"]),
    }
