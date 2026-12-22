"""Client-scoped storage for annual Table 8A inputs."""
from __future__ import annotations

import re
import uuid
from pathlib import Path

from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile
from pydantic import BaseModel

from Application.path_layout import imports_dir, table8a_dir
from Application.security.authentication.routes import current_user
from Application.processing.source_files.xlsx_workbook import XLSX_INPUT_SUFFIXES, xlsx_sheet_names
from Application.sidecar.client_access import authorize_folder, validate_folder_path
from Application.sidecar.upload_limits import save_purchase_upload
from Application.sidecar.remote_processing_inputs import ANNUAL_8A_EXTENSIONS

router = APIRouter(prefix="/books/8a")


class InputQuery(BaseModel):
    gstin_folder: str
    base_dir: str = ""
    fy: str


class CleanupQuery(BaseModel):
    gstin_folder: str
    base_dir: str = ""
    paths: list[str]


async def _root(user, base_dir: str, folder: str) -> Path:
    from Application.sidecar.config import resolve_default_download_dir
    from Application.sidecar.routes.reco_books import _resolve_download_dir
    root = resolve_default_download_dir()
    if base_dir and _resolve_download_dir(base_dir).resolve() != root.resolve():
        raise HTTPException(403, "The downloads folder does not match the saved client location.")
    await authorize_folder(user, folder)
    validate_folder_path(root, folder)
    return root


def _contained(path: Path, parent: Path, root: Path) -> Path:
    from Application.sidecar.notice_paths import _has_reparse_or_symlink
    try:
        if _has_reparse_or_symlink(root, path):
            raise HTTPException(403, "Linked files and folders are not allowed.")
    except ValueError as exc:
        raise HTTPException(403, "The selected file is outside the permitted folder.") from exc
    resolved = path.resolve()
    try:
        resolved.relative_to(parent.resolve())
        resolved.relative_to((root.resolve()))
    except ValueError as exc:
        raise HTTPException(403, "The selected file is outside the permitted folder.") from exc
    if not parent.resolve().is_relative_to(root.resolve()):
        raise HTTPException(403, "The selected folder is outside the permitted client.")
    return resolved


def _year(fy: str) -> str:
    if not re.fullmatch(r"\d{4}-\d{2}", fy):
        raise HTTPException(422, "Select a valid financial year.")
    return fy


@router.post("/list")
async def list_inputs(query: InputQuery, user=Depends(current_user)):
    root = await _root(user, query.base_dir, query.gstin_folder)
    client = root / query.gstin_folder
    folder = table8a_dir(root, query.gstin_folder, _year(query.fy))
    _contained(folder, client, client)
    files = []
    if folder.is_dir():
        for path in sorted(folder.iterdir(), key=lambda item: item.name.lower()):
            if path.suffix.lower() not in {".xlsx", ".xls", ".zip"} or not path.is_file():
                continue
            try:
                resolved = _contained(path, folder, client)
            except HTTPException:
                continue
            try:
                if path.suffix.lower() in XLSX_INPUT_SUFFIXES:
                    xlsx_sheet_names(resolved)
            except (ValueError, OSError) as exc:
                files.append({"name": path.name, "path": "", "error": str(exc) if isinstance(exc, ValueError) else "The workbook could not be read."})
                continue
            files.append({"name": path.name, "path": str(resolved)})
    return {"files": files}


@router.post("/upload")
async def upload_input(gstin_folder: str = Form(...), base_dir: str = Form(""), fy: str = Form(...),
                       save: bool = Form(True), file: UploadFile = File(...), user=Depends(current_user)):
    from Application.sidecar.routes.reco_books import _next_available_path
    root = await _root(user, base_dir, gstin_folder)
    client = root / gstin_folder
    fy = _year(fy)
    name = Path(str(file.filename or "")).name
    if Path(name).suffix.lower() not in ANNUAL_8A_EXTENSIONS:
        raise HTTPException(400, "Select an .xlsx or ZIP file.")
    folder = table8a_dir(root, gstin_folder, fy) if save else imports_dir(root, gstin_folder) / ".table8a-temporary" / uuid.uuid4().hex
    _contained(folder, client, client)
    folder.mkdir(parents=True, exist_ok=True)
    target = _next_available_path(folder, name)
    await save_purchase_upload(file, target)
    try:
        if target.suffix.lower() in XLSX_INPUT_SUFFIXES:
            xlsx_sheet_names(target)
    except (ValueError, OSError) as exc:
        target.unlink(missing_ok=True)
        raise HTTPException(400, str(exc) if isinstance(exc, ValueError) else "The workbook could not be read.") from exc
    return {"stored_path": str(target.resolve()), "file_name": target.name}


@router.post("/cleanup")
async def cleanup(query: CleanupQuery, user=Depends(current_user)):
    root = await _root(user, query.base_dir, query.gstin_folder)
    client = root / query.gstin_folder
    temporary = imports_dir(root, query.gstin_folder) / ".table8a-temporary"
    for raw in query.paths:
        path = _contained(Path(raw), temporary, client)
        if path.is_file():
            path.unlink()
    return {"ok": True}
