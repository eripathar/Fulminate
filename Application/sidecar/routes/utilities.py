from __future__ import annotations

import asyncio
import os
import tempfile
import uuid
from pathlib import Path
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from pydantic import BaseModel, ConfigDict, Field
from starlette.datastructures import UploadFile
from starlette.formparsers import MultiPartException
from starlette.responses import FileResponse

from Application.sidecar.activity_service import activity_service
from Application.security.authentication.routes import current_user
from Application.sidecar.client_access import authorize_typed_paths
from Application.storage_paths import processing_temp, private_directory
from Application.sidecar.config import resolve_app_root, resolve_default_download_dir, resolve_sidecar_address
from Application.sidecar.folder_open import open_path_in_front
from Application.utilities.pdf_passwords import (
    PdfPasswordBatchResult,
    PdfPasswordInput,
    remove_pdf_passwords,
)

router = APIRouter(prefix="/api/utilities/pdf-password", tags=["utilities"])

MAX_PDF_FILES = 50
MAX_PDF_FILE_BYTES = 500 * 1024 * 1024
MAX_PDF_BATCH_BYTES = 5 * 1024 * 1024 * 1024
_READ_CHUNK_BYTES = 1024 * 1024
_UTILITY_LOCK = asyncio.Lock()
_BROWSER_ARTIFACTS: dict[str, Path] = {}
_LOOPBACK_HOSTS = {"127.0.0.1", "localhost", "::1"}


class PdfPathItem(BaseModel):
    model_config = ConfigDict(extra="forbid")
    selection_id: str = Field(min_length=1, max_length=128)
    path: str = Field(min_length=1)


class PdfPathBatchRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    items: list[PdfPathItem]
    password: str = ""
    output_dir: str = ""
    replace_originals: bool = False


@router.get("/defaults")
async def pdf_password_defaults(request: Request) -> dict[str, Any]:
    _ensure_local_authenticated_sidecar(request)
    return {
        "default_output_dir": str((resolve_default_download_dir(resolve_app_root()) / "PDFdecrypt")),
        "max_files": MAX_PDF_FILES,
        "max_file_bytes": MAX_PDF_FILE_BYTES,
        "max_batch_bytes": MAX_PDF_BATCH_BYTES,
        "local_sidecar_only": True,
    }


@router.post("/remove-paths")
async def remove_pdf_passwords_from_paths(
    payload: PdfPathBatchRequest,
    request: Request,
    user=Depends(current_user),
) -> dict[str, Any]:
    _ensure_local_authenticated_sidecar(request)
    await authorize_typed_paths(request, user, [item.path for item in payload.items] + [payload.output_dir or ""])
    _validate_password(payload.password)
    if _UTILITY_LOCK.locked():
        raise HTTPException(status_code=409, detail="Another PDF password-removal batch is already running.")

    items = _validated_path_items(payload.items)
    output_dir = _resolve_output_dir(payload.output_dir, required=not payload.replace_originals)
    await _UTILITY_LOCK.acquire()
    try:
        return await _process_batch(
            items,
            payload.password,
            output_dir=output_dir,
            replace_originals=payload.replace_originals,
        )
    finally:
        _UTILITY_LOCK.release()


@router.post("/remove-uploads")
async def remove_pdf_passwords_from_uploads(request: Request) -> dict[str, Any]:
    _ensure_local_authenticated_sidecar(request)
    if _UTILITY_LOCK.locked():
        raise HTTPException(status_code=409, detail="Another PDF password-removal batch is already running.")

    await _UTILITY_LOCK.acquire()
    try:
        with tempfile.TemporaryDirectory(prefix="fulminate-pdf-upload-") as temp_dir:
            items, password, output_dir, browser_downloads = await _stage_uploads(request, Path(temp_dir))
            return await _process_batch(
                items,
                password,
                output_dir=output_dir,
                replace_originals=False,
                browser_downloads=browser_downloads,
            )
    finally:
        _UTILITY_LOCK.release()


def _ensure_local_authenticated_sidecar(request: Request) -> None:
    if not bool(getattr(request.app.state, "sidecar_token_configured", False)):
        raise HTTPException(
            status_code=503,
            detail="PDF utilities require an authenticated local sidecar.",
        )
    configured_host = str(resolve_sidecar_address().host or "").strip().lower()
    if configured_host not in _LOOPBACK_HOSTS:
        raise HTTPException(
            status_code=403,
            detail="PDF utilities are available only through the local sidecar.",
        )


def _validate_password(password: str) -> None:
    if not isinstance(password, str) or not password.strip():
        raise HTTPException(status_code=400, detail="Enter the PDF password.")


