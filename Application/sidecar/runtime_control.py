"""Common construction/lifespan guard and private launcher control endpoints."""
from __future__ import annotations

import hmac
import os
from contextlib import asynccontextmanager
from functools import wraps
from pathlib import Path

from starlette.requests import Request
from starlette.responses import JSONResponse

from Application.sidecar.config import resolve_app_root, resolve_sidecar_address
from Application.sidecar.workspace_owner import WorkspaceOwner, retain_until_process_exit

CONTROL_PREFIX = "/internal/runtime/"


def workspace_owned(factory):
    @wraps(factory)
    def construct(*args, **kwargs):
        registry = kwargs.get("module_registry")
        root = Path(getattr(registry, "app_root", resolve_app_root())).resolve()
        owner = WorkspaceOwner(root, credential_guard=True)
        # Construction loads settings and may migrate aliases. Protect that too.
        with owner:
            app = factory(*args, **kwargs)
        original_lifespan = app.router.lifespan_context

        @asynccontextmanager
        async def lifespan(application):
            from Application.sidecar.workspace_owner import WorkspaceBusy
            from starlette.concurrency import run_in_threadpool
            while True:
                try:
                    owner.__enter__()
                    break
                except WorkspaceBusy:
                    callback = getattr(application.state, "startup_conflict_handler", None)
                    if callback is None:
                        raise
                    await run_in_threadpool(callback)
            try:
                owner.publish(resolve_sidecar_address().base_url)
                async with original_lifespan(application):
                    application.state.runtime_ready = True
                    try:
                        yield
                    finally:
                        application.state.runtime_ready = False
            finally:
                retain_until_process_exit(owner)
                # ASGI completion alone cannot prove that every thread-pool
                # filesystem writer has stopped. The OS releases these handles.

        app.state.runtime_owner = owner
        app.state.runtime_ready = False
        app.router.lifespan_context = lifespan
        app.add_middleware(RuntimeControl, application=app)
        return app
    return construct


class RuntimeControl:
    def __init__(self, app, *, application):
        self.app = app
        self.application = application

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http" or not scope["path"].startswith(CONTROL_PREFIX):
            if scope["type"] == "http" and self.application.state.runtime_owner.stream is None:
                return await JSONResponse({"detail": "Fulminate runtime has not started."}, status_code=503)(scope, receive, send)
            if scope["type"] == "http" and getattr(self.application.state, "runtime_stopping", False):
                return await JSONResponse({"detail": "Fulminate is stopping."}, status_code=503)(scope, receive, send)
            return await self.app(scope, receive, send)
        request = Request(scope)
        owner = self.application.state.runtime_owner
        expected_host = resolve_sidecar_address().base_url.split("//", 1)[1]
        hosts = request.headers.getlist("host")
        supplied = request.headers.getlist("authorization")
        secret = supplied[0].removeprefix("Bearer ") if len(supplied) == 1 else ""
        ready_probe = request.method == "GET" and scope["path"] == CONTROL_PREFIX + "ready"
        permitted = hmac.compare_digest(secret, owner.token)
        if ready_probe:
            native = os.environ.get("FULMINATE_SIDECAR_TOKEN", "")
            permitted = permitted or bool(native and hmac.compare_digest(secret, native))
        if (hosts != [expected_host] or not permitted
                or request.headers.get("origin") or request.headers.get("sec-fetch-site")
                or not scope.get("client") or scope["client"][0] not in {"127.0.0.1", "::1"}):
            response = JSONResponse({"detail": "Runtime control is not permitted."}, status_code=403)
        elif ready_probe:
            response = JSONResponse({"ready": self.application.state.runtime_ready,
                                     "pid": os.getpid(), "generation": owner.generation,
                                     "workspace": owner.workspace_key, "resource": owner.resource_key})
        elif request.method == "POST" and scope["path"] == CONTROL_PREFIX + "stop":
            generation = request.headers.get("x-fulminate-runtime-generation", "")
            callback = getattr(self.application.state, "request_runtime_stop", None)
            if not hmac.compare_digest(generation, owner.generation) or callback is None:
                response = JSONResponse({"detail": "Runtime owner changed or cannot stop."}, status_code=409)
            else:
                callback()
                response = JSONResponse({"stopping": True})
        else:
            response = JSONResponse({"detail": "Runtime operation not found."}, status_code=404)
        response.headers["cache-control"] = "no-store"
        await response(scope, receive, send)
