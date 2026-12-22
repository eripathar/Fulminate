"""HTTP transfer adapter; all paths originate from authorized backend records."""
from __future__ import annotations

from Application.storage_paths import processing_temp

import asyncio
import mimetypes
from uuid import UUID
from urllib.parse import quote

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, ConfigDict

from Application.sidecar.downloads_file_artifacts import ArtifactResolutionError, resolve_artifact_file
from Application.sidecar.remote_files import TRANSFER_CHUNK_BYTES
from Application.sidecar.remote_permissions import TRANSFER_PERMISSION_HEADER, TransferError
from Application.sidecar.remote_services import remote_services
from Application.sidecar.remote_uploads import InputDeclaration, UploadSizeExceeded, WorkflowUploadPolicy

router = APIRouter()


class DownloadPermissionRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    client_id: str | None = None
    revision: str = ""


class FileDeclaration(BaseModel):
    model_config = ConfigDict(extra="forbid")
    filename: str
    byte_size: int
    sha256: str = ""


class UploadRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    workflow: str
    client_id: str | None = None
    files: list[FileDeclaration]
    missing: dict[str, list[str]] = {}
    return_type: str = ""


def unavailable() -> HTTPException:
    return HTTPException(404, "The selected file or upload is unavailable. Refresh or rescan files.")


@router.post("/files/{file_id}/download-permission")
async def download_permission(file_id: str, payload: DownloadPermissionRequest, request: Request) -> dict:
    from Application.sidecar.routes.remote import selected_customer
    services = remote_services(request)
    context = services.context(request, payload.client_id)
    try:
        try:
            entry = services.outputs.resolve(context, file_id)
        except TransferError:
            # Generated handles also parse as UUIDs; resolve the run registry first.
            identifier = UUID(file_id)
            if identifier.version != 7:
                raise TransferError("Invalid permanent file identity.")
            if not payload.client_id:
                raise TransferError("Select a customer.")
            root, folder = selected_customer(request, payload.client_id)
            path = await asyncio.to_thread(resolve_artifact_file, root, folder, file_id,
                                           expected_revision=payload.revision)
            entry = await asyncio.to_thread(services.outputs.publish, context, "original", root, path,
                                            media_type=mimetypes.guess_type(path.name)[0] or "application/octet-stream")
        def verify_file():
            with services.outputs.open_verified(context, entry.file_id):
                pass
        await asyncio.to_thread(verify_file)
        token = services.permissions.issue(context, "download", entry.file_id, entry.byte_size, entry.sha256)
        return {"permission": token, "file": entry.descriptor()}
    except (ValueError, ArtifactResolutionError, OSError):
        raise unavailable() from None


@router.get("/transfer/download")
async def download(request: Request, client_id: str | None = None) -> StreamingResponse:
    services = remote_services(request)
    context = services.context(request, client_id)
    opened = None
    try:
        claim = services.permissions.verify(request.headers.get(TRANSFER_PERMISSION_HEADER, ""), context, "download")
        opened = services.outputs.open_verified(context, claim.resource_id)
        entry, handle = await asyncio.to_thread(opened.__enter__)
        if entry.byte_size != claim.byte_size or entry.sha256 != claim.sha256:
            raise TransferError("The selected file changed.")
    except (TransferError, OSError):
        if opened is not None:
            opened.__exit__(None, None, None)
        raise unavailable() from None

    async def chunks():
        try:
            remaining = entry.byte_size
            while remaining:
                chunk = await asyncio.to_thread(handle.read, min(TRANSFER_CHUNK_BYTES, remaining))
                if not chunk:
                    break
                remaining -= len(chunk)
                yield chunk
        finally:
            opened.__exit__(None, None, None)

    return StreamingResponse(chunks(), media_type=entry.media_type, headers={
        "Content-Length": str(entry.byte_size), "Cache-Control": "no-store",
        "Content-Disposition": "attachment; filename*=UTF-8''" + quote(entry.filename, safe=""),
    })


@router.post("/uploads")
async def authorize_upload(payload: UploadRequest, request: Request) -> dict:
    from Application.sidecar.routes.remote import selected_customer
    from Application.sidecar.routes.return_import import MAX_BATCH_BYTES, MAX_BATCH_FILES
    from Application.business_workflows.manual_return_review import SUPPORTED_SUFFIXES
    services = remote_services(request)
    context = services.context(request, payload.client_id)
    if payload.workflow == "return-import":
        if not payload.client_id:
            raise HTTPException(422, "Select a saved customer for return import.")
        root, _folder = selected_customer(request, payload.client_id)
        policy = WorkflowUploadPolicy(payload.workflow, processing_temp("remote-inputs"),
                                      frozenset(SUPPORTED_SUFFIXES), max_files=MAX_BATCH_FILES, max_total_bytes=MAX_BATCH_BYTES)
    elif payload.workflow in {"pdf-password", "search-tp"}:
        from Application.sidecar.routes.remote import app_root
        from Application.sidecar.remote_pdf import pdf_policy
        from Application.sidecar.remote_search import search_policy
        if payload.workflow == "pdf-password" and payload.client_id is not None:
            raise HTTPException(422, "This PDF utility uses a standalone upload.")
        if payload.client_id:
            selected_customer(request, payload.client_id)
        policy = (pdf_policy if payload.workflow == "pdf-password" else search_policy)(app_root(request))
    else:
        raise HTTPException(422, "This workflow upload adapter is not available yet.")
    try:
        value = services.uploads.authorize(context, policy, [InputDeclaration(**item.model_dump()) for item in payload.files])
    except TransferError:
        raise HTTPException(422, "The selected files do not meet this workflow's existing input requirements.") from None
    if payload.workflow == "return-import":
        services.import_arguments[str(value["upload_id"])] = {"missing": payload.missing, "return_type": payload.return_type}
    return value


@router.post("/uploads/{upload_id}/files/{slot_id}/permission")
def upload_permission(upload_id: str, slot_id: str, request: Request, client_id: str | None = None) -> dict:
    services = remote_services(request)
    try:
        return {"permission": services.uploads.permission(services.context(request, client_id), upload_id, slot_id)}
    except TransferError:
        raise unavailable() from None


@router.post("/transfer/upload")
async def upload(request: Request, client_id: str | None = None) -> dict:
    services = remote_services(request)
    try:
        declared = int(request.headers["content-length"]) if "content-length" in request.headers else None
        if declared is not None and declared < 0:
            raise ValueError
    except ValueError:
        raise HTTPException(400, "Invalid request length.") from None
    try:
        return await services.uploads.receive(services.context(request, client_id),
                                              request.headers.get(TRANSFER_PERMISSION_HEADER, ""), request.stream(),
                                              declared_length=declared)
    except UploadSizeExceeded:
        raise HTTPException(413, "Request exceeds the workflow limit.") from None
    except (TransferError, OSError):
        raise HTTPException(422, "File receipt failed. Check upload status before selecting the files again.") from None


@router.get("/uploads/{upload_id}")
def upload_status(upload_id: str, request: Request, client_id: str | None = None) -> dict:
    services = remote_services(request)
    try:
        return services.uploads.status(services.context(request, client_id), upload_id)
    except TransferError:
        raise unavailable() from None


@router.delete("/uploads/{upload_id}")
def cancel_upload(upload_id: str, request: Request, client_id: str | None = None) -> dict:
    services = remote_services(request)
    try:
        return services.uploads.cancel(services.context(request, client_id), upload_id)
    except TransferError:
        raise HTTPException(409, "The upload cannot be cancelled. Reconcile its status first.") from None
