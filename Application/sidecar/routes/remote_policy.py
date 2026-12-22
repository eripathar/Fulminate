"""Authenticated loopback authorization adapter for a remote development proxy."""
from __future__ import annotations

import ipaddress
import secrets

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, ConfigDict, Field

from Application.sidecar.access_providers.types import VerifiedRequester
from Application.sidecar.remote_access_policy import FULL_DEVELOPMENT
from Application.sidecar.security import CallerIdentity, require_scope
from Application.sidecar.tailscale_peer import is_tailscale_peer
from Application.sidecar.tailscale_verification import DEVELOPMENT_PORT

router = APIRouter(prefix="/internal/remote-access", tags=["internal-remote-access"])


class AuthorizationRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    provider: str
    identity: str = Field(max_length=320)
    mode: str
    peer_port: int = Field(ge=1, le=65535, strict=True)
    probe: bool = False
    proof: str = Field(default="", max_length=64)


def require_vite_proxy(request: Request, caller: CallerIdentity = Depends(require_scope("remote:policy:authorize"))) -> None:
    try:
        peer_is_local = ipaddress.ip_address(request.client.host).is_loopback if request.client else False
    except ValueError:
        peer_is_local = False
    if (caller.caller_type != "vite_proxy" or not peer_is_local
            or any(name in request.headers for name in ("forwarded", "x-forwarded-for", "x-forwarded-host"))):
        raise HTTPException(status_code=403, detail="Remote authorization adapter is unavailable.")


@router.post("/authorize", dependencies=[Depends(require_vite_proxy)])
def authorize(payload: AuthorizationRequest, request: Request) -> dict[str, bool]:
    provider = payload.provider.strip().casefold()
    if provider != "tailscale" or payload.mode != FULL_DEVELOPMENT:
        raise HTTPException(status_code=403, detail="Remote authorization denied.")
    runtime = request.app.state.remote_gateway_runtime
    config = runtime.development_config
    if not config or not is_tailscale_peer(("127.0.0.1", payload.peer_port), ("127.0.0.1", DEVELOPMENT_PORT)):
        return {"allowed": False}
    if payload.probe:
        proof = runtime.development_challenge
        return {"allowed": bool(proof and payload.proof.isascii() and secrets.compare_digest(payload.proof, proof))}
    if not runtime.development_ready() or payload.identity.strip().casefold() != config.allowed_identity:
        return {"allowed": False}
    requester = VerifiedRequester(provider, payload.identity.strip().casefold())
    decision = request.app.state.remote_access_policy.authorize(requester, payload.mode)
    return {"allowed": decision.allowed}
