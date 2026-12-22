"""Private HTTP edge. It never imports business workflows or handles host paths."""
from __future__ import annotations

import hashlib
import ipaddress
import re
import secrets
import time
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import urlsplit

import httpx
from starlette.applications import Starlette
from starlette.requests import Request
from starlette.responses import FileResponse, JSONResponse, StreamingResponse
from starlette.concurrency import run_in_threadpool

from Application.sidecar.access_providers.tailscale import TailscaleProvider
from Application.sidecar.tailscale_peer import is_tailscale_peer
from Application.sidecar.remote_manifest import (
    REMOTE_PRINCIPAL_HEADER, TRANSFER_PERMISSION_HEADER, admitted_remote_route,
)
from Application.sidecar.remote_access_policy import RemoteAccessPolicy, SCOPED_REMOTE

SECURITY_HEADERS = {
    "content-security-policy": "default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' data: blob:; connect-src 'self'; font-src 'self' data:; object-src 'none'; base-uri 'none'; frame-ancestors 'none'; form-action 'self'",
    "x-frame-options": "DENY",
    "x-content-type-options": "nosniff",
    "referrer-policy": "no-referrer",
    "permissions-policy": "camera=(), microphone=(), geolocation=(), payment=(), usb=()",
}
SAFE_RESPONSE_HEADERS = {"content-type", "content-disposition", "content-length", "content-encoding"}
CONNECTION_CHECK_PATH = "/_fulminate/connection-check"
PROBE_HEADER = "X-Fulminate-Connection-Check"


@dataclass(frozen=True)
class GatewayConfig:
    origin: str
    host: str
    allowed_identity: str
    principal_id: str

    @classmethod
    def create(cls, external_origin: str, allowed_identity: str) -> "GatewayConfig":
        raw = external_origin.strip()
        if any(char.isspace() for char in raw) or "\\" in raw:
            raise ValueError("Use an HTTPS origin without a path or credentials.")
        try:
            parsed = urlsplit(raw)
            port = parsed.port
        except ValueError as exc:
            raise ValueError("Use a valid HTTPS origin.") from exc
        if (parsed.scheme != "https" or not parsed.hostname or parsed.username is not None
                or parsed.password is not None or parsed.path not in {"", "/"}
                or parsed.query or parsed.fragment):
            raise ValueError("Use an HTTPS origin without a path or credentials.")
        hostname = parsed.hostname.lower()
        if any(ord(char) < 33 for char in hostname) or not hostname.isascii():
            raise ValueError("Use a valid HTTPS hostname.")
        host = f"[{hostname}]" if ":" in hostname else hostname
        if port is not None and port != 443:
            host += f":{port}"
        login = allowed_identity.strip().casefold()
        if not login or any(char.isspace() or ord(char) < 32 for char in login):
            raise ValueError("Configure the allowed owner identity.")
        digest = hashlib.sha256(f"tailscale\0{login}".encode()).hexdigest()
        return cls(f"https://{host}", host, login, f"remote_browser:{digest}")


