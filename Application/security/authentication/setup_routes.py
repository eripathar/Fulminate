"""Host-only initial account setup; recovery remains an offline operation."""
import asyncio

from fastapi import APIRouter, Body, HTTPException, Request, Response

from Application.business_workflows.settings_workflow import as_bool_setting, load_settings

from Application.security.authentication.startup import RECOVERY, accept_existing, create_account
from Application.security.authentication.passwords import validate_password
from Application.sidecar.security import is_full_development_request

router = APIRouter(prefix="/api/app-auth/setup", tags=["app-auth"])


def host(request: Request):
    caller = getattr(request.state, "caller_identity", None)
    if (getattr(caller, "caller_type", "") not in {"tauri", "browser_dev"}
            or "ui:ordinary" not in getattr(caller, "scopes", ())
            or is_full_development_request(request)):
        raise HTTPException(403, "Account setup is available only on the host PC.")


@router.get("/status")
def status(request: Request, response: Response):
    host(request)
    root = request.app.state.account_setup_root
    settings = load_settings(root / "app_settings.txt", root / "app_settings.json", read_only=True).values
    response.headers["Cache-Control"] = "no-store"
    return {
        **request.app.state.account_setup.status(),
        "skip_intro_screen": as_bool_setting(settings, "skip_intro_screen"),
    }


@router.post("")
async def setup(request: Request, payload: dict = Body(...)):
    host(request)
    password, confirmation = payload.get("password"), payload.get("confirmation")
    try:
        validate_password(password)
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from exc
    if password != confirmation:
        raise HTTPException(400, "Passwords do not match.")
    state = request.app.state.account_setup
    async with state.lock:
        if state.state != "fresh":
            raise HTTPException(409, "Account setup is no longer available.")
        state.state, state.message = "starting", "Creating the administrator account."
        async def create():
            try:
                await asyncio.to_thread(create_account, request.app.state.account_setup_root, password)
            except Exception:
                state.state, state.message = "recovery_required", RECOVERY
                return
            state.has_accounts = True
            state.start_runtime.set()

        state.creation_task = asyncio.create_task(create())
        await asyncio.shield(state.creation_task)
        if state.state == "recovery_required":
            raise HTTPException(503, RECOVERY)
        return state.status()


@router.post("/use-existing")
async def use_existing(request: Request):
    host(request)
    state = request.app.state.account_setup
    async with state.lock:
        if state.state != "choice_required":
            raise HTTPException(409, "The existing-installation choice is no longer available.")
        state.state, state.message = "starting", "Opening the existing installation."

        async def accept():
            try:
                await asyncio.to_thread(accept_existing, request.app.state.account_setup_root)
            except Exception:
                state.state, state.message = "recovery_required", RECOVERY
                return
            state.has_accounts = True
            state.start_runtime.set()

        state.acceptance_task = asyncio.create_task(accept())
    # The retained task survives request cancellation; a retry sees starting.
    await asyncio.shield(state.acceptance_task)
    if state.state == "recovery_required":
        raise HTTPException(503, RECOVERY)
    return state.status()
