from __future__ import annotations

import math
import os
import subprocess
import uuid
from datetime import date, datetime
from pathlib import Path
from typing import Any, Dict

from fastapi import APIRouter, Depends, File, Form, HTTPException, Request, UploadFile
from loguru import logger
from starlette.concurrency import run_in_threadpool

from Application.business_workflows.processing_launch_workflow import (
    export_purchase_template,
    load_tally_import_result,
)
from Application.modules.registry import has_module
from Application.mdlog import log_md
from Application.path_layout import imports_dir
from Application.sidecar.reco_input_files import register_input_sheets
from Application.sidecar.upload_limits import save_purchase_upload
from Application.processing.clients.folders import extract_gstin_from_folder
from Application.processing.core import RecoRequest
from Application.processing.reco.common.review_snapshot import (
    ReviewSessionExpiredError,
    ReviewSessionMismatchError,
)
from Application.business_workflows.settings_workflow import load_settings
from Application.sidecar.config import resolve_app_root, resolve_download_dir as resolve_runtime_download_dir
from Application.sidecar.folder_open import open_path_in_front
from Application.sidecar.reco_coordination import RecoClientIdentityError, reco_job_manager
from Application.sidecar.reco_job_state import (
    append_completed as append_reco_completed,
    append_message as append_reco_message,
    build_response as build_reco_response,
    format_elapsed as format_reco_elapsed,
    initial_message as initial_reco_message,
    message_identity as reco_message_identity,
)
from Application.sidecar.tally_import_store import (
    TallyImportExpiredError,
    tally_import_store,
)
from Application.sidecar.models import (
    PurchaseRecoTemplateRequest,
    PurchaseRecoTemplateResponse,
    RecoFileUploadResponse,
    RecoJobStatusResponse,
    RecoOpenPathRequest,
    TallyImportApiRequest,
    TallyImportApiResponse,
)
from Application.sidecar.reco_request_models import RecoApiRequest
from Application.security.authentication.routes import current_user
from Application.sidecar.client_access import (
    authorize_folder,
    authorize_input_paths,
    authorize_run_inputs,
    authorize_managed_path,
    require_default_root,
    require_native_path,
)
from Application.sidecar.security import require_scope
from Application.sidecar.reco_8a_security import authorize_annual_8a
router = APIRouter(prefix="/api/reco", tags=["reco"])
_APP_ROOT = resolve_app_root()
_DEFAULT_DOWNLOAD_DIR = resolve_runtime_download_dir("", app_root=_APP_ROOT)
_TALLY_IMPORT_OWNERS: dict[str, tuple[str, str]] = {}
_SETTINGS_FILE = _APP_ROOT / "app_settings.txt"
_LEGACY_SETTINGS_FILE = _APP_ROOT / "app_settings.json"
_RECO_JOBS = reco_job_manager.jobs
_RECO_CANCELLED_MESSAGE = "Reco Cancelled."


@router.post("/purchase-import/inspect")
async def inspect_purchase_import(
    payload: Dict[str, Any],
    request: Request,
    _caller=Depends(require_scope("ui:ordinary")),
    user=Depends(current_user),
) -> Dict[str, Any]:
    raw_path = str(payload.get("path") or "").strip()
    if not raw_path:
        raise HTTPException(status_code=400, detail="Select a purchase workbook first.")
    if raw_path.startswith("\\\\"):
        raise HTTPException(status_code=400, detail="Network paths are not supported for column mapping.")
    await authorize_input_paths(request, user, [raw_path], _DEFAULT_DOWNLOAD_DIR)
    try:
        path = Path(raw_path).resolve()
        if not path.is_file():
            raise HTTPException(status_code=404, detail="Selected purchase workbook was not found.")
        from Application.processing.reco.purchase_2b.register_mapping import inspect_purchase_source

        return inspect_purchase_source(
            path,
            header_row=payload.get("header_row"),
            column_mapping=payload.get("column_mapping"),
            sheet_name=payload.get("sheet_name"),
        )
    except HTTPException:
        raise
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


def _get_sheet_names(path: Path) -> list[str]:
    from Application.processing.reco.purchase_2b.tally_vouchers import get_sheet_names

    return get_sheet_names(path)


def inspect_tally_sheet(path: Path, sheet_name: str):
    from Application.processing.reco.purchase_2b.tally_vouchers import inspect_tally_sheet as implementation

    return implementation(path, sheet_name)


