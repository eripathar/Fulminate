"""Purchase Reco Share routes: load a finished workbook once, render messages, firm details.

The workbook comes either from a finished reco job (resolved server-side) or from an
uploaded copy; callers never pass a host path. Workbooks are read only.
"""
from __future__ import annotations

import asyncio
import time
import uuid
from collections import OrderedDict
from pathlib import Path
from typing import Any

from fastapi import APIRouter, Body, Depends, File, Form, HTTPException, Request, UploadFile

from Application.business_workflows.reco_share_workflow import default_client_contact, load_share_source, render_share
from Application.business_workflows.settings_workflow import load_settings, save_settings
from Application.processing.clients.folders import extract_gstin_from_folder
from Application.security.authentication.routes import admin_user, current_user
from Application.sidecar.client_access import authorize_folder, validate_folder_path
from Application.sidecar.config import resolve_app_root, resolve_download_dir as resolve_runtime_download_dir
from Application.sidecar.reco_coordination import reco_job_manager
from Application.sidecar.upload_limits import save_purchase_upload
from Application.storage_paths import processing_temp

router = APIRouter(prefix="/share", tags=["reco-share"])

_APP_ROOT = resolve_app_root()
_SETTINGS_FILE = _APP_ROOT / "app_settings.txt"
_LEGACY_SETTINGS_FILE = _APP_ROOT / "app_settings.json"
FIRM_KEYS = {"firm_name": "share_firm_name", "ca_phone": "share_ca_phone", "ca_email": "share_ca_email"}
FIRM_FIELD_LIMIT = 160
SESSION_LIMIT = 12
SESSIONS_PER_USER = 3
SESSION_TTL_SECONDS = 4 * 60 * 60
_SESSIONS: "OrderedDict[str, dict[str, Any]]" = OrderedDict()


def _download_dir(raw: object) -> Path:
    try:
        return resolve_runtime_download_dir(raw, app_root=_APP_ROOT, reject_relative=True)
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from exc


def _inside(path: Path, root: Path) -> bool:
    try:
        path.resolve().relative_to(root.resolve())
        return True
    except ValueError:
        return False


def _job_workbook(job_id: str, client_id: str, client_root: Path, request: Request) -> Path:
    from Application.sidecar.reco_job_state import build_response
    from Application.sidecar.routes.reco_review import authorize_workspace_job

    job = reco_job_manager.jobs.get(job_id)
    if not job or (job.get("client_id") and job["client_id"] != client_id):
        raise HTTPException(404, "Reconciliation not found.")
    authorize_workspace_job(job_id, request)
    if str(job.get("reco_kind") or "purchase_vs_2b") != "purchase_vs_2b":
        raise HTTPException(422, "Share is available for Purchase vs 2B reconciliation only.")
    payload = build_response(job_id, job, reco_job_manager.store).data or {}
    data = payload.get("data") if isinstance(payload.get("data"), dict) else {}
    candidates = [data.get("output_path"), *(job.get("output_paths") or [])]
    for raw in candidates:
        path = Path(str(raw or ""))
        if raw and path.suffix.lower() == ".xlsx" and path.is_file() and _inside(path, client_root):
            return path
    raise HTTPException(404, "The finished reconciliation workbook is not available.")


def _remember(session: dict[str, Any]) -> str:
    now = time.monotonic()
    for token in [key for key, value in _SESSIONS.items() if now - value["created"] >= SESSION_TTL_SECONDS]:
        _SESSIONS.pop(token, None)
    # Evict the caller's own oldest previews first, so one user cannot push out everyone else's.
    own = [key for key, value in _SESSIONS.items() if value["owner"] == session["owner"]]
    for token in own[: max(0, len(own) - SESSIONS_PER_USER + 1)]:
        _SESSIONS.pop(token, None)
    while len(_SESSIONS) >= SESSION_LIMIT:
        _SESSIONS.popitem(last=False)
    token = uuid.uuid4().hex
    _SESSIONS[token] = {**session, "created": now}
    return token


