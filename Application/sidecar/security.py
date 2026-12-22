from __future__ import annotations

import hmac
import hashlib
import json
import os
import re
from dataclasses import dataclass

from fastapi import HTTPException, Request
from starlette.middleware.base import BaseHTTPMiddleware
from starlette.responses import JSONResponse

SIDECAR_TOKEN_ENV = "FULMINATE_SIDECAR_TOKEN"
CALLER_TOKENS_ENV = "FULMINATE_CALLER_TOKENS"
FULL_DEVELOPMENT_PROFILE_HEADER = "x-fulminate-vite-profile"
FULL_DEVELOPMENT_LOCAL_ONLY_PREFIXES = (
    "/client-workbooks/", "/client-backups/", "/client-imports/", "/api/remote-access",
    "/api/mcp", "/settings/mcp-tools", "/settings/browser-runtime/install-chromium",
)

CALLER_SCOPES = {
    "tauri": frozenset({"clients:read", "clients:manage", "credentials:reveal", "login-jobs:start", "login-jobs:read", "login-jobs:manage", "ui:ordinary"}),
    "browser_dev": frozenset({"clients:read", "clients:manage", "credentials:reveal", "login-jobs:start", "login-jobs:read", "login-jobs:manage", "ui:ordinary", "remote:business"}),
    "powertoys": frozenset({"clients:read", "login-jobs:start", "login-jobs:read"}),
    "mcp": frozenset({"clients:read", "login-jobs:start", "login-jobs:read", "downloads:trigger", "tools:safe"}),
    "remote_browser": frozenset({"clients:read", "ui:ordinary", "remote:business"}),
    "vite_proxy": frozenset({"remote:policy:authorize"}),
}
CALLER_SCOPES["full_development"] = CALLER_SCOPES["browser_dev"]


@dataclass(frozen=True)
class CallerIdentity:
    caller_type: str
    scopes: frozenset[str]
    principal_id: str = ""


def trusted_principal_id(caller_type: str, trusted_token: str) -> str:
    digest = hashlib.sha256(f"{caller_type}\0{trusted_token}".encode("utf-8")).hexdigest()
    return f"{caller_type}:{digest}"


def configured_sidecar_token(explicit_token: str | None = None) -> str:
    if explicit_token is not None:
        return str(explicit_token).strip()
    return str(os.environ.get(SIDECAR_TOKEN_ENV, "") or "").strip()


def configured_caller_tokens(
    explicit_tokens: dict[str, str] | None = None,
    *,
    legacy_token: str | None = None,
) -> dict[str, str]:
    if explicit_tokens is not None:
        tokens = explicit_tokens
    else:
        raw = str(os.environ.get(CALLER_TOKENS_ENV, "") or "").strip()
        try:
            parsed = json.loads(raw) if raw else {}
        except json.JSONDecodeError:
            parsed = {}
        tokens = parsed if isinstance(parsed, dict) else {}
    normalized = {
        caller: str(tokens.get(caller, "") or "").strip()
        for caller in CALLER_SCOPES
        if str(tokens.get(caller, "") or "").strip()
    }
    vite_proxy_token = str(os.environ.get("FULMINATE_VITE_PROXY_TOKEN", "") or "").strip()
    if vite_proxy_token and "vite_proxy" not in normalized:
        normalized["vite_proxy"] = vite_proxy_token
    fallback = configured_sidecar_token(legacy_token)
    from Application.sidecar.config import local_caller_type
    fallback_caller = local_caller_type()
    if fallback and fallback_caller not in normalized:
        normalized[fallback_caller] = fallback
    return normalized