@router.post("/purchase-template", response_model=PurchaseRecoTemplateResponse)
async def purchase_template(req: PurchaseRecoTemplateRequest, request: Request, user=Depends(current_user)) -> PurchaseRecoTemplateResponse:
    require_default_root(request, req.base_dir)
    await authorize_folder(user, req.gstin_folder, _resolve_download_dir(req.base_dir))
    try:
        download_dir = _resolve_download_dir(req.base_dir)
        created = Path(export_purchase_template(download_dir=download_dir, gstin_folder=req.gstin_folder)).resolve()
        _ensure_download_path_allowed(created, base_dir=download_dir)
        sheet_names: list[str] = []
        if created.suffix.lower() in {".xlsx", ".xlsm", ".xltx", ".xltm"}:
            try:
                sheet_names = _get_sheet_names(created)
            except Exception:
                sheet_names = []
        return PurchaseRecoTemplateResponse(
            stored_path=str(created),
            file_name=created.name,
            sheet_names=sheet_names,
        )
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.post("/select-existing-input", response_model=RecoFileUploadResponse)
async def select_existing_input(payload: Dict[str, Any], request: Request, user=Depends(current_user)) -> RecoFileUploadResponse:
    folder = str(payload.get("gstin_folder") or "").strip()
    selected_path = Path(str(payload.get("path") or "")).resolve()
    base_dir = payload.get("base_dir")
    if not folder:
        raise HTTPException(status_code=400, detail="gstin_folder is required")
    if not str(payload.get("path") or "").strip():
        raise HTTPException(status_code=400, detail="path is required")
    require_default_root(request, base_dir)
    root = _resolve_download_dir(base_dir)
    await authorize_folder(user, folder, root)
    await authorize_input_paths(request, user, [selected_path], root)
    try:
        if not selected_path.exists() or not selected_path.is_file():
            raise HTTPException(status_code=404, detail=f"File does not exist: {selected_path}")
        if selected_path.suffix.lower() not in {".xlsx", ".xls", ".csv"}:
            raise HTTPException(status_code=400, detail="Only .xlsx, .xls, and .csv files are supported for the purchase workbook.")
        sheet_names = register_input_sheets(selected_path)
        return RecoFileUploadResponse(
            stored_path=str(selected_path),
            file_name=selected_path.name,
            sheet_names=sheet_names,
        )
    except HTTPException:
        raise
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.post("/upload-input", response_model=RecoFileUploadResponse)
async def upload_input(
    request: Request,
    gstin_folder: str = Form(...),
    kind: str = Form("purchase_register"),
    base_dir: str = Form(""),
    file: UploadFile = File(...),
    user=Depends(current_user),
) -> RecoFileUploadResponse:
    folder = str(gstin_folder or "").strip()
    if not folder:
        raise HTTPException(status_code=400, detail="gstin_folder is required")
    require_default_root(request, base_dir)
    await authorize_folder(user, folder, _resolve_download_dir(base_dir))
    upload_name = Path(str(file.filename or "upload.bin")).name
    if not upload_name:
        raise HTTPException(status_code=400, detail="Uploaded file name is invalid")

    download_dir = _resolve_download_dir(base_dir)
    target_dir = _default_import_batch_dir(imports_dir(download_dir, folder))
    target_dir.mkdir(parents=True, exist_ok=True)
    target_path = _next_available_path(target_dir, upload_name)

    try:
        await save_purchase_upload(file, target_path)
        try:
            sheet_names = register_input_sheets(target_path, allow_csv=kind not in {"tally_b2b", "tally_cdn"})
        except Exception:
            target_path.unlink(missing_ok=True)
            raise
        return RecoFileUploadResponse(
            stored_path=str(target_path),
            file_name=target_path.name,
            sheet_names=sheet_names,
        )
    except HTTPException:
        raise
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from exc
    except Exception as exc:
        raise HTTPException(status_code=400, detail=f"Failed to store uploaded file: {exc}") from exc


