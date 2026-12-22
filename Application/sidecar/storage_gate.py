"""Deny by default until storage services have initialized."""
import asyncio
from pathlib import Path

from starlette.responses import JSONResponse
from Application.sidecar.gstr9_entry_contract import GSTR9_ENTRY_ROUTES

BOOTSTRAP_ROUTES = frozenset({
    ("POST", "/api/app-auth/setup/use-existing"),
    ("GET", "/api/app-auth/setup/status"), ("POST", "/api/app-auth/setup"),
    ("GET", "/health"), ("GET", "/api/modules"), ("GET", "/openapi.json"),
    ("POST", "/api/app-auth/login"), ("GET", "/api/app-auth/me"),
    ("POST", "/api/app-auth/logout"), ("POST", "/api/app-auth/change-initial-password"),
    ("GET", "/api/storage/status"), ("GET", "/api/remote/storage/status"), ("POST", "/api/storage/validate"), ("POST", "/api/storage/select"),
}) | GSTR9_ENTRY_ROUTES


def _check_ready_storage(root: Path, workspace: str) -> None:
    from Application.storage_setup import identity
    from Application.storage_paths import checked_path

    identity(root, workspace)
    for name in ("Downloads", "app_data", "Logs"):
        if not checked_path(root, name).is_dir():
            raise ValueError("Storage is missing.")


class StorageGate:
    def __init__(self, app, *, application):
        self.app = app
        self.application = application

    async def __call__(self, scope, receive, send):
        storage = self.application.state.storage
        if scope["type"] == "http" and storage.phase == "ready":
            try:
                await asyncio.to_thread(_check_ready_storage, storage.root, storage.workspace)
            except (OSError, ValueError):
                storage.phase = "unavailable"
                storage.message = "Storage is unavailable. Reconnect it and restart Fulminate."
        if (scope["type"] == "http" and storage.phase != "ready"
                and (scope["method"], scope["path"]) not in BOOTSTRAP_ROUTES
                and not scope["path"].startswith("/internal/runtime/")):
            response = JSONResponse({"detail": {"code": "STORAGE_NOT_READY", "message":
                "Choose storage after sign-in, or restore the configured storage and restart."}}, status_code=503)
            await response(scope, receive, send)
            return
        await self.app(scope, receive, send)