def _validated_path_items(items: list[PdfPathItem]) -> list[PdfPasswordInput]:
    if not items:
        raise HTTPException(status_code=400, detail="Select at least one PDF.")
    if len(items) > MAX_PDF_FILES:
        raise HTTPException(status_code=413, detail=f"Select no more than {MAX_PDF_FILES} PDFs.")

    seen_ids: set[str] = set()
    seen_paths: set[str] = set()
    total_bytes = 0
    validated: list[PdfPasswordInput] = []
    for item in items:
        if item.selection_id in seen_ids:
            raise HTTPException(status_code=400, detail="PDF selection IDs must be unique.")
        seen_ids.add(item.selection_id)

        raw_path = Path(item.path).expanduser()
        if raw_path.is_symlink():
            raise HTTPException(status_code=400, detail=f"Symbolic-link PDFs are not supported: {raw_path.name}")
        try:
            path = raw_path.resolve(strict=True)
        except OSError as exc:
            raise HTTPException(status_code=400, detail=f"PDF not found: {raw_path.name}") from exc
        if not path.is_file() or path.suffix.lower() != ".pdf":
            raise HTTPException(status_code=400, detail=f"Only regular PDF files are supported: {path.name}")
        canonical = os.path.normcase(str(path))
        if canonical in seen_paths:
            raise HTTPException(status_code=400, detail=f"The same PDF was selected more than once: {path.name}")
        seen_paths.add(canonical)

        file_bytes = path.stat().st_size
        _validate_size(path.name, file_bytes)
        total_bytes += file_bytes
        if total_bytes > MAX_PDF_BATCH_BYTES:
            raise HTTPException(status_code=413, detail="The selected PDFs exceed the 5 GB batch limit.")
        validated.append(
            PdfPasswordInput(
                selection_id=item.selection_id,
                source_path=path,
                display_name=path.name,
            )
        )
    return validated


@router.get("/browser-downloads/{token}")
async def browser_download_artifact(token: str, request: Request) -> FileResponse:
    _ensure_local_authenticated_sidecar(request)
    path = _BROWSER_ARTIFACTS.get(token)
    if path is None or not path.is_file():
        raise HTTPException(status_code=404, detail="The browser download is no longer available.")
    return FileResponse(path, media_type="application/pdf", filename=path.name)


@router.post("/browser-downloads/{token}/complete", status_code=204)
async def complete_browser_download_artifact(token: str, request: Request) -> Response:
    _ensure_local_authenticated_sidecar(request)
    path = _BROWSER_ARTIFACTS.pop(token, None)
    if path is not None:
        _remove_browser_artifact(path)
    return Response(status_code=204)


async def _stage_uploads(
    request: Request,
    temp_dir: Path,
) -> tuple[list[PdfPasswordInput], str, Path, bool]:
    try:
        async with request.form(
            max_files=MAX_PDF_FILES,
            max_fields=MAX_PDF_FILES + 5,
            max_part_size=MAX_PDF_FILE_BYTES,
        ) as form:
            password = str(form.get("password") or "")
            _validate_password(password)
            browser_downloads = str(form.get("browser_downloads") or "").lower() == "true"
            output_dir = Path(tempfile.mkdtemp(prefix="pdf-browser-", dir=private_directory(processing_temp("pdf-browser")))) if browser_downloads else _resolve_output_dir(str(form.get("output_dir") or ""), required=True)
            uploads = list(form.getlist("files"))
            selection_ids = [str(value) for value in form.getlist("selection_ids")]
            if not uploads:
                raise HTTPException(status_code=400, detail="Select at least one PDF.")
            if len(uploads) > MAX_PDF_FILES:
                raise HTTPException(status_code=413, detail=f"Select no more than {MAX_PDF_FILES} PDFs.")
            if len(selection_ids) != len(uploads) or any(not value for value in selection_ids):
                raise HTTPException(status_code=400, detail="Each uploaded PDF requires a selection ID.")
            if len(set(selection_ids)) != len(selection_ids):
                raise HTTPException(status_code=400, detail="PDF selection IDs must be unique.")

            total_bytes = 0
            items: list[PdfPasswordInput] = []
            for index, (selection_id, upload) in enumerate(zip(selection_ids, uploads)):
                if not isinstance(upload, UploadFile):
                    raise HTTPException(status_code=400, detail="The upload payload is malformed.")
                filename = Path(str(upload.filename or "")).name
                if not filename or Path(filename).suffix.lower() != ".pdf":
                    raise HTTPException(status_code=400, detail="Only PDF files are supported.")
                staged = temp_dir / f"{index:03d}.pdf"
                file_bytes = 0
                try:
                    with staged.open("xb") as handle:
                        while chunk := await upload.read(_READ_CHUNK_BYTES):
                            file_bytes += len(chunk)
                            if file_bytes > MAX_PDF_FILE_BYTES:
                                raise HTTPException(
                                    status_code=413,
                                    detail=f"{filename} exceeds the 500 MB file limit.",
                                )
                            total_bytes += len(chunk)
                            if total_bytes > MAX_PDF_BATCH_BYTES:
                                raise HTTPException(
                                    status_code=413,
                                    detail="The uploaded PDFs exceed the 5 GB batch limit.",
                                )
                            handle.write(chunk)
                finally:
                    await upload.close()
                items.append(
                    PdfPasswordInput(
                        selection_id=selection_id,
                        source_path=staged,
                        display_name=filename,
                    )
                )
            return items, password, output_dir, browser_downloads
    except MultiPartException as exc:
        raise HTTPException(status_code=413, detail="The PDF upload exceeds the allowed request limits.") from exc