class RemoteGateway(Starlette):
    def __init__(self, *, config: GatewayConfig, upstream_url: str, token: str,
                 static_root: Path, access_policy: RemoteAccessPolicy | None = None,
                 client: httpx.AsyncClient | None = None) -> None:
        super().__init__()
        upstream = urlsplit(upstream_url)
        if upstream.scheme != "http" or upstream.hostname not in {"127.0.0.1", "::1", "localhost"}:
            raise ValueError("Gateway upstream must be loopback HTTP.")
        if not token:
            raise ValueError("Gateway authentication is not configured.")
        self.config = config
        fallback_root = static_root.resolve().parent
        if fallback_root.name.casefold() == "ui":
            fallback_root = fallback_root.parent
        self.access_policy = access_policy or RemoteAccessPolicy(
            fallback_root, legacy_scoped_identity=config.allowed_identity,
        )
        self.upstream_url = upstream_url.rstrip("/")
        self.token = token
        self.static_root = static_root.resolve()
        self.client = client or httpx.AsyncClient(
            timeout=httpx.Timeout(connect=10, read=None, write=30, pool=10), trust_env=False,
            follow_redirects=False,
        )
        self.enabled = True
        self.connection_check = ""
        self.verified_until = float("inf")
        self.active_responses: set[httpx.Response] = set()

    async def close(self) -> None:
        self.enabled = False
        for response in tuple(self.active_responses):
            await response.aclose()
        await self.client.aclose()

    async def __call__(self, scope, receive, send):
        if scope["type"] == "lifespan":
            return await super().__call__(scope, receive, send)
        if scope["type"] != "http":
            if scope["type"] == "websocket":
                await send({"type": "websocket.close", "code": 1008})
            return
        request = Request(scope, receive)
        response = await self.handle(request)
        response.headers.update(SECURITY_HEADERS)
        response.headers.setdefault("cache-control", "no-store")
        await response(scope, receive, send)

    def failure(self, status: int, detail: str) -> JSONResponse:
        return JSONResponse({"detail": detail}, status_code=status)

    async def handle(self, request: Request):
        peer = request.client.host if request.client else ""
        try:
            loopback = ipaddress.ip_address(peer).is_loopback
        except ValueError:
            loopback = False
        if not loopback:
            return self.failure(403, "Remote access is unavailable.")
        if request.url.path == "/health" and request.method == "GET":
            return JSONResponse({"status": "ok"})
        if not await run_in_threadpool(is_tailscale_peer, request.scope.get("client"), request.scope.get("server")):
            return self.failure(403, "Remote authentication required.")
        if request.headers.getlist("host") != [self.config.host]:
            return self.failure(403, "Remote request is not permitted.")
        if request.url.path == CONNECTION_CHECK_PATH and request.method == "GET":
            proof = request.headers.getlist(PROBE_HEADER)
            if self.connection_check and len(proof) == 1 and proof[0].isascii() and secrets.compare_digest(proof[0], self.connection_check):
                return JSONResponse({"connection_check": self.connection_check})
            return self.failure(403, "Remote access is unavailable.")
        requester = TailscaleProvider.from_headers(request.headers)
        decision = self.access_policy.authorize(requester, SCOPED_REMOTE)
        if not decision.allowed or not requester or requester.identity != self.config.allowed_identity:
            return self.failure(403, "Remote authentication required.")
        if not self.enabled or time.monotonic() >= self.verified_until:
            return self.failure(403, "Remote access is unavailable.")
        if request.method in {"POST", "PUT", "PATCH", "DELETE"}:
            if request.headers.getlist("origin") != [self.config.origin]:
                return self.failure(403, "Remote request origin is not permitted.")
        path = request.url.path
        raw_path = request.scope.get("raw_path", path.encode())
        if b"%" in raw_path or "\\" in path or any(part in {".", ".."} for part in path.split("/")):
            return self.failure(403, "Remote request path is not permitted.")
        if path.startswith("/api/"):
            route = admitted_remote_route(request.method, path)
            if route is None:
                return self.failure(403, "Remote operation is not permitted.")
            return await self.proxy(request, route)
        return self.static(request)

    def static(self, request: Request):
        path = request.url.path
        if request.method not in {"GET", "HEAD"} or "\\" in path or "%" in path:
            return self.failure(404, "Page not found.")
        unresolved = self.static_root / path.lstrip("/")
        if any(part.is_symlink() or (hasattr(part, "is_junction") and part.is_junction()) for part in (unresolved, *unresolved.parents) if part.is_relative_to(self.static_root)):
            return self.failure(404, "Page not found.")
        candidate = unresolved.resolve()
        if not candidate.is_relative_to(self.static_root):
            return self.failure(404, "Page not found.")
        if path == "/" or not candidate.is_file():
            # React owns navigation; only extensionless routes receive the entry.
            if path != "/" and Path(path).suffix:
                return self.failure(404, "Page not found.")
            candidate = self.static_root / "index.html"
        if not candidate.is_file():
            return self.failure(503, "Remote interface is not installed.")
        if candidate.is_symlink() or (hasattr(candidate, "is_junction") and candidate.is_junction()):
            return self.failure(404, "Page not found.")
        hashed_asset = candidate.parent.name == "assets" and re.search(r"-[A-Za-z0-9_-]{8,}\.", candidate.name)
        cache = "public, max-age=31536000, immutable" if hashed_asset else "no-store"
        return FileResponse(candidate, headers={"cache-control": cache})

    async def proxy(self, request: Request, route):
        headers = {
            "authorization": f"Bearer {self.token}",
            REMOTE_PRINCIPAL_HEADER: self.config.principal_id,
            "accept-encoding": "identity",
        }
        for name in ("content-type", "accept", "last-event-id", "x-fulminate-invocation", "x-fulminate-user-session"):
            values = request.headers.getlist(name)
            if len(values) > 1:
                return self.failure(400, "Duplicate request header.")
            if len(values) == 1:
                headers[name] = values[0]
        if route.transfer_permission:
            values = request.headers.getlist(TRANSFER_PERMISSION_HEADER)
            if len(values) != 1:
                return self.failure(403, "Transfer permission required.")
            headers[TRANSFER_PERMISSION_HEADER] = values[0]
        content_lengths = request.headers.getlist("content-length")
        if len(content_lengths) > 1:
            return self.failure(400, "Invalid request length.")
        if content_lengths:
            try:
                length = int(content_lengths[0])
                if length < 0:
                    raise ValueError
            except ValueError:
                return self.failure(400, "Invalid request length.")
            if length > route.body_limit:
                return self.failure(413, "Request exceeds the workflow limit.")
            if route.route_id == "upload-bytes":
                headers["content-length"] = str(length)

        async def content():
            received = 0
            async for chunk in request.stream():
                received += len(chunk)
                if received > route.body_limit:
                    raise ValueError("workflow_body_limit")
                yield chunk

        url = httpx.URL(self.upstream_url).copy_with(
            path=request.url.path, query=request.scope.get("query_string", b""),
        )
        try:
            upstream = await self.client.send(
                self.client.build_request(request.method, url, headers=headers, content=content(),
                                          timeout=httpx.Timeout(connect=10, read=None if route.response_mode in {"file", "sse", "stream"} else 30, write=30, pool=10)), stream=True,
            )
        except ValueError:
            return self.failure(413, "Request exceeds the workflow limit.")
        except httpx.HTTPError:
            return self.failure(502, "Application connection is unavailable.")
        self.active_responses.add(upstream)

        async def response_bytes():
            try:
                async for chunk in upstream.aiter_raw():
                    if not self.enabled or time.monotonic() >= self.verified_until:
                        break
                    yield chunk
            finally:
                self.active_responses.discard(upstream)
                await upstream.aclose()

        response_headers = {name: value for name, value in upstream.headers.items() if name in SAFE_RESPONSE_HEADERS}
        return StreamingResponse(response_bytes(), status_code=upstream.status_code, headers=response_headers)
