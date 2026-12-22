from __future__ import annotations

import asyncio
import logging
from pathlib import Path
import tempfile
import uuid
from typing import Any, Literal

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, ConfigDict, Field
from starlette.datastructures import UploadFile
from starlette.formparsers import MultiPartException

from Application.processing.source_files.file_access import SourceFileInUseError
from Application.processing.source_files.xlsx_workbook import InvalidXlsxError, XLSX_INPUT_SUFFIXES
from Application.sidecar.activity_service import activity_service
from Application.sidecar.config import resolve_app_root, resolve_default_download_dir
from Application.sidecar.folder_open import open_path_in_front
from Application.sidecar.routes.utilities import _ensure_local_authenticated_sidecar
from Application.security.authentication.routes import current_user
from Application.sidecar.client_access import authorize_typed_paths
router = APIRouter(prefix="/api/utilities/self-invoices", tags=["utilities"])

LOGGER = logging.getLogger(__name__)
MAX_WORKBOOK_BYTES = 100 * 1024 * 1024
_READ_CHUNK_BYTES = 1024 * 1024
_GENERATION_LOCK = asyncio.Lock()


class SelfInvoicePathPreflightRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    path: str = Field(min_length=1)
    merge_repeated_rows: bool = False


class SelfInvoicePathGenerateRequest(SelfInvoicePathPreflightRequest):
    expected_sha256: str = Field(pattern=r"^[a-f0-9]{64}$")
    pdf_output: Literal["separate", "merged", "both"] = "separate"
    engine: Literal["reportlab", "excel"] = "reportlab"


@router.get("/defaults")
async def self_invoice_defaults(request: Request) -> dict[str, Any]:
    _ensure_local_authenticated_sidecar(request)
    return {
        "default_output_dir": str((resolve_default_download_dir(resolve_app_root()) / "RCM Self Invoices")),
        "max_workbook_bytes": MAX_WORKBOOK_BYTES,
        "local_sidecar_only": True,
    }


@router.post("/template")
async def create_self_invoice_input_template(request: Request) -> dict[str, str]:
    from Application.utilities.self_invoice.workflow import create_input_template

    _ensure_local_authenticated_sidecar(request)
    try:
        path = await asyncio.to_thread(create_input_template, (resolve_default_download_dir(resolve_app_root()) / "RCM Self Invoices"))
    except Exception as exc:
        LOGGER.exception("Could not create the RCM self-invoice input template.")
        raise HTTPException(status_code=500, detail="Could not create the self-invoice template.") from exc
    return {"stored_path": str(path), "file_name": path.name}


@router.post("/preflight-path")
async def preflight_self_invoice_path(
    payload: SelfInvoicePathPreflightRequest,
    request: Request,
    user=Depends(current_user),
) -> dict[str, Any]:
    _ensure_local_authenticated_sidecar(request)
    await authorize_typed_paths(request, user, [payload.path])
    source = _validated_local_workbook(payload.path)
    return await _run_preflight(
        source,
        merge_repeated_rows=payload.merge_repeated_rows,
        allow_local_assets=True,
    )


@router.post("/preflight-upload")
async def preflight_self_invoice_upload(request: Request) -> dict[str, Any]:
    _ensure_local_authenticated_sidecar(request)
    with tempfile.TemporaryDirectory(prefix="fulminate-self-invoice-preflight-") as temp_dir:
        source, fields = await _stage_upload(request, Path(temp_dir))
        return await _run_preflight(
            source,
            merge_repeated_rows=_form_bool(fields, "merge_repeated_rows"),
            allow_local_assets=False,
        )


@router.post("/generate-path")
async def generate_self_invoice_path(
    payload: SelfInvoicePathGenerateRequest,
    request: Request,
    user=Depends(current_user),
) -> dict[str, Any]:
    _ensure_local_authenticated_sidecar(request)
    await authorize_typed_paths(request, user, [payload.path])
    source = _validated_local_workbook(payload.path)
    return await _run_generation(
        source,
        expected_sha256=payload.expected_sha256,
        merge_repeated_rows=payload.merge_repeated_rows,
        pdf_output=payload.pdf_output,
        engine=payload.engine,
        allow_local_assets=True,
    )


@router.post("/generate-upload")
async def generate_self_invoice_upload(request: Request) -> dict[str, Any]:
    _ensure_local_authenticated_sidecar(request)
    with tempfile.TemporaryDirectory(prefix="fulminate-self-invoice-generate-") as temp_dir:
        source, fields = await _stage_upload(request, Path(temp_dir))
        expected_sha256 = str(fields.get("expected_sha256") or "").strip().lower()
        if len(expected_sha256) != 64 or any(character not in "0123456789abcdef" for character in expected_sha256):
            raise HTTPException(status_code=400, detail="Run preflight again before generating invoices.")
        pdf_output = str(fields.get("pdf_output") or "separate").strip().lower()
        if pdf_output not in {"separate", "merged", "both"}:
            raise HTTPException(status_code=400, detail="Invalid PDF output selection.")
        engine = str(fields.get("engine") or "reportlab").strip().lower()
        if engine not in {"reportlab", "excel"}:
            raise HTTPException(status_code=400, detail="Invalid invoice output engine.")
        return await _run_generation(
            source,
            expected_sha256=expected_sha256,
            merge_repeated_rows=_form_bool(fields, "merge_repeated_rows"),
            pdf_output=pdf_output,
            engine=engine,
            allow_local_assets=False,
        )