def _firm_details() -> dict[str, str]:
    values = load_settings(_SETTINGS_FILE, _LEGACY_SETTINGS_FILE, read_only=True).values
    return {key: " ".join(str(values.get(stored) or "").split()) for key, stored in FIRM_KEYS.items()}


@router.post("/load", response_model=None)
async def load_share(
    request: Request,
    gstin_folder: str = Form(...),
    base_dir: str = Form(""),
    job_id: str = Form(""),
    file: UploadFile | None = File(None),
    user=Depends(current_user),
) -> dict[str, Any]:
    folder = str(gstin_folder or "").strip()
    client_id = await authorize_folder(user, folder)
    download_dir = _download_dir(base_dir)
    validate_folder_path(download_dir, folder)
    client_root = download_dir / folder
    staged: Path | None = None
    try:
        if job_id.strip():
            workbook, file_name = _job_workbook(job_id.strip(), client_id, client_root, request), ""
        elif file is not None:
            file_name = Path(str(file.filename or "")).name
            if Path(file_name).suffix.lower() != ".xlsx":
                raise HTTPException(422, "Choose a Purchase Reco .xlsx workbook.")
            staging = processing_temp("reco-share", _APP_ROOT)
            staging.mkdir(parents=True, exist_ok=True)
            staged = staging / f"{uuid.uuid4().hex}.xlsx"
            await save_purchase_upload(file, staged)
            workbook = staged
        else:
            raise HTTPException(422, "Choose a Purchase Reco workbook to share.")
        # Workbook parsing is blocking; keep the event loop free for other requests.
        expected_gstin = extract_gstin_from_folder(folder) if staged is not None else ""
        findings = await asyncio.to_thread(load_share_source, workbook, expected_gstin=expected_gstin)
        file_name = file_name or workbook.name
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc
    finally:
        if staged is not None:
            staged.unlink(missing_ok=True)
    _, client_name = await reco_job_manager._resolve_client_identity(folder)
    token = _remember({"owner": user.user_id, "folder": folder, "findings": findings, "client_name": client_name})
    return {
        "token": token,
        "file_name": file_name,
        "client_name": client_name,
        "findings": {key: {"count": len(value.get("rows", [])), "error": value.get("error", "")} for key, value in findings.items()},
        "client_contact": default_client_contact(download_dir, folder),
    }


@router.post("/render", response_model=None)
async def render(payload: dict = Body(...), user=Depends(current_user)) -> dict[str, Any]:
    token = str(payload.get("token") or "")
    session = _SESSIONS.get(token)
    if session and time.monotonic() - session["created"] >= SESSION_TTL_SECONDS:
        _SESSIONS.pop(token, None)
        session = None
    if not session or session["owner"] != user.user_id:
        raise HTTPException(410, "This share preview has expired. Open Share again.")
    await authorize_folder(user, session["folder"])  # Access may have been revoked since the preview opened.
    try:
        return render_share(session["findings"], payload, client_name=session["client_name"], firm=_firm_details())
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc


@router.get("/firm", response_model=None)
async def get_firm(_user=Depends(current_user)) -> dict[str, str]:
    return _firm_details()


@router.put("/firm", response_model=None)
async def save_firm(payload: dict = Body(...), _user=Depends(admin_user)) -> dict[str, str]:
    snapshot = load_settings(_SETTINGS_FILE, _LEGACY_SETTINGS_FILE)
    settings = dict(snapshot.values)
    baseline = dict(settings)
    for key, stored in FIRM_KEYS.items():
        value = " ".join(str(payload.get(key) or "").split())
        if len(value) > FIRM_FIELD_LIMIT:
            raise HTTPException(422, "Firm details must be 160 characters or fewer.")
        settings[stored] = value
    save_settings(_SETTINGS_FILE, settings, baseline=baseline)
    return _firm_details()
