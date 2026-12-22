"""Host-only, application-admin storage setup; never available remotely."""
import asyncio
from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, ConfigDict, Field

from Application.security.authentication.routes import admin_user, current_user
from Application.sidecar.folder_open import open_path_in_front
from Application.sidecar.security import is_full_development_request, is_host_desktop_request, require_scope
from Application.storage_setup import StorageSetupError, onedrive_path
from Application.sidecar.workspace_owner import WorkspaceBusy

router = APIRouter(prefix="/api/storage", tags=["storage"])


def host_caller(request: Request) -> None:
    caller = getattr(request.state, "caller_identity", None)
    if getattr(caller, "caller_type", "") not in {"tauri", "browser_dev"} or is_full_development_request(request):
        raise HTTPException(403, "Storage setup is available only on the host PC.")


router.dependencies.append(Depends(require_scope("ui:ordinary")))
remote_router = APIRouter(prefix="/api/remote/storage", dependencies=[Depends(require_scope("remote:business"))])


class StorageSelection(BaseModel):
    model_config = ConfigDict(extra="forbid")
    path: str = Field(min_length=1, max_length=4096)
    acknowledge_onedrive: bool = False


@router.get("/status")
def status(request: Request, user=Depends(current_user)):
    caller = getattr(request.state, "caller_identity", None)
    local = getattr(caller, "caller_type", "") in {"tauri", "browser_dev"} and not is_full_development_request(request)
    if not local:
        return {"state": request.app.state.storage.phase, "suggested_path": "", "path": "",
                "message": "Host storage is unavailable. Contact the host administrator.", "can_configure": False}
    return {**request.app.state.storage.status(), "can_configure": user.role == "admin"}


@router.post("/open-folder")
def open_storage_folder(request: Request, _user=Depends(current_user)):
    if not is_host_desktop_request(request):
        raise HTTPException(403, "Open folder is available only on the host PC.")
    storage = request.app.state.storage
    if storage.phase != "ready" or storage.root is None:
        raise HTTPException(503, "Storage location unavailable.")
    try:
        if not storage.root.is_dir():
            raise FileNotFoundError
        open_path_in_front(storage.root)
    except OSError:
        raise HTTPException(503, "Could not open the storage folder.") from None
    return {"opened": True}


@router.post("/validate", dependencies=[Depends(host_caller)])
def validate(payload: StorageSelection, request: Request, _user=Depends(admin_user)):
    try:
        path = request.app.state.storage.validate(payload.path)
        return {"onedrive_warning": onedrive_path(path)}
    except StorageSetupError as exc:
        raise HTTPException(422, {"code": exc.code, "message": str(exc)}) from None
    except (OSError, ValueError, RuntimeError):
        raise HTTPException(422, "Choose an empty, accessible folder separate from the app and account storage.") from None


@router.post("/select", dependencies=[Depends(host_caller)])
async def select(payload: StorageSelection, request: Request, _user=Depends(admin_user)):
    storage = request.app.state.storage
    loop = asyncio.get_running_loop()
    def choose():
        result = storage.select(payload.path, payload.acknowledge_onedrive)
        if not result["onedrive_warning"]:
            loop.call_soon_threadsafe(storage.selected.set)
        return result
    try:
        result = await asyncio.to_thread(choose)
        return {**result, **storage.status(), "can_configure": True}
    except StorageSetupError as exc:
        raise HTTPException(409, {"code": exc.code, "message": str(exc)}) from None
    except WorkspaceBusy:
        raise HTTPException(409, {"code": "STORAGE_IN_USE", "message": "The folder is in use by another Fulminate process. Close that copy or choose another empty folder."}) from None
    except PermissionError:
        raise HTTPException(409, {"code": "STORAGE_ACCESS_DENIED", "message": "The folder cannot be accessed. Check its permissions or choose another empty folder."}) from None
    except (OSError, ValueError, RuntimeError):
        raise HTTPException(409, {"code": "STORAGE_SELECTION_FAILED", "message": "Storage could not be selected. Choose an empty, accessible folder separate from the app and account storage."}) from None


@remote_router.get("/status")
def remote_status(request: Request, user=Depends(current_user)):
    return {"state": request.app.state.storage.phase, "suggested_path": "", "path": "",
            "message": "Host storage is unavailable. Contact the host administrator.", "can_configure": False}