class SidecarCallerAuthMiddleware(BaseHTTPMiddleware):
    def __init__(self, app, *, tokens: dict[str, str]) -> None:
        super().__init__(app)
        self._tokens = dict(tokens)

    async def dispatch(self, request: Request, call_next):
        if request.url.path == "/health" or request.method == "OPTIONS":
            return await call_next(request)
        raw_host = str(request.headers.get("host", "") or "").lower()
        host = raw_host[1:].partition("]")[0] if raw_host.startswith("[") else raw_host.partition(":")[0]
        if host not in {"127.0.0.1", "localhost", "::1", "testserver"}:
            return JSONResponse(status_code=400, content={"detail": "Invalid sidecar host."})
        if not self._tokens:
            return JSONResponse(status_code=503, content={"detail": "Sidecar caller authentication is not configured."})
        authorization = str(request.headers.get("authorization", "") or "")
        scheme, _, supplied = authorization.partition(" ")
        identity = None
        if scheme.lower() == "bearer" and supplied.strip():
            for caller_type, expected in self._tokens.items():
                if hmac.compare_digest(supplied.strip(), expected):
                    identity = CallerIdentity(
                        caller_type, CALLER_SCOPES[caller_type],
                        trusted_principal_id(caller_type, expected),
                    )
                    break
        if identity is None:
            return JSONResponse(status_code=401, content={"detail": "Sidecar authentication required."})
        request.state.caller_identity = identity
        from Application.sidecar.gstr9_entry_contract import GSTR9_ENTRY_ROUTES
        if (request.method, request.url.path) in GSTR9_ENTRY_ROUTES:
            from Application.sidecar.routes.gstr9_workbook_entry import host_only
            try:
                host_only(request)
            except HTTPException as exc:
                return JSONResponse(status_code=exc.status_code, content={"detail": exc.detail})
            return await call_next(request)
        setup = getattr(request.app.state, "account_setup", None)
        setup_route = (request.method, request.url.path) in {
            ("POST", "/api/app-auth/setup/use-existing"),
            ("GET", "/api/app-auth/setup/status"), ("POST", "/api/app-auth/setup"),
        }
        if setup_route:
            if identity.caller_type not in {"tauri", "browser_dev"}:
                return JSONResponse(status_code=403, content={"detail": "Account setup is available only on the host PC."})
            return await call_next(request)
        if setup is not None and setup.state not in {"existing", "ready"}:
            return JSONResponse(status_code=503, content={"detail": "Account setup or recovery is required."})
        # Retain the existing forced-password-change restrictions for legacy accounts.
        from starlette.concurrency import run_in_threadpool
        from Application.security.authentication.routes import auth_service
        try:
            pending = await run_in_threadpool(auth_service().setup_pending)
        except Exception:
            return JSONResponse(status_code=503, content={"detail": "Account setup state is unavailable."})
        allowed = {
            ("POST", "/api/app-auth/login"), ("GET", "/api/app-auth/me"),
            ("POST", "/api/app-auth/logout"), ("POST", "/api/app-auth/change-initial-password"),
        }
        if pending and ((request.method, request.url.path) not in allowed or identity.caller_type in {"mcp", "powertoys", "vite_proxy"}):
            return JSONResponse(status_code=403, content={"detail": "Administrator password setup is required."})
        if (identity.caller_type == "vite_proxy"
                and (request.method, request.url.path) != ("POST", "/internal/remote-access/authorize")):
            return JSONResponse(status_code=403, content={"detail": "Remote authorization token cannot use this operation."})
        if ((identity.caller_type == "full_development" or (identity.caller_type == "browser_dev"
                and request.headers.get(FULL_DEVELOPMENT_PROFILE_HEADER) == "full-development"))
                and request.url.path.startswith(FULL_DEVELOPMENT_LOCAL_ONLY_PREFIXES)):
            return JSONResponse(status_code=403, content={"detail": "This operation is available only on the host PC."})
        if identity.caller_type == "remote_browser":
            from Application.sidecar.remote_manifest import REMOTE_PRINCIPAL_HEADER, admitted_remote_route

            principal_values = request.headers.getlist(REMOTE_PRINCIPAL_HEADER)
            expected = str(getattr(request.app.state, "remote_principal_id", ""))
            if (admitted_remote_route(request.method, request.url.path) is None
                    or len(principal_values) != 1 or not expected
                    or re.fullmatch(r"remote_browser:[0-9a-f]{64}", principal_values[0]) is None
                    or not hmac.compare_digest(principal_values[0], expected)):
                return JSONResponse(status_code=403, content={"detail": "Remote operation is not permitted."})
            request.state.caller_identity = CallerIdentity(identity.caller_type, identity.scopes, expected)
        if identity.caller_type != "remote_browser":
            return await call_next(request)
        try:
            response = await call_next(request)
        except Exception:
            return JSONResponse(status_code=500, content={"detail": "The business operation could not complete."})
        if response.status_code >= 400:
            if response.status_code == 401 and getattr(request.state, "app_session_required", False):
                return JSONResponse(status_code=401, content={"detail": {
                    "code": "APP_SESSION_REQUIRED", "message": "Application login required.",
                }})
            messages = {
                400: "Check the supplied business inputs.", 401: "Remote authentication required.",
                403: "Remote operation is not permitted.", 404: "The requested item is unavailable.",
                409: "The operation state changed. Refresh and review it again.",
                413: "Input exceeds the workflow limit.", 422: "Check the supplied business inputs.",
            }
            return JSONResponse(status_code=response.status_code, content={"detail": messages.get(response.status_code, "The business operation could not complete.")})
        return response


