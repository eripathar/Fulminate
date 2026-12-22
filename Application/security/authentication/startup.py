"""Account bootstrap state and the delayed operational lifespan."""
from __future__ import annotations

import asyncio
import os
from contextlib import asynccontextmanager
from pathlib import Path

from Application.sidecar.config import resolve_app_root

RECOVERY_STEPS = (r"Close Fulminate and run Application\security\RecoverAdministrator.bat, "
                  r"or restore your original account database and credential key.")
RECOVERY = ("Account recovery required. Fulminate could not verify your existing account data. "
            "Your account may need to be restored before you can continue. " + RECOVERY_STEPS)


def prior_use(root: Path, path: Path) -> bool:
    candidates = [root / name for name in ("app_settings.txt", "app_settings.json")]
    candidates += [path.with_name(path.name + suffix) for suffix in ("-wal", "-shm", "-journal")]
    return any(os.path.lexists(candidate) for candidate in candidates)


class SetupState:
    def __init__(self):
        self.state = "starting"
        self.message = "Starting Fulminate."
        self.has_accounts = False
        self.start_runtime = asyncio.Event()
        self.lock = asyncio.Lock()
        self.creation_task = None
        self.acceptance_task = None

    def status(self):
        return {"state": self.state, "message": self.message,
                "can_setup": self.state == "fresh", "has_accounts": self.has_accounts}


def inspect_accounts(root: Path):
    from Application.credentials.crypto import ACTIVE_KEY_VERSION, SystemKeyStore
    from Application.credentials.database import resolve_client_database_path
    from Application.security.authentication.account_inspection import inspect_existing
    from Application.storage_paths import check_no_links

    path = resolve_client_database_path()
    check_no_links(path)
    if not path.exists():
        if prior_use(root, path) or SystemKeyStore().get(ACTIVE_KEY_VERSION):
            return "recovery_required", RECOVERY, False
        return "fresh", "Choose an administrator password to get started.", False
    has_accounts, unsupported, interrupted = inspect_existing(path, SystemKeyStore())
    if not has_accounts:
        return "recovery_required", "No administrator account was found. Account recovery required. " + RECOVERY_STEPS, False
    if unsupported or interrupted:
        if unsupported:
            return "recovery_required", "This installation contains an unsupported administrator account. Sign-in is unavailable. Contact your administrator for assistance.", True
        return "recovery_required", "Administrator password setup was interrupted. Account recovery required. " + RECOVERY_STEPS, True
    if not any((root / name).exists() for name in ("app_settings.txt", "app_settings.json")):
        return "choice_required", "Existing Fulminate accounts were found on this Windows user account.", True
    return "existing", "Sign in with your existing account.", True


def accept_existing(root: Path):
    from Application.credentials.service import get_credential_service
    if inspect_accounts(root)[0] not in {"choice_required", "existing"}:
        raise RuntimeError("The existing account data could not be verified.")
    get_credential_service()


def create_account(root: Path, password: str):
    from Application.credentials.service import CredentialService, get_credential_service
    from Application.security.authentication.service import AuthService, DEFAULT_ADMIN_USERNAME
    # Recheck without opening an account database that appeared since inspection.
    from Application.credentials.crypto import ACTIVE_KEY_VERSION, SystemKeyStore
    from Application.credentials.database import resolve_client_database_path
    from Application.storage_paths import check_no_links
    path = resolve_client_database_path()
    check_no_links(path)
    if (path.exists() or prior_use(root, path)
            or SystemKeyStore().get(ACTIVE_KEY_VERSION)):
        raise RuntimeError("Account setup is no longer available.")
    credentials = CredentialService()
    credentials.initialize(fresh_confirmed=True)
    AuthService(credentials.database).bootstrap_admin(DEFAULT_ADMIN_USERNAME, password)
    # The ordinary cached service reopens and verifies the newly created database.
    get_credential_service()


def setup_lifespan(operational_lifespan, registry):
    @asynccontextmanager
    async def lifespan(app):
        state = app.state.account_setup = SetupState()
        root = Path(getattr(registry, "app_root", resolve_app_root())).resolve()
        try:
            state.state, state.message, state.has_accounts = await asyncio.to_thread(inspect_accounts, root)
        except Exception:
            state.state, state.message = "recovery_required", RECOVERY
        app.state.account_setup_root = root
        entered = asyncio.Event()
        stop = asyncio.Event()

        async def run_runtime():
            try:
                await state.start_runtime.wait()
                storage = getattr(app.state, "storage", None)
                if storage is not None and storage.phase == "unconfigured":
                    if state.state == "starting":
                        state.state, state.message = "ready", "Sign in to choose storage."
                    entered.set()
                    await storage.selected.wait()
                    if stop.is_set():
                        return
                async with operational_lifespan(app):
                    if state.state == "starting":
                        state.state, state.message = "ready", "Sign in with your administrator account."
                    entered.set()
                    await stop.wait()
            except asyncio.CancelledError:
                raise
            except Exception as exc:
                from loguru import logger
                logger.warning("Sidecar operational startup failed: {}", type(exc).__name__)
                storage = getattr(app.state, "storage", None)
                if storage is not None:
                    storage.phase = "unavailable"
                    storage.error_code = "STORAGE_INITIALIZATION_FAILED"
                    storage.message = "Storage services could not start. Close and reopen Fulminate. If this continues, check the run log."
                else:
                    state.state, state.message = "blocked", "Startup failed. Close Fulminate and check local access before trying again."
                entered.set()

        task = asyncio.create_task(run_runtime())
        if state.state == "existing":
            try:
                # Configured copies retain ordinary initialization, after inspection.
                await asyncio.to_thread(accept_existing, root)
                state.start_runtime.set()
                await entered.wait()
            except Exception:
                state.state, state.message = "recovery_required", RECOVERY
        try:
            yield
        finally:
            if state.creation_task is not None:
                await asyncio.shield(state.creation_task)
            if state.acceptance_task is not None:
                await asyncio.shield(state.acceptance_task)
            stop.set()
            storage = getattr(app.state, "storage", None)
            if storage is not None:
                storage.selected.set()
            if not state.start_runtime.is_set():
                task.cancel()
            try:
                await task
            except asyncio.CancelledError:
                pass
    return lifespan
