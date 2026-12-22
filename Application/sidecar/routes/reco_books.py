from __future__ import annotations

from datetime import datetime
from pathlib import Path
from typing import Any


from fastapi import APIRouter, Depends, File, Form, HTTPException, Query, Request, UploadFile
from Application.security.authentication.routes import current_user
from Application.sidecar.client_access import authorize_folder, authorize_input_paths, require_default_root, validate_folder_path
from pydantic import BaseModel, Field

from Application.path_layout import imports_dir
from Application.sidecar.reco_input_files import register_input_sheets
from Application.sidecar.upload_limits import save_purchase_upload
from Application.sidecar.config import resolve_app_root, resolve_download_dir as resolve_runtime_download_dir

router = APIRouter(prefix="/api/reco", tags=["reco"])

_APP_ROOT = resolve_app_root()
_DEFAULT_DOWNLOAD_DIR = resolve_runtime_download_dir("", app_root=_APP_ROOT)


def _get_sheet_names(path: Path) -> list[str]:
    from Application.processing.reco.purchase_2b.tally_vouchers import get_sheet_names

    return get_sheet_names(path)


class BooksRecoSetupResponse(BaseModel):
    profile_id: str = ""
    reco_kind: str = ""
    schema_version: int = 1
    fy_options: list[str] = Field(default_factory=list)
    default_fy: str = ""
    period_rows: list[dict[str, Any]] = Field(default_factory=list)
    effective_settings: dict[str, Any] = Field(default_factory=dict)
    ui_schema: dict[str, Any] = Field(default_factory=dict)
    score_weights: list[dict[str, Any]] = Field(default_factory=list)
    advanced_open: bool = False


class BooksRecoSaveSettingsRequest(BaseModel):
    reco_kind: str = Field(min_length=1)
    effective_settings: dict[str, Any] = Field(default_factory=dict)
    advanced_open: bool = False


class BooksRecoTemplateRequest(BaseModel):
    reco_kind: str = Field(min_length=1)
    gstin_folder: str = Field(min_length=1)
    base_dir: str = ""
    template_name: str = ""


class RecoFileUploadResponse(BaseModel):
    stored_path: str
    file_name: str
    sheet_names: list[str] = Field(default_factory=list)


@router.get("/setup", response_model=BooksRecoSetupResponse)
async def books_reco_setup(
    reco_kind: str = Query(..., min_length=1),
    gstin_folder: str = Query(..., min_length=1),
    base_dir: str = Query(""),
    user=Depends(current_user),
    request: Request = None,
) -> BooksRecoSetupResponse:
    require_default_root(request, base_dir)
    await authorize_folder(user, gstin_folder)
    validate_folder_path(_resolve_download_dir(base_dir), gstin_folder)
    try:
        download_dir = _resolve_download_dir(base_dir)
        from Application.business_workflows.books_reco_workflow import setup_reconciliation
        return BooksRecoSetupResponse.model_validate(
            setup_reconciliation(download_dir, gstin_folder, _APP_ROOT, reco_kind))
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


# TODO: any signed-in user may save these shared Reco settings for now.
# Later: split into firm-scoped settings (Admin-only save) and per-person profile settings,
# and let staff run with unsaved settings.
@router.post("/save-settings")
async def save_books_reco_settings(req: BooksRecoSaveSettingsRequest, _user=Depends(current_user)) -> dict[str, Any]:
    try:
        from Application.business_workflows.books_reco_workflow import save_reconciliation_settings
        return save_reconciliation_settings(_APP_ROOT, req.reco_kind, req.effective_settings, req.advanced_open)
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.post("/template", response_model=RecoFileUploadResponse)
async def books_reco_template(req: BooksRecoTemplateRequest, request: Request, user=Depends(current_user)) -> RecoFileUploadResponse:
    require_default_root(request, req.base_dir)
    await authorize_folder(user, req.gstin_folder)
    validate_folder_path(_resolve_download_dir(req.base_dir), req.gstin_folder)
    try:
        download_dir = _resolve_download_dir(req.base_dir)
        from Application.business_workflows.books_reco_workflow import create_reconciliation_template
        created = create_reconciliation_template(download_dir, req.gstin_folder, req.reco_kind, req.template_name)
        _ensure_download_path_allowed(created, base_dir=download_dir)
        sheet_names: list[str] = []
        if created.suffix.lower() in {".xlsx", ".xlsm", ".xltx", ".xltm"}:
            try:
                sheet_names = _get_sheet_names(created)
            except Exception:
                sheet_names = []
        return RecoFileUploadResponse(stored_path=str(created), file_name=created.name, sheet_names=sheet_names)
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.post("/input/select-existing", response_model=RecoFileUploadResponse)
async def select_existing_input(payload: dict[str, Any], request: Request, user=Depends(current_user)) -> RecoFileUploadResponse:
    folder = str(payload.get("gstin_folder") or "").strip()
    selected_path = Path(str(payload.get("path") or "")).resolve()
    base_dir = payload.get("base_dir")
    if not folder:
        raise HTTPException(status_code=400, detail="gstin_folder is required")
    require_default_root(request, base_dir)
    await authorize_folder(user, folder)
    validate_folder_path(_resolve_download_dir(base_dir), folder)
    if not str(payload.get("path") or "").strip():
        raise HTTPException(status_code=400, detail="path is required")
    await authorize_input_paths(request, user, [selected_path], _resolve_download_dir(base_dir))
    try:
        if not selected_path.exists() or not selected_path.is_file():
            raise HTTPException(status_code=404, detail=f"File does not exist: {selected_path}")
        reco_kind = str(payload.get("reco_kind") or "").strip()
        allowed_extensions = {".xlsx", ".xls", ".zip"} if reco_kind == "gstr8a_vs_2b" else {".xlsx", ".xls", ".csv"}
        if selected_path.suffix.lower() not in allowed_extensions:
            raise HTTPException(status_code=400, detail="This file format is not supported for the selected reconciliation.")
        sheet_names = register_input_sheets(selected_path, allow_zip=reco_kind == "gstr8a_vs_2b")
        return RecoFileUploadResponse(
            stored_path=str(selected_path),
            file_name=selected_path.name,
            sheet_names=sheet_names,
        )
    except HTTPException:
        raise
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.post("/input/upload", response_model=RecoFileUploadResponse)
async def upload_input(
    gstin_folder: str = Form(...),
    kind: str = Form("books_register"),
    base_dir: str = Form(""),
    file: UploadFile = File(...),
    user=Depends(current_user),
    request: Request = None,
) -> RecoFileUploadResponse:
    folder = str(gstin_folder or "").strip()
    if not folder:
        raise HTTPException(status_code=400, detail="gstin_folder is required")
    require_default_root(request, base_dir)
    await authorize_folder(user, folder)
    validate_folder_path(_resolve_download_dir(base_dir), folder)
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
            sheet_names = register_input_sheets(
                target_path, allow_csv=kind not in {"tally_b2b", "tally_cdn", "gstr8a_annual"},
                allow_zip=kind == "gstr8a_annual",
            )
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


def _resolve_download_dir(raw: object) -> Path:
    try:
        return resolve_runtime_download_dir(raw, app_root=_APP_ROOT, reject_relative=True)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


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


from Application.sidecar.routes.reco_8a_inputs import router as _table8a_router
router.include_router(_table8a_router)
from Application.sidecar.routes.reco_share import router as _share_router
router.include_router(_share_router)
