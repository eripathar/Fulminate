"""Production local browser edge. Existing account sessions remain authoritative."""
from __future__ import annotations

import ipaddress
import hmac
import json
from pathlib import Path

from starlette.concurrency import run_in_threadpool
from starlette.requests import Request, ClientDisconnect
from starlette.responses import FileResponse, JSONResponse

from Application.sidecar.remote_gateway import SECURITY_HEADERS
from Application.sidecar.gstr9_entry_contract import GSTR9_ENTRY_ROUTES

LOGIN = ("POST", "/api/app-auth/login")
PRE_SESSION_ROUTES = frozenset({
    ("POST", "/api/app-auth/setup/use-existing"),
    LOGIN,
    ("GET", "/api/app-auth/setup/status"),
    ("POST", "/api/app-auth/setup"),
}) | GSTR9_ENTRY_ROUTES
INTERNAL_HEADERS = {"authorization", "x-fulminate-remote-principal", "x-fulminate-vite-profile",
                    "forwarded", "tailscale-user-login"}


def verify_assets(root: Path) -> None:
    """Validate the production manifest, including dynamically imported chunks."""
    try:
        manifest = json.loads((root / ".vite" / "manifest.json").read_text(encoding="utf-8"))
        if not (root / "index.html").is_file() or "index.html" not in manifest:
            raise ValueError
        for entry in manifest.values():
            for name in [entry["file"], *entry.get("css", []), *entry.get("assets", [])]:
                asset = (root / name).resolve()
                if not asset.is_relative_to(root.resolve()) or not asset.is_file():
                    raise ValueError
    except (OSError, ValueError, TypeError, KeyError):
        raise RuntimeError("The local browser interface is missing or incomplete. Extract the complete ZIP again.") from None


class LocalWeb:
    def __init__(self, app, *, static_root: Path, origin: str, token: str, validate_session=None, caller_tokens=()):
        self.app = app
        self.root = static_root.resolve()
        self.origin = origin
        self.host = origin.split("//", 1)[1]
        self.token = token
        self.validate_session = validate_session or self._validate_session
        self.caller_tokens = tuple(caller_tokens)

    @staticmethod
    def _validate_session(token):
        from Application.security.authentication.routes import auth_service
        return auth_service().session(token) is not None

    async def __call__(self, scope, receive, send):
        if scope["type"] == "lifespan":
            return await self.app(scope, receive, send)
        if scope["type"] != "http":
            if scope["type"] == "websocket":
                await send({"type": "websocket.close", "code": 1008})
            return
        request = Request(scope)
        # Native control is independently authenticated; never inject a token here.
        if scope["path"].startswith("/internal/runtime/"):
            return await self.app(scope, receive, send)
        # Existing MCP/PowerToys callers retain their own authentication. This
        # branch never supplies a credential and cannot be used by browser JS.
        authorization = request.headers.getlist("authorization")
        if (len(authorization) == 1 and not request.headers.get("origin")
                and not request.headers.get("sec-fetch-site")
                and request.headers.getlist("host") == [self.host]
                and scope.get("client") and scope["client"][0] in {"127.0.0.1", "::1"}
                and any(hmac.compare_digest(authorization[0], "Bearer " + token) for token in self.caller_tokens)):
            return await self.app(scope, receive, send)
        response = await self.admit(request, scope, receive, send)
        if response is not None:
            response.headers.update(SECURITY_HEADERS)
            response.headers["cache-control"] = "no-store"
            await response(scope, receive, send)

    async def admit(self, request, scope, receive, send):
        try:
            local = ipaddress.ip_address(request.client.host).is_loopback
        except (ValueError, AttributeError):
            local = False
        headers = request.headers
        if (not local or headers.getlist("host") != [self.host]
                or any(name in headers for name in INTERNAL_HEADERS)
                or any(name.startswith("x-forwarded-") for name in headers)
                or headers.get("sec-fetch-site", "none") not in {"none", "same-origin"}
                or len(headers.getlist("origin")) > 1
                or len(headers.getlist("x-fulminate-user-session")) > 1
                or headers.get("origin", self.origin) != self.origin):
            return JSONResponse({"detail": "Local browser request is not permitted."}, status_code=403)
        if request.method not in {"GET", "HEAD"} and headers.getlist("origin") != [self.origin]:
            return JSONResponse({"detail": "Local browser origin is required."}, status_code=403)
        path = scope["path"]
        if request.method == "GET" and path == "/health":
            return await self.app(scope, receive, send)
        # Static files are a separate namespace. API misses never return React HTML.
        candidate = (self.root / path.lstrip("/")).resolve()
        frontend_route = (not Path(path).suffix and not path.startswith(("/api", "/settings", "/internal", "/health"))
                          and "text/html" in headers.get("accept", ""))
        public_asset = bool(Path(path).suffix) and not path.startswith(("/api", "/settings", "/internal"))
        if request.method in {"GET", "HEAD"} and (path == "/" or candidate.is_file() or frontend_route or public_asset):
            return self.static(path, frontend_route)
        if path.startswith(("/internal", "/__fulminate")):
            return JSONResponse({"detail": "Page not found."}, status_code=404)
        pre_session = (request.method, path) in PRE_SESSION_ROUTES
        tokens = headers.getlist("x-fulminate-user-session")
        if not pre_session:
            if len(tokens) != 1 or not tokens[0] or not await run_in_threadpool(self.validate_session, tokens[0]):
                return JSONResponse({"detail": {"code": "APP_SESSION_REQUIRED", "message": "Application login required."}}, status_code=401)
        safe_headers = [(name, value) for name, value in scope["headers"] if name.lower() != b"authorization"]
        safe_headers.append((b"authorization", f"Bearer {self.token}".encode("ascii")))
        # Same-origin browser GETs omit Origin. Preserve local-administration
        # checks after this edge has verified Host, session and fetch metadata.
        if "origin" not in headers:
            safe_headers.append((b"origin", self.origin.encode("ascii")))

        protected_stream = False
        async def secured_send(message):
            nonlocal protected_stream
            if message["type"] == "http.response.start":
                message = dict(message)
                response_headers = dict(message.get("headers", []))
                protected_stream = (not pre_session and (
                    b"text/event-stream" in response_headers.get(b"content-type", b"")
                    or b"content-disposition" in response_headers))
                message["headers"] = list(message.get("headers", [])) + [
                    (name.encode(), value.encode()) for name, value in SECURITY_HEADERS.items()
                ]
            elif protected_stream and message["type"] == "http.response.body" and message.get("body"):
                if not await run_in_threadpool(self.validate_session, tokens[0]):
                    raise ClientDisconnect()
            await send(message)
        await self.app({**scope, "headers": safe_headers}, receive, secured_send)
        return None

    def static(self, path: str, frontend_route: bool):
        unresolved = self.root / path.lstrip("/")
        candidate = unresolved.resolve()
        links = (unresolved, *unresolved.parents)
        if ("\\" in path or "/." in path or not candidate.is_relative_to(self.root)
                or any(part.is_symlink() or (hasattr(part, "is_junction") and part.is_junction())
                       for part in links if part.is_relative_to(self.root))):
            return JSONResponse({"detail": "Page not found."}, status_code=404)
        if path == "/" or frontend_route and not candidate.is_file():
            candidate = self.root / "index.html"
        if not candidate.is_file():
            return JSONResponse({"detail": "Page not found."}, status_code=404)
        return FileResponse(candidate)