def _validated_local_workbook(raw_path: str) -> Path:
    text = str(raw_path or "").strip()
    if text.startswith(("\\\\", "//")):
        raise HTTPException(status_code=400, detail="Network workbook paths are not supported.")
    raw = Path(text).expanduser()
    if raw.is_symlink():
        raise HTTPException(status_code=400, detail="Symbolic-link workbooks are not supported.")
    try:
        source = raw.resolve(strict=True)
    except OSError as exc:
        raise HTTPException(status_code=400, detail="The selected workbook was not found.") from exc
    if not source.is_file() or source.suffix.lower() not in XLSX_INPUT_SUFFIXES:
        raise HTTPException(status_code=400, detail="Select one regular .xlsx workbook.")
    if source.stat().st_size > MAX_WORKBOOK_BYTES:
        raise HTTPException(status_code=413, detail="The workbook exceeds the 100 MB limit.")
    return source


async def _stage_upload(request: Request, temp_dir: Path) -> tuple[Path, dict[str, Any]]:
    try:
        async with request.form(max_files=1, max_fields=8, max_part_size=MAX_WORKBOOK_BYTES) as form:
            upload = form.get("file")
            if not isinstance(upload, UploadFile):
                raise HTTPException(status_code=400, detail="Select one .xlsx workbook.")
            filename = Path(str(upload.filename or "")).name
            if not filename or Path(filename).suffix.lower() not in XLSX_INPUT_SUFFIXES:
                raise HTTPException(status_code=400, detail="Select one .xlsx workbook.")
            staged = temp_dir / filename
            file_bytes = 0
            try:
                with staged.open("xb") as handle:
                    while chunk := await upload.read(_READ_CHUNK_BYTES):
                        file_bytes += len(chunk)
                        if file_bytes > MAX_WORKBOOK_BYTES:
                            raise HTTPException(status_code=413, detail="The workbook exceeds the 100 MB limit.")
                        handle.write(chunk)
            finally:
                await upload.close()
            fields = {str(key): value for key, value in form.multi_items() if key != "file"}
            return staged, fields
    except MultiPartException as exc:
        raise HTTPException(status_code=413, detail="The workbook upload exceeds the allowed size.") from exc


def _form_bool(fields: dict[str, Any], key: str) -> bool:
    return str(fields.get(key) or "").strip().lower() in {"1", "true", "yes", "on"}


async def _run_preflight(
    source: Path,
    *,
    merge_repeated_rows: bool,
    allow_local_assets: bool,
) -> dict[str, Any]:
    from Application.utilities.self_invoice.workflow import preflight_workbook

    try:
        return await asyncio.to_thread(
            preflight_workbook,
            source,
            merge_repeated_rows=merge_repeated_rows,
            allow_local_assets=allow_local_assets,
        )
    except (InvalidXlsxError, SourceFileInUseError) as exc:
        raise HTTPException(400, str(exc)) from exc
    except Exception as exc:
        raise HTTPException(
            status_code=400,
            detail="Could not read the selected self-invoice workbook.",
        ) from exc


async def _run_generation(
    source: Path,
    *,
    expected_sha256: str,
    merge_repeated_rows: bool,
    pdf_output: str,
    engine: str,
    allow_local_assets: bool,
) -> dict[str, Any]:
    from Application.utilities.self_invoice.workflow import fingerprint_file, generate_from_workbook

    if _GENERATION_LOCK.locked():
        raise HTTPException(status_code=409, detail="Another self-invoice run is already processing.")
    if await asyncio.to_thread(fingerprint_file, source) != expected_sha256:
        raise HTTPException(status_code=409, detail="The selected workbook changed after preflight. Run preflight again.")

    job_id = uuid.uuid4().hex
    activity_id = activity_service.publish(
        source_type="rcm_self_invoice",
        source_job_id=job_id,
        title="Generate RCM self-invoices",
        status="running",
        percent=10,
        message="Validating the self-invoice workbook.",
    )
    await _GENERATION_LOCK.acquire()
    try:
        result = await asyncio.to_thread(
            generate_from_workbook,
            source,
            (resolve_default_download_dir(resolve_app_root()) / "RCM Self Invoices"),
            expected_sha256=expected_sha256,
            merge_repeated_rows=merge_repeated_rows,
            pdf_output=pdf_output,
            engine=engine,
            allow_local_assets=allow_local_assets,
        )
    except (ValueError, RuntimeError, PermissionError) as exc:
        activity_service.publish(
            source_type="rcm_self_invoice",
            source_job_id=job_id,
            title="Generate RCM self-invoices",
            status="failed",
            percent=100,
            message="Self-invoice generation failed.",
            notify=True,
        )
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except Exception as exc:
        LOGGER.exception("RCM self-invoice generation failed.")
        activity_service.publish(
            source_type="rcm_self_invoice",
            source_job_id=job_id,
            title="Generate RCM self-invoices",
            status="failed",
            percent=100,
            message="Self-invoice generation failed.",
            notify=True,
        )
        raise HTTPException(status_code=500, detail="Self-invoice generation failed.") from exc
    finally:
        _GENERATION_LOCK.release()

    run_dir = Path(result["run_dir"])
    message = f"Generated {result['generated']} invoice(s); skipped {result['skipped']}."
    activity_status = "succeeded" if result["generated"] else "failed"
    activity_service.publish(
        source_type="rcm_self_invoice",
        source_job_id=job_id,
        title="Generate RCM self-invoices",
        status=activity_status,
        percent=100,
        message=message,
        notify=True,
        open_folder=lambda folder=run_dir: open_path_in_front(folder),
    )
    return {
        **result,
        "activity_id": activity_id,
        "open_target": "folder",
        "message": message,
    }
