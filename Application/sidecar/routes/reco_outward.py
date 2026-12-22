from __future__ import annotations

import hashlib
import tempfile
import re
from datetime import datetime
from pathlib import Path
from typing import Any

from fastapi import APIRouter, Depends, File, Form, HTTPException, Query, Request, UploadFile

from Application.processing.source_files.read_files import raw_file_run
from Application.path_layout import imports_dir
from Application.security.authentication.routes import current_user
from Application.sidecar.client_access import authorize_folder, authorize_input_paths, require_default_root
from Application.sidecar.config import resolve_app_root, resolve_download_dir as resolve_runtime_download_dir

router = APIRouter(prefix="/api/reco/outward", tags=["reco-outward"])

_APP_ROOT = resolve_app_root()


from Application.business_workflows.outward_reco_workflow import (
    OutwardSourceFile, OutwardSetupResponse, OutwardFileResponse, OutwardTemplateResponse,
    setup_outward, select_outward_source, inspect_outward_source, create_outward_template,
    _discover_sources, _validate_source_file, _file_record, _sha256, _next_available_path,
)


@router.get("/setup", response_model=OutwardSetupResponse)
@raw_file_run
async def outward_setup(
    gstin_folder: str = Query(..., min_length=1),
    base_dir: str = Query(""),
    fy: str = Query(""),
    request: Request = None,
    user=Depends(current_user),
) -> OutwardSetupResponse:
    await _authorize_folder(request, user, gstin_folder, base_dir)
    try:
        download_dir = _resolve_download_dir(base_dir)
        return setup_outward(download_dir, gstin_folder, _APP_ROOT, fy)
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.post("/select-existing", response_model=OutwardFileResponse)
@raw_file_run
async def select_existing(payload: dict[str, Any], request: Request, user=Depends(current_user)) -> OutwardFileResponse:
    await authorize_input_paths(request, user, [str(payload.get("path") or "")], _resolve_root(None))
    try:
        path = Path(str(payload.get("path") or "")).resolve()
        kind = str(payload.get("kind") or "").strip()
        expected_gstin = str(payload.get("expected_gstin") or "").strip().upper()
        existing_hashes = {str(item) for item in payload.get("existing_hashes") or []}
        return select_outward_source(path, kind, expected_gstin, list(existing_hashes))
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.post("/upload", response_model=OutwardFileResponse)
@raw_file_run
async def upload_source(
    gstin_folder: str = Form(...),
    kind: str = Form(...),
    base_dir: str = Form(""),
    existing_hashes: str = Form(""),
    expected_gstin: str = Form(""),
    period: str = Form(""),
    file: UploadFile = File(...),
    request: Request = None,
    user=Depends(current_user),
) -> OutwardFileResponse:
    await _authorize_folder(request, user, gstin_folder, base_dir)
    try:
        download_dir = _resolve_download_dir(base_dir)
        file_name = Path(str(file.filename or "")).name
        if not file_name:
            raise ValueError("Uploaded file name is invalid")
        if kind not in {"gstr1", "ewb", "einv"}:
            raise ValueError("Choose a supported GST source type.")
        from Application.downloads.index.file_locations import client_folder
        client_folder(download_dir, gstin_folder)
        from Application.processing.source_files.read_files import MAX_SOURCE_BYTES
        if file.size is not None and file.size > MAX_SOURCE_BYTES:
            raise ValueError("The import exceeds the supported 500 MB size limit.")
        # Starlette tracks the actual upload size; avoid a 500 MB read buffer.
        chunks = []
        total = 0
        while chunk := await file.read(min(1024 * 1024, MAX_SOURCE_BYTES - total + 1)):
            chunks.append(chunk)
            total += len(chunk)
            if total > MAX_SOURCE_BYTES:
                raise ValueError("The import exceeds the supported 500 MB size limit.")
        content = b"".join(chunks)
        if len(content) > MAX_SOURCE_BYTES:
            raise ValueError("The import exceeds the supported 500 MB size limit.")
        from Application.business_workflows.outward_reco_workflow import import_outward_source
        return import_outward_source(download_dir, gstin_folder, kind, file_name, content, existing_hashes, expected_gstin, period)
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.post("/ewb-template", response_model=OutwardTemplateResponse)
async def create_ewb_template(payload: dict[str, Any], request: Request, user=Depends(current_user)) -> OutwardTemplateResponse:
    await _authorize_folder(request, user, str(payload.get("gstin_folder") or "").strip(), payload.get("base_dir"))
    try:
        created = create_outward_template(_resolve_download_dir(payload.get("base_dir")), str(payload.get("gstin_folder") or "").strip())
        return OutwardTemplateResponse(stored_path=str(created.resolve()), file_name=created.name)
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


async def _authorize_folder(request: Request, user, gstin_folder: str, base_dir: object) -> None:
    """Check the caller's grant before any file under the client folder is touched."""
    require_default_root(request, base_dir)
    await authorize_folder(user, gstin_folder, _resolve_root(base_dir))


def _resolve_root(raw: object) -> Path:
    try:
        return _resolve_download_dir(raw)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


def _resolve_download_dir(raw: object) -> Path:
    return resolve_runtime_download_dir(raw, app_root=_APP_ROOT, reject_relative=True)