def is_full_development_request(request: Request) -> bool:
    identity = getattr(request.state, "caller_identity", None)
    return isinstance(identity, CallerIdentity) and (
        identity.caller_type == "full_development" or (identity.caller_type == "browser_dev"
        and request.headers.get(FULL_DEVELOPMENT_PROFILE_HEADER) == "full-development")
    )


def is_host_desktop_request(request: Request, *, allow_originless_get: bool = False) -> bool:
    """True only for the Tauri app or a loopback, unforwarded local browser on the host PC."""
    identity = getattr(request.state, "caller_identity", None)
    if not isinstance(identity, CallerIdentity) or "ui:ordinary" not in identity.scopes:
        return False
    if identity.caller_type == "tauri":
        return True
    if identity.caller_type != "browser_dev" or is_full_development_request(request):
        return False
    import ipaddress
    from urllib.parse import urlsplit
    try:
        peer_is_local = ipaddress.ip_address(request.client.host).is_loopback if request.client else False
    except ValueError:
        return False
    origins = request.headers.getlist("origin")
    origin = urlsplit(origins[0]) if len(origins) == 1 else None
    local_origin = bool(origin and origin.scheme == "http" and origin.hostname in {"127.0.0.1", "localhost", "::1"}
                        and not origin.username and not origin.password and origin.path in {"", "/"}
                        and not origin.query and not origin.fragment)
    fetch_site = request.headers.getlist("sec-fetch-site")
    originless_get = (allow_originless_get and request.method == "GET" and not origins
                      and fetch_site in ([], ["same-origin"]))
    forwarded = any(name in request.headers for name in ("forwarded", "x-forwarded-for", "x-forwarded-host", "tailscale-user-login"))
    return peer_is_local and not forwarded and (local_origin or originless_get)


async def require_task_approval_access(request: Request, task_id: str) -> None:
    """Keep MCP approval decisions on the host without blocking business approvals."""
    from Application.sidecar.task_access import require_task_access

    runtime = getattr(request.app.state, "tool_runtime", None)
    if runtime is None:
        raise HTTPException(status_code=503, detail="Task approval is unavailable.")
    record = await runtime.store.get_task(task_id)
    if record is None:
        raise HTTPException(status_code=404, detail="Task was not found.")
    if record.source == "mcp" and is_full_development_request(request):
        raise HTTPException(status_code=403, detail="MCP approvals are available only on the host PC.")
    await require_task_access(request, task_id)


def require_scope(scope: str):
    def dependency(request: Request) -> CallerIdentity:
        identity = getattr(request.state, "caller_identity", None)
        if not isinstance(identity, CallerIdentity) or scope not in identity.scopes:
            raise HTTPException(status_code=403, detail="Caller is not permitted to use this operation.")
        return identity

    dependency.required_scopes = frozenset({scope})
    return dependency


def require_any_scope(*scopes: str):
    """Allow a route to be used by one of its explicitly approved callers."""
    allowed = frozenset(str(scope).strip() for scope in scopes if str(scope).strip())

    def dependency(request: Request) -> CallerIdentity:
        identity = getattr(request.state, "caller_identity", None)
        if not isinstance(identity, CallerIdentity) or not identity.scopes.intersection(allowed):
            raise HTTPException(status_code=403, detail="Caller is not permitted to use this operation.")
        return identity

    dependency.required_scopes = allowed
    return dependency


class SidecarBearerAuthMiddleware(SidecarCallerAuthMiddleware):
    """Temporary development adapter for callers still constructing the old middleware."""

    def __init__(self, app, *, token: str) -> None:
        super().__init__(app, tokens={"browser_dev": str(token or "").strip()} if token else {})
