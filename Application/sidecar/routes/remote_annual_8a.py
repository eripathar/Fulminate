"""Client-owned remote access to saved annual Table 8A inputs."""
from __future__ import annotations

import hashlib
import re
from pathlib import Path

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, ConfigDict

from Application.processing.source_files.xlsx_workbook import InvalidXlsxError, XLSX_INPUT_SUFFIXES, xlsx_sheet_names
from Application.business_workflows.private_destinations import checked_destination
from Application.path_layout import table8a_dir
from Application.processing.source_files.read_files import MAX_SOURCE_BYTES
from Application.sidecar.remote_files import TRANSFER_CHUNK_BYTES, private_path, safe_filename
from Application.sidecar.remote_permissions import TransferError
from Application.sidecar.remote_processing_inputs import ANNUAL_8A_EXTENSIONS, retain_saved_source
from Application.sidecar.routes.remote_reco import dependencies

router = APIRouter()
WORKFLOW = "gstr8a_vs_2b"
EXTENSIONS = {".xlsx", ".xls", ".zip"}


class AnnualQuery(BaseModel):
    model_config = ConfigDict(extra="forbid")
    client_id: str
    fy: str


class SaveQuery(AnnualQuery):
    input_id: str


class ReleaseQuery(BaseModel):
    model_config = ConfigDict(extra="forbid")
    client_id: str
    input_id: str


def _folder(root: Path, folder: str, fy: str) -> Path:
    if not re.fullmatch(r"\d{4}-\d{2}", fy):
        raise TransferError("Select a valid financial year.")
    return checked_destination(root / folder, table8a_dir(root, folder, fy))


def list_saved(services, context, root: Path, folder: str, fy: str) -> dict:
    target = _folder(root, folder, fy)
    if not target.is_dir():
        return {"files": []}
    files = []
    for path in sorted(target.iterdir(), key=lambda value: value.name.lower()):
        if path.suffix.lower() not in EXTENSIONS:
            continue
        try:
            private_path(target, path)
            if path.stat().st_size > MAX_SOURCE_BYTES:
                raise TransferError("The selected file exceeds the supported size limit.")
            descriptor = retain_saved_source(services, context, root, folder, WORKFLOW, path)
            files.append({"name": path.name, **descriptor})
        except InvalidXlsxError as exc:
            files.append({"name": path.name, "error": str(exc)})
        except (ValueError, OSError):
            files.append({"name": path.name, "error": "This file cannot be read safely."})
    return {"files": files}


def save_input(services, context, root: Path, folder: str, fy: str, input_id: str) -> dict:
    target_dir = _folder(root, folder, fy)
    with services.inputs.open_verified(context, input_id, WORKFLOW) as (entry, stream):
        name = safe_filename(entry.filename)
        if Path(name).suffix.lower() not in ANNUAL_8A_EXTENSIONS:
            raise TransferError("Select an .xlsx or ZIP file.")
        target_dir.mkdir(parents=True, exist_ok=True)
        stem, suffix = Path(name).stem, Path(name).suffix
        index = 0
        while True:
            candidate = checked_destination(root / folder, target_dir / (name if index == 0 else f"{stem}_{index:03d}{suffix}"))
            try:
                output = candidate.open("xb")
            except FileExistsError:
                index += 1
                continue
            try:
                with output:
                    digest = hashlib.sha256()
                    while chunk := stream.read(TRANSFER_CHUNK_BYTES):
                        digest.update(chunk)
                        output.write(chunk)
                break
            except BaseException:
                candidate.unlink(missing_ok=True)
                raise
        try:
            if digest.hexdigest() != entry.sha256:
                raise TransferError("The selected input changed. Upload it again.")
            if candidate.suffix.lower() in XLSX_INPUT_SUFFIXES:
                xlsx_sheet_names(candidate)
            return {"name": candidate.name, **retain_saved_source(services, context, root, folder, WORKFLOW, candidate)}
        except BaseException:
            candidate.unlink(missing_ok=True)
            raise


@router.post("/reco/8a/list")
async def list_annual(payload: AnnualQuery, request: Request) -> dict:
    services, context, root, folder, _ = dependencies(request, payload.client_id)
    try:
        return await services.run_file_operation(list_saved, services, context, root, folder, payload.fy)
    except (ValueError, OSError):
        raise HTTPException(422, "Existing Table 8A files could not be loaded.") from None


@router.post("/reco/8a/save")
async def save_annual(payload: SaveQuery, request: Request) -> dict:
    services, context, root, folder, _ = dependencies(request, payload.client_id)
    async def operation():
        return await services.run_file_operation(save_input, services, context, root, folder, payload.fy, payload.input_id)
    try:
        return await services.invoke_once(context, request, payload.model_dump(), operation)
    except InvalidXlsxError as exc:
        raise HTTPException(422, str(exc)) from exc
    except (ValueError, OSError):
        raise HTTPException(422, "The Table 8A file could not be saved.") from None


@router.post("/reco/8a/release")
async def release_annual(payload: ReleaseQuery, request: Request) -> dict:
    services, context, _, _, _ = dependencies(request, payload.client_id)
    try:
        async with services.annual_input_lock:
            key = (context.binding, payload.input_id)
            if key in services.released_annual_inputs:
                return {"ok": True}
            with services.saved_input_lock:
                if any(entry.get("input_id") == payload.input_id for entry in services.saved_inputs.values()):
                    raise TransferError("Saved inputs cannot be removed from the temporary store.")
            from Application.sidecar.reco_coordination import reco_job_manager
            if any(job.get("client_id") == context.client_id and job.get("status") in {"running", "stopping"} for job in reco_job_manager.jobs.values()):
                raise HTTPException(409, "Wait for the reconciliation to finish before clearing inputs.")
            await services.run_file_operation(services.inputs.release, context, payload.input_id, WORKFLOW)
            services.released_annual_inputs.add(key)
    except (ValueError, OSError):
        raise HTTPException(404, "The temporary Table 8A input is unavailable.") from None
    return {"ok": True}