@router.post("/tally-import", response_model=TallyImportApiResponse)
async def tally_import(req: TallyImportApiRequest, request: Request, user=Depends(current_user)) -> TallyImportApiResponse:
    from Application.business_workflows.tally_import_workflow import import_tally_workbooks
    client_id = await authorize_folder(user, req.gstin_folder, _DEFAULT_DOWNLOAD_DIR)
    await authorize_input_paths(request, user, [req.b2b_path, req.cdn_path], _DEFAULT_DOWNLOAD_DIR)
    try:
        response = TallyImportApiResponse(**import_tally_workbooks(
            b2b_path=Path(req.b2b_path), b2b_sheet=req.b2b_sheet,
            cdn_path=Path(req.cdn_path) if req.cdn_path else None, cdn_sheet=req.cdn_sheet,
            gstin_folder=req.gstin_folder, ignore_reverse_charge=bool(req.ignore_reverse_charge),
            create_import=tally_import_store.create,
        ))
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    _TALLY_IMPORT_OWNERS[response.import_ref] = (user.user_id, client_id)
    return response


@router.post("/prepare-job", response_model=RecoJobStatusResponse, dependencies=[Depends(authorize_annual_8a)])
async def prepare_job(req: RecoApiRequest, request: Request, user=Depends(current_user)) -> RecoJobStatusResponse:
    await _authorize_reco_inputs(req, request, user)
    return await _start_reco_job(req, job_mode="prepare", installed_modules=_installed_download_modules(request), web_request=request)


@router.post("/run-job", response_model=RecoJobStatusResponse, dependencies=[Depends(authorize_annual_8a)])
async def run_job(req: RecoApiRequest, request: Request, user=Depends(current_user)) -> RecoJobStatusResponse:
    await _authorize_reco_inputs(req, request, user)
    return await _start_reco_job(req, job_mode="run", installed_modules=_installed_download_modules(request), web_request=request)


def is_admin_user(user) -> bool:
    return str(getattr(user, "role", "") or "").casefold() == "admin"


async def _authorize_reco_inputs(req: RecoApiRequest, request: Request, user) -> None:
    """Check the client and every input path before any file is opened (Table 8A inputs: authorize_annual_8a)."""
    require_default_root(request, req.base_dir)
    root = _resolve_download_dir(req.base_dir)
    client_id = await authorize_folder(user, req.gstin_folder, root)
    if req.purchase_import_ref:
        # Tally import references are bound to the person and client that created them (H2b).
        owner, ref_client = _TALLY_IMPORT_OWNERS.get(req.purchase_import_ref, ("", ""))
        if ref_client != client_id or (owner != user.user_id and not is_admin_user(user)):
            raise HTTPException(status_code=410, detail="This Tally import is no longer available. Import the workbook again.")
    paths = [req.purchase_register_xlsx, req.anchor_path, req.satellite_1_path,
             *req.gstr1_paths, *req.gstr1_pdf_paths, *req.gstr2b_paths, *req.gstr3b_paths,
             *req.ewb_paths, *req.einv_paths]
    await authorize_run_inputs(request, user, paths, root, client_id)


@router.post("/stop/{job_id}", response_model=RecoJobStatusResponse)
async def stop_job(job_id: str, request: Request = None) -> RecoJobStatusResponse:
    try:
        from Application.sidecar.routes.reco_review import authorize_workspace_job, reconciliation_status
        authorize_workspace_job(job_id, request)
        return await reconciliation_status(job_id, stop=True)
    except KeyError:
        raise HTTPException(status_code=404, detail="Reco job not found")


async def _start_reco_job(
    req: RecoApiRequest,
    *,
    job_mode: str,
    installed_modules: Dict[str, bool], web_request: Request | None = None,
) -> RecoJobStatusResponse:
    try:
        request = _to_reco_request(req)
    except (ReviewSessionExpiredError, TallyImportExpiredError) as exc:
        raise HTTPException(status_code=410, detail=str(exc)) from exc
    except ReviewSessionMismatchError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    try:
        from Application.sidecar.routes.reco_review import start_from_workspace
        return await start_from_workspace(request, job_mode, installed_modules, web_request)
    except RecoClientIdentityError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    except (ReviewSessionExpiredError, TallyImportExpiredError) as exc:
        raise HTTPException(status_code=410, detail=str(exc)) from exc
    except ReviewSessionMismatchError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    except RuntimeError as exc:
        if str(exc) == "A reconciliation is already running.":
            raise HTTPException(status_code=409, detail={
                "code": "resource_busy",
                "resource_type": "reconciliation",
                "portal_type": "GST",
                "message": "A reconciliation is already running for this saved client.",
            }) from exc
        raise HTTPException(status_code=500, detail="Could not start reconciliation worker.") from exc