def _validate_size(name: str, file_bytes: int) -> None:
    if file_bytes > MAX_PDF_FILE_BYTES:
        raise HTTPException(status_code=413, detail=f"{name} exceeds the 500 MB file limit.")


def _resolve_output_dir(raw: str, *, required: bool) -> Path | None:
    text = str(raw or "").strip()
    if not text:
        if not required:
            return None
        path = (resolve_default_download_dir(resolve_app_root()) / "PDFdecrypt")
    else:
        path = Path(text).expanduser()
        if not path.is_absolute():
            raise HTTPException(status_code=400, detail="Save location must be an absolute folder path.")
    try:
        path = path.resolve()
        path.mkdir(parents=True, exist_ok=True)
        if not path.is_dir():
            raise OSError
        return path
    except OSError as exc:
        raise HTTPException(status_code=400, detail="The save location is not available or writable.") from exc


async def _process_batch(
    items: list[PdfPasswordInput],
    password: str,
    *,
    output_dir: Path | None,
    replace_originals: bool,
    browser_downloads: bool = False,
) -> dict[str, Any]:
    job_id = uuid.uuid4().hex
    activity_id = activity_service.publish(
        source_type="pdf_password_removal",
        source_job_id=job_id,
        title="Remove PDF passwords",
        status="running",
        percent=10,
        message=f"Processing {len(items)} PDF{'s' if len(items) != 1 else ''}.",
    )
    try:
        batch = await asyncio.to_thread(
            remove_pdf_passwords,
            items,
            password,
            output_dir=output_dir,
            replace_originals=replace_originals,
        )
        return _batch_response(batch, job_id=job_id, activity_id=activity_id, browser_downloads=browser_downloads)
    except Exception:
        activity_service.publish(
            source_type="pdf_password_removal",
            source_job_id=job_id,
            title="Remove PDF passwords",
            status="failed",
            percent=100,
            message="PDF password removal failed.",
            notify=True,
        )
        raise HTTPException(status_code=500, detail="PDF password removal failed.")


def _batch_response(
    batch: PdfPasswordBatchResult,
    *,
    job_id: str,
    activity_id: str,
    browser_downloads: bool = False,
) -> dict[str, Any]:
    output_paths = [
        item.output_path.resolve()
        for item in batch.results
        if item.output_path is not None and item.status != "failed"
    ]
    browser_tokens = {str(path): _register_browser_artifact(path) for path in output_paths} if browser_downloads else {}
    unique_folders = list(dict.fromkeys(path.parent for path in output_paths))
    open_file = (lambda path=output_paths[0]: open_path_in_front(path)) if len(output_paths) == 1 else None
    open_folder = (
        lambda folders=tuple(unique_folders): [open_path_in_front(folder) for folder in folders]
    ) if output_paths else None
    message = (
        f"Unlocked {batch.unlocked}; already unlocked {batch.already_unlocked}; "
        f"failed {batch.failed}."
    )
    activity_service.publish(
        source_type="pdf_password_removal",
        source_job_id=job_id,
        title="Remove PDF passwords",
        status="succeeded" if batch.failed < batch.total else "failed",
        percent=100,
        message=message,
        notify=True,
        open_file=None if browser_downloads else open_file,
        open_folder=None if browser_downloads else open_folder,
    )
    return {
        "total": batch.total,
        "unlocked": batch.unlocked,
        "already_unlocked": batch.already_unlocked,
        "failed": batch.failed,
        "activity_id": activity_id,
        "open_target": None if browser_downloads else "file" if len(output_paths) == 1 else "folder" if output_paths else None,
        "folder_count": 0 if browser_downloads else len(unique_folders),
        "results": [
            {
                "selection_id": item.selection_id,
                "display_name": item.display_name,
                "status": item.status,
                "output_path": None if browser_downloads else str(item.output_path) if item.output_path is not None else None,
                "browser_download_token": browser_tokens.get(str(item.output_path.resolve())) if item.output_path is not None else None,
                "browser_file_name": item.output_path.name if browser_downloads and item.output_path is not None else None,
                "error_code": item.error_code,
                "message": item.message,
            }
            for item in batch.results
        ],
    }


def _register_browser_artifact(path: Path) -> str:
    token = uuid.uuid4().hex
    _BROWSER_ARTIFACTS[token] = path
    return token


def _remove_browser_artifact(path: Path) -> None:
    try:
        path.unlink(missing_ok=True)
        path.parent.rmdir()
    except OSError:
        pass
