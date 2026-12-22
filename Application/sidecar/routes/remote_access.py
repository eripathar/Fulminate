"""Local administration; deliberately absent from the remote manifest."""
from typing import Literal
from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, ConfigDict

from Application.security.authentication.routes import admin_user
from Application.sidecar.security import CallerIdentity, is_host_desktop_request, require_scope


def local_desktop(request: Request, caller: CallerIdentity = Depends(require_scope("ui:ordinary"))) -> None:
    if not is_host_desktop_request(request, allow_originless_get=True):
        raise HTTPException(status_code=403, detail="Manage Remote Access from Fulminate on this PC.")


router = APIRouter(prefix="/api/remote-access", tags=["remote-access"], dependencies=[Depends(local_desktop)])


class RemoteAccessConfig(BaseModel):
    model_config = ConfigDict(extra="forbid")
    external_origin: str = ""
    allowed_identity: str


Mode = Literal["scoped-remote", "full-development"]


class EnableRemoteAccess(BaseModel):
    model_config = ConfigDict(extra="forbid")
    mode: Mode = "scoped-remote"


@router.get("")
def status(request: Request) -> dict:
    return request.app.state.remote_gateway_runtime.status()


@router.get("/diagnose")
async def diagnose(request: Request, mode: Mode = "scoped-remote") -> dict:
    return await request.app.state.remote_gateway_runtime.diagnose(mode)


@router.put("/config", dependencies=[Depends(admin_user)])
async def configure(payload: RemoteAccessConfig, request: Request) -> dict:
    try:
        return await request.app.state.remote_gateway_runtime.configure(payload.external_origin, payload.allowed_identity)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.post("/enable", dependencies=[Depends(admin_user)])
async def enable(request: Request, payload: EnableRemoteAccess | None = None) -> dict:
    try:
        options = payload or EnableRemoteAccess()
        return await request.app.state.remote_gateway_runtime.enable(options.mode)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.post("/disable", dependencies=[Depends(admin_user)])
async def disable(request: Request) -> dict:
    return await request.app.state.remote_gateway_runtime.disable()