@router.get("/job/{job_id}", response_model=RecoJobStatusResponse)
async def job_status(job_id: str, request: Request = None) -> RecoJobStatusResponse:
    try:
        from Application.sidecar.routes.reco_review import authorize_workspace_job, reconciliation_status
        authorize_workspace_job(job_id, request)
        return await reconciliation_status(job_id)
    except KeyError:
        raise HTTPException(status_code=404, detail="Reco job not found")


def _build_reco_job_response(job_id: str, job: Dict[str, Any]) -> RecoJobStatusResponse:
    return build_reco_response(job_id, job, reco_job_manager.store)


def _installed_download_modules(request: Request) -> Dict[str, bool]:
    registry = getattr(request.app.state, "module_registry", None)
    return {
        "download-pw": registry.has_module("download-pw") if registry else has_module("download-pw"),
        "download-api": registry.has_module("download-api") if registry else has_module("download-api"),
    }


@router.post("/open-path")
async def open_path(req: RecoOpenPathRequest, request: Request, user=Depends(current_user), select_file: bool = False) -> Dict[str, Any]:
    require_native_path(request)
    require_default_root(request, req.base_dir)
    target = Path(str(req.path or "")).resolve()
    if await authorize_managed_path(user, target.parent if select_file else target, _resolve_download_dir(req.base_dir)) is None:
        raise HTTPException(status_code=403, detail="Path is outside the allowed downloads directory")
    try:
        _ensure_download_path_allowed(target, base_dir=req.base_dir)
        if select_file:
            await run_in_threadpool(open_path_in_front, target, select_file=True)
        elif not target.exists():
            raise HTTPException(status_code=404, detail=f"Path does not exist: {target}")
        elif os.name == "nt":
            os.startfile(str(target))  # type: ignore[attr-defined]
        else:
            subprocess.Popen(["xdg-open", str(target)])
        return {"opened": True, "path": str(target)}
    except HTTPException:
        raise
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail="The output folder is unavailable.") from exc
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"Could not open path: {exc}") from exc


def _to_reco_request(req: RecoApiRequest) -> RecoRequest:
    from Application.business_workflows.reco_request_workflow import build_reco_request
    snapshot = load_settings(_SETTINGS_FILE, _LEGACY_SETTINGS_FILE)
    return build_reco_request(req, download_dir=_resolve_download_dir(req.base_dir),
                              settings=dict(snapshot.values), tally_row_count=tally_import_store.row_count)


def _resolve_download_dir(raw: object) -> Path:
    try:
        return resolve_runtime_download_dir(raw, app_root=_APP_ROOT, reject_relative=True)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


def _log_reco_job_event(message: str) -> None:
    logger.info(message)
    log_md("info", message)


def _initial_job_message(job_mode: str) -> str:
    return initial_reco_message(job_mode)


def _append_reco_message(job_id: str, message: str) -> None:
    job = _RECO_JOBS.get(job_id)
    if job:
        append_reco_message(job, message)


def _reco_message_identity(message: str) -> tuple[str, str]:
    return reco_message_identity(message)


def _finalize_reco_success(job_id: str, payload: Dict[str, Any]) -> None:
    job = _RECO_JOBS[job_id]
    append_reco_completed(job)
    job.update(result=payload, warnings=list(payload.get("warnings") or []), status="done")


def _format_elapsed(seconds: float) -> str:
    return format_reco_elapsed(seconds)


def _ensure_download_path_allowed(target: Path, *, base_dir: object | None = None) -> None:
    root = _resolve_download_dir(base_dir).resolve()
    try:
        target.resolve().relative_to(root)
    except ValueError as exc:
        raise HTTPException(status_code=403, detail="Path is outside the allowed downloads directory") from exc


def _next_available_path(directory: Path, filename: str) -> Path:
    candidate = directory / filename
    if not candidate.exists():
        return candidate
    stem = candidate.stem
    suffix = candidate.suffix
    for index in range(1, 1000):
        numbered = directory / f"{stem}_{index:03d}{suffix}"
        if not numbered.exists():
            return numbered
    raise RuntimeError(f"Could not allocate a filename for {filename}")


def _default_import_batch_dir(base_imports_dir: Path) -> Path:
    date_tag = datetime.now().strftime("%d%m%Y")
    return base_imports_dir / f"{date_tag}_001"


from Application.business_workflows.tally_import_workflow import _serialize_row, _json_safe_value
