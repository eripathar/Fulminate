from __future__ import annotations

from pathlib import Path

from fastapi import APIRouter, Depends, HTTPException, Query
from starlette.concurrency import run_in_threadpool
from Application.security.authentication.routes import current_user
from Application.sidecar.client_access import authorize_client, authorize_folder
from Application.downloads.availability_sync import resolve_gstin_folder

from Application.business_workflows.gst_portal_session_workflow import connect_saved_gst_client
from Application.resource_coordination import ResourceKey, local_resource_coordinator, resource_busy_detail
from Application.sidecar.config import resolve_app_root, resolve_default_download_dir
from Application.sidecar.downloads_file_artifacts import ArtifactResolutionError, resolve_artifact_file
from Application.sidecar.downloads_runtime import get_downloads_runtime
from Application.sidecar.folder_open import open_file_with_default, open_path_in_front
from Application.sidecar.models import (
    DownloadsConnectRequest,
    DownloadsConnectResponse,
    DownloadsMatrixResponse,
    DownloadsSyncRequest,
    DownloadsSyncResponse,
)

router = APIRouter(prefix="/api/downloads", tags=["downloads"])

_APP_ROOT = resolve_app_root()


def _runtime():
    return get_downloads_runtime(resolve_default_download_dir(_APP_ROOT))


async def _authorize_folder(user, folder: str, gstin: str = "") -> str:
    resolved = resolve_gstin_folder(resolve_default_download_dir(_APP_ROOT), folder, gstin)
    await authorize_folder(user, resolved, gstin=gstin)
    return resolved


@router.get("/matrix", response_model=DownloadsMatrixResponse)
async def downloads_matrix(
    gstin_folder: str = Query(default=""),
    gstin: str = Query(default=""),
    user=Depends(current_user),
) -> DownloadsMatrixResponse:
    await _authorize_folder(user, gstin_folder, gstin)
    try:
        payload = _runtime().get_matrix_payload(gstin_folder=gstin_folder, gstin=gstin)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    return DownloadsMatrixResponse.model_validate(payload)


@router.post("/sync", response_model=DownloadsSyncResponse, status_code=202)
async def trigger_downloads_sync(req: DownloadsSyncRequest, user=Depends(current_user)) -> DownloadsSyncResponse:
    folder = await _authorize_folder(user, req.gstin_folder, req.gstin)
    if not str(folder or "").strip():
        raise HTTPException(status_code=400, detail="A GSTIN folder is required to sync downloads.")

    try:
        status = _runtime().request_sync(str(folder), rebuild_index=req.rebuild_index)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    return DownloadsSyncResponse(gstin_folder=str(folder), status=status)


async def connect_downloads(req: DownloadsConnectRequest) -> DownloadsConnectResponse:
    resource_key = ResourceKey.portal(req.login_id, "GST")
    resource = await local_resource_coordinator.try_acquire(resource_key)
    if resource is None:
        raise HTTPException(status_code=409, detail=resource_busy_detail(resource_key))
    try:
        async with resource:
            connected = await connect_saved_gst_client(
                login_id=req.login_id,
                username=req.username,
                expected_client_id=req.client_id,
                expected_gstin=req.gstin,
                gstin_folder=req.gstin_folder,
            )
    except RuntimeError as exc:
        # Expected identity, saved-login, and portal-readiness failures are
        # actionable request failures, not sidecar crashes.
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    except Exception as exc:
        raise HTTPException(status_code=500, detail="Downloads connection could not be started.") from exc

    return DownloadsConnectResponse(
        session_id=connected.session_id,
        status="password_expired" if connected.auth_condition == "password_expired" else "connected",
        gstin=connected.gstin,
        gstin_folder=connected.gstin_folder,
    )


@router.post("/connect", response_model=DownloadsConnectResponse)
async def authorized_connect_downloads(req: DownloadsConnectRequest, user=Depends(current_user)) -> DownloadsConnectResponse:
    await authorize_client(user, req.client_id)
    return await connect_downloads(req)


async def reveal_download_file(
    artifact_id: str,
    gstin_folder: str = Query(default=""),
    revision: str = Query(default=""),
) -> dict[str, str]:
    """
    Reveal a downloaded file in the OS file manager.

    Uses the artifact ID to securely resolve the file path without exposing
    the full path from the frontend. Opens the containing folder and selects
    the file when supported by the file manager.

    Args:
        artifact_id: Permanent file ID; legacy positions also require the displayed revision
        gstin_folder: The GSTIN folder containing the file

    Returns:
        {"status": "revealed", "file_name": "..."}

    Raises:
        HTTPException(400): Invalid artifact ID
        HTTPException(404): File not found or artifact cannot be resolved
        HTTPException(500): OS open failed
    """
    gstin_folder_str = str(gstin_folder).strip()
    if not gstin_folder_str:
        raise HTTPException(status_code=400, detail="GSTIN folder is required")

    try:
        file_path = resolve_artifact_file(Path(resolve_default_download_dir(_APP_ROOT)), gstin_folder_str, artifact_id, expected_revision=revision)
    except ArtifactResolutionError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc

    try:
        await run_in_threadpool(open_path_in_front, file_path, select_file=True)
        return {"status": "revealed", "file_name": file_path.name}
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail="The selected file is no longer available. Rescan files.") from exc
    except Exception as exc:
        raise HTTPException(status_code=500, detail="The selected file could not be opened.") from exc


async def open_download_file(
    artifact_id: str,
    gstin_folder: str = Query(default=""),
    revision: str = Query(default=""),
) -> dict[str, str]:
    """
    Open a downloaded file with its default OS application.

    Uses the artifact ID to securely resolve the file path without exposing
    the full path from the frontend. Opens the file using the system default
    application (e.g., Acrobat for PDF, Excel for XLSX).

    Args:
        artifact_id: Permanent file ID; legacy positions also require the displayed revision
        gstin_folder: The GSTIN folder containing the file

    Returns:
        {"status": "opened", "file_name": "..."}

    Raises:
        HTTPException(400): Invalid artifact ID
        HTTPException(404): File not found or artifact cannot be resolved
        HTTPException(500): OS open failed
    """
    gstin_folder_str = str(gstin_folder).strip()
    if not gstin_folder_str:
        raise HTTPException(status_code=400, detail="GSTIN folder is required")

    try:
        file_path = resolve_artifact_file(Path(resolve_default_download_dir(_APP_ROOT)), gstin_folder_str, artifact_id, expected_revision=revision)
    except ArtifactResolutionError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc

    try:
        open_file_with_default(file_path)
        return {"status": "opened", "file_name": file_path.name}
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail="The selected file is no longer available. Rescan files.") from exc
    except Exception as exc:
        raise HTTPException(status_code=500, detail="The selected file could not be opened.") from exc


@router.post("/files/{artifact_id}/reveal")
async def authorized_reveal_download_file(artifact_id: str, gstin_folder: str = Query(default=""), revision: str = Query(default=""), user=Depends(current_user)) -> dict[str, str]:
    await _authorize_folder(user, gstin_folder)
    return await reveal_download_file(artifact_id, gstin_folder, revision)


@router.post("/files/{artifact_id}/open")
async def authorized_open_download_file(artifact_id: str, gstin_folder: str = Query(default=""), revision: str = Query(default=""), user=Depends(current_user)) -> dict[str, str]:
    await _authorize_folder(user, gstin_folder)
    return await open_download_file(artifact_id, gstin_folder, revision)
