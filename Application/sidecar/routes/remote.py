"""Private browser adapters. Local path-based contracts are never exposed here."""
from __future__ import annotations

import asyncio
from pathlib import Path

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, ConfigDict

from Application.credentials.service import get_credential_service
from Application.sidecar.config import resolve_app_root, resolve_default_download_dir
from Application.sidecar.remote_shell import customer_folder, project_customer, project_matrix
from Application.sidecar.routes.app_update import may_receive_upcoming_access_events
from Application.sidecar.security import require_scope
from Application.security.authentication.routes import UserIdentity, current_user, request_user
from Application.security.authorization.service import filter_clients, require_client_access

router = APIRouter(prefix="/api/remote", tags=["remote-browser"],
                   dependencies=[Depends(require_scope("remote:business"))])
from Application.sidecar.remote_recovery import router as recovery_router
router.include_router(recovery_router)


class CustomerRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    client_id: str


class RescanRequest(CustomerRequest):
    rebuild_index: bool = False


def app_root(request: Request) -> Path:
    registry = request.app.state.module_registry
    return Path(getattr(registry, "app_root", resolve_app_root()))


def download_root(request: Request) -> Path:
    # Use the same configured backend Downloads location as the desktop.
    return resolve_default_download_dir()


def selected_customer(request: Request, client_id: str) -> tuple[Path, str]:
    root = download_root(request)
    try:
        user = request_user(request)
        require_client_access(user, client_id, get_credential_service().database)
        return root, customer_folder(get_credential_service(), root, client_id)
    except KeyError:
        raise HTTPException(404, "The selected customer is unavailable.") from None
    except ValueError:
        raise HTTPException(422, "This customer has no saved GST Downloads folder.") from None


@router.get("/health")
def health() -> dict:
    return {"status": "ok"}


@router.get("/runtime")
def runtime() -> dict:
    return {"mode": "remote_browser", "native_actions": False,
            "portal_location": "server", "processing_location": "server"}


@router.get("/clients")
async def clients(request: Request, user: UserIdentity = Depends(current_user)) -> dict:
    records = await asyncio.to_thread(get_credential_service().list_clients)
    allowed = filter_clients(user, records, get_credential_service().database)

    def project_clients() -> list[dict]:
        root = download_root(request)
        return [project_customer(dict(record), root) for record in allowed]

    projected = await asyncio.to_thread(project_clients) if allowed else []
    return {"clients": projected, "default_download_dir": ""}


@router.get("/segments")
async def segments(user: UserIdentity = Depends(current_user)) -> dict:
    records = await asyncio.to_thread(get_credential_service().list_clients)
    allowed = filter_clients(user, records, get_credential_service().database)
    names = {name for client in allowed for name in client.get("segments", [])}
    catalog = await asyncio.to_thread(get_credential_service().list_segments)
    return {"segments": catalog if user.role == "admin" else [segment for segment in catalog if segment.get("display_name") in names]}


@router.get("/modules")
def modules(request: Request) -> dict:
    return request.app.state.module_registry.api_response()


@router.get("/browser/mode")
def browser_mode() -> dict:
    from Application.sidecar.session_store import get_current_mode
    return {"mode": get_current_mode(), "session_saved": False}


@router.get("/activity/events")
async def events(request: Request) -> StreamingResponse:
    from Application.sidecar.change_stream import change_stream

    stream = change_stream.events(lambda: may_receive_upcoming_access_events(request))
    return StreamingResponse(stream, media_type="text/event-stream", headers={"Cache-Control": "no-store"})


@router.post("/downloads/matrix")
async def matrix(payload: CustomerRequest, request: Request) -> dict:
    from Application.sidecar.downloads_runtime import get_downloads_runtime
    root, folder = selected_customer(request, payload.client_id)
    result = get_downloads_runtime(root).get_matrix_payload(gstin_folder=folder)
    return project_matrix(result)


@router.post("/downloads/sync")
async def sync(payload: RescanRequest, request: Request) -> dict:
    from Application.sidecar.downloads_runtime import get_downloads_runtime
    root, folder = selected_customer(request, payload.client_id)
    status = get_downloads_runtime(root).request_sync(folder, rebuild_index=payload.rebuild_index)
    return {"gstin_folder": folder, "status": status}


# Admission and trusted identity are enforced once on this parent router.
from Application.sidecar.routes.remote_transfer import router as transfer_router
router.include_router(transfer_router)
from Application.sidecar.routes.remote_return_import import router as import_router
router.include_router(import_router)
from Application.sidecar.remote_return_coverage import router as coverage_router
router.include_router(coverage_router)
from Application.sidecar.remote_activity import router as activity_router
router.include_router(activity_router)
from Application.sidecar.remote_settings import router as settings_router
router.include_router(settings_router)
from Application.sidecar.routes.remote_processing import router as processing_router
router.include_router(processing_router)
from Application.sidecar.routes.remote_portal import router as portal_router
router.include_router(portal_router)
from Application.sidecar.routes.remote_utilities import router as utilities_router
router.include_router(utilities_router)
from Application.sidecar.routes.remote_reco import router as reco_router
router.include_router(reco_router)
from Application.sidecar.routes.remote_annual_8a import router as annual_8a_router
router.include_router(annual_8a_router)

from Application.sidecar.routes.remote_conso import router as conso_router
router.include_router(conso_router)
from Application.sidecar.routes.remote_outward import router as outward_router
router.include_router(outward_router)
