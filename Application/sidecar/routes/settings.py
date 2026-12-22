from __future__ import annotations

import json
import os
import sys
from collections.abc import Callable
from pathlib import Path
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Request
from loguru import logger
from pydantic import BaseModel, ConfigDict

from Application.sidecar.security import is_full_development_request, is_host_desktop_request, require_scope
from Application.sidecar import folder_open
from Application.sidecar.routes.app_update import upcoming_flags
from Application.security.authentication.routes import admin_user, current_user, UserIdentity
from Application.security.authorization.service import require_client_access

from Application.business_workflows.settings_workflow import (
    as_bool_setting,
    load_settings,
    resolve_saved_browser_choice,
    save_settings,
)
from Application.business_workflows.business_preferences import (
    apply_business_preferences, business_preference_values,
)
from Application.sidecar.browser_runtime import (
    get_browser_prewarm_manager,
    normalize_browser_choice,
    resolve_browser_runtime_choice,
    playwright_chromium_available,
    system_chrome_available,
    system_edge_available,
)
from Application.sidecar.browser_runtime_install import get_browser_runtime_install_manager
from Application.sidecar.config import resolve_app_root
from Application.sidecar.settings_models import (
    ActiveSessionResponse,
    BrowserRuntimeInstallJobResponse,
    BrowserRuntimeInstallStartResponse,
    BrowserRuntimeStatusResponse,
    GlobalSettingsResponse,
    GlobalSettingsUpdateRequest,
)
from Application.sidecar.session_store import get_active_session, set_show_download_banner
from Application.tool_runtime.definitions import MCP_FIXED_ALLOW_TOOLS, effective_mcp_permission
from Application.tool_runtime.permission_store import MCP_POLICY_KEY

router = APIRouter(prefix="/settings", tags=["settings"])

_APP_ROOT = resolve_app_root()
_SETTINGS_FILE = _APP_ROOT / "app_settings.txt"
_LEGACY_SETTINGS_FILE = _APP_ROOT / "app_settings.json"


class McpToolPermissionsUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    permissions: dict[str, str]


class McpClientFolderRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    client: Literal["claude_desktop", "antigravity", "codex"]


@router.get("/mcp-tools", dependencies=[Depends(require_scope("ui:ordinary"))])
async def get_mcp_tool_permissions(request: Request) -> dict[str, object]:
    runtime = request.app.state.tool_runtime
    saved = await runtime.store.tool_permissions(MCP_POLICY_KEY)
    available_modules = set(runtime.resolver.available_modules)
    tools = []
    for definition in runtime.registry.definitions(source="mcp", include_unavailable=True):
        available = set(definition.required_modules).issubset(available_modules)
        tools.append({
            "id": definition.ref.name,
            "description": definition.title,
            "availability": "available" if available else "unavailable",
            "permission": effective_mcp_permission(definition.ref.name, saved.get(definition.ref.name)),
        })
    return {"tools": tools}


@router.put("/mcp-tools", dependencies=[Depends(require_scope("ui:ordinary")), Depends(admin_user)])
async def update_mcp_tool_permissions(
    payload: McpToolPermissionsUpdate, request: Request
) -> dict[str, object]:
    runtime = request.app.state.tool_runtime
    definitions = {
        item.ref.name: item
        for item in runtime.registry.definitions(source="mcp", include_unavailable=True)
    }
    permissions = {name: value for name, value in payload.permissions.items() if name not in MCP_FIXED_ALLOW_TOOLS}
    invalid = set(permissions) - set(definitions)
    if invalid or any(value not in {"allow", "ask", "off"} for value in permissions.values()):
        raise HTTPException(status_code=422, detail="Invalid MCP tool permission policy.")
    await runtime.store.save_tool_permissions(MCP_POLICY_KEY, permissions)  # type: ignore[arg-type]
    return await get_mcp_tool_permissions(request)


def _build_active_session_response(user: UserIdentity | None = None) -> ActiveSessionResponse | None:
    active = get_active_session()
    if not active:
        return None
    session_id, downloader = active
    if user is not None and user.role != "admin":
        from Application.sidecar.session_store import get_session_target
        target = get_session_target(session_id)
        if target is None:
            return None
        try:
            require_client_access(user, target[0])
        except HTTPException as exc:
            if exc.status_code != 403:
                raise
            return None
    return ActiveSessionResponse(
        session_id=session_id,
        browser_choice=normalize_browser_choice(getattr(downloader, "browser_choice", "pw")),
        browser_running=bool(downloader.is_browser_running()),
    )


@router.get("/global", response_model=GlobalSettingsResponse)
async def get_global_settings(request: Request, user: UserIdentity = Depends(current_user)) -> GlobalSettingsResponse:
    snapshot = load_settings(_SETTINGS_FILE, _LEGACY_SETTINGS_FILE)
    settings = dict(snapshot.values)
    requested_browser_choice = resolve_saved_browser_choice(settings)
    try:
        browser_choice, use_system_edge = resolve_browser_runtime_choice(
            requested_browser_choice,
            as_bool_setting(settings, "use_system_edge", False),
        )
    except RuntimeError:
        browser_choice = normalize_browser_choice(
            requested_browser_choice,
            as_bool_setting(settings, "use_system_edge", False),
        )
        use_system_edge = browser_choice == "edge"
    saved_browser_mode = str(settings.get("browser_mode") or "headed_automated").strip()
    if saved_browser_mode not in ("headed_automated", "headed_manual"):
        saved_browser_mode = "headed_automated"
    return GlobalSettingsResponse(
        browser_choice=browser_choice,
        use_system_edge=use_system_edge,
        mcp_security_notice_suppressed=as_bool_setting(settings, "mcp_security_notice_suppressed", False),
        playwright_missing_prompt_suppressed=as_bool_setting(settings, "playwright_missing_prompt_suppressed", False),
        show_download_banner=as_bool_setting(settings, "show_download_banner", True),
        keep_browser_ready=as_bool_setting(settings, "keep_browser_ready", False),
        skip_intro_screen=as_bool_setting(settings, "skip_intro_screen"),
        browser_mode=saved_browser_mode,
        **business_preference_values(settings),
        **upcoming_flags(request),
        active_session=_build_active_session_response(user),
    )


@router.put("/global", response_model=GlobalSettingsResponse)
async def update_global_settings(req: GlobalSettingsUpdateRequest, request: Request, user: UserIdentity = Depends(admin_user)) -> GlobalSettingsResponse:
    if req.skip_intro_screen is not None and is_full_development_request(request):
        raise HTTPException(403, "The intro setting is available only on the host PC.")
    snapshot = load_settings(_SETTINGS_FILE, _LEGACY_SETTINGS_FILE)
    settings = dict(snapshot.values)
    baseline = dict(settings)
    if req.skip_intro_screen is not None:
        settings["skip_intro_screen"] = req.skip_intro_screen
        if req.model_dump(exclude_none=True).keys() == {"skip_intro_screen"}:
            save_settings(_SETTINGS_FILE, settings, baseline=baseline)
            return await get_global_settings(request, user)
    requested_browser_choice = req.browser_choice or resolve_saved_browser_choice(settings)
    browser_choice = normalize_browser_choice(requested_browser_choice)
    active_session = _build_active_session_response()
    if active_session and active_session.browser_choice != browser_choice:
        raise HTTPException(
            status_code=409,
            detail=(
                f"Active portal session is using {active_session.browser_choice.upper()}. "
                "Close that session before switching the global browser."
            ),
        )

    settings["browser_choice"] = browser_choice
    settings["use_system_edge"] = browser_choice == "edge"
    if req.mcp_security_notice_suppressed is not None:
        settings["mcp_security_notice_suppressed"] = bool(req.mcp_security_notice_suppressed)
    if req.playwright_missing_prompt_suppressed is not None:
        settings["playwright_missing_prompt_suppressed"] = bool(req.playwright_missing_prompt_suppressed)
    if req.show_download_banner is not None:
        settings["show_download_banner"] = bool(req.show_download_banner)
        await set_show_download_banner(bool(req.show_download_banner))
    if req.keep_browser_ready is not None:
        settings["keep_browser_ready"] = bool(req.keep_browser_ready)
    if req.browser_mode is not None:
        mode = str(req.browser_mode).strip()
        if mode in ("headed_automated", "headed_manual"):
            settings["browser_mode"] = mode
    apply_business_preferences(settings, req.model_dump(exclude_none=True))
    save_settings(_SETTINGS_FILE, settings, baseline=baseline)
    await get_browser_prewarm_manager().configure(
        enabled=as_bool_setting(settings, "keep_browser_ready", False),
        browser_choice=browser_choice,
    )

    saved_browser_mode = str(settings.get("browser_mode") or "headed_automated").strip()
    return GlobalSettingsResponse(
        browser_choice=browser_choice,
        use_system_edge=browser_choice == "edge",
        mcp_security_notice_suppressed=as_bool_setting(settings, "mcp_security_notice_suppressed", False),
        playwright_missing_prompt_suppressed=as_bool_setting(settings, "playwright_missing_prompt_suppressed", False),
        show_download_banner=as_bool_setting(settings, "show_download_banner", True),
        keep_browser_ready=as_bool_setting(settings, "keep_browser_ready", False),
        skip_intro_screen=as_bool_setting(settings, "skip_intro_screen"),
        browser_mode=saved_browser_mode,
        **business_preference_values(settings),
        **upcoming_flags(request),
        active_session=_build_active_session_response(user),
    )


def _two_b_conso_amendment_mode(settings: dict) -> str:
    return business_preference_values(settings)["two_b_conso_amendment_mode"]


def _gstr1_conso_validation_mode(settings: dict) -> str:
    return business_preference_values(settings)["gstr1_conso_validation_mode"]


@router.get("/browser-runtime", response_model=BrowserRuntimeStatusResponse)
async def get_browser_runtime_status() -> BrowserRuntimeStatusResponse:
    return BrowserRuntimeStatusResponse(
        playwright_chromium_available=playwright_chromium_available(),
        system_edge_available=system_edge_available(),
        system_chrome_available=system_chrome_available(),
    )


@router.post("/browser-runtime/install-chromium", response_model=BrowserRuntimeInstallStartResponse, dependencies=[Depends(admin_user)])
async def install_browser_runtime() -> BrowserRuntimeInstallStartResponse:
    job_id, job = get_browser_runtime_install_manager().start()
    return BrowserRuntimeInstallStartResponse(job_id=job_id, status=job["status"], message=job["message"])


@router.post("/browser-runtime/install-chromium/{job_id}/cancel", response_model=BrowserRuntimeInstallJobResponse, dependencies=[Depends(admin_user)])
async def cancel_browser_runtime_install(job_id: str) -> BrowserRuntimeInstallJobResponse:
    job = await get_browser_runtime_install_manager().cancel(job_id)
    if job is None:
        raise HTTPException(status_code=404, detail="Playwright Chromium install was not found. Start the download again.")
    return BrowserRuntimeInstallJobResponse(job_id=job_id, status=job["status"], message=job["message"])


@router.get("/browser-runtime/install-chromium/{job_id}", response_model=BrowserRuntimeInstallJobResponse)
async def get_browser_runtime_install(job_id: str) -> BrowserRuntimeInstallJobResponse:
    job = get_browser_runtime_install_manager().get(job_id)
    if job is None:
        raise HTTPException(status_code=404, detail="Playwright Chromium install was not found. Start the download again.")
    return BrowserRuntimeInstallJobResponse(job_id=job_id, status=job["status"], message=job["message"])


_MCP_CONFIG_LOCAL_ONLY = "MCP configuration is available only on the computer running Fulminate."
_MCP_CONFIG_ACCESS = [Depends(require_scope("ui:ordinary")), Depends(admin_user)]


@router.get("/mcp-client-config", dependencies=_MCP_CONFIG_ACCESS)
def get_mcp_client_config(request: Request) -> dict[str, object]:
    if not is_host_desktop_request(request, allow_originless_get=True):
        return {"available": False, "message": _MCP_CONFIG_LOCAL_ONLY}
    if not request.app.state.module_registry.has_module("mcp-server"):
        return {"available": False, "message": "The MCP Server module is not installed in this build."}

    root = resolve_app_root()
    script = root / "Application" / "mcp_server" / "stdio.py"
    if not script.is_file():
        return {"available": False, "message": "The MCP Server launcher is missing. Restore the complete Fulminate folder."}

    python = root / "python" / "python.exe"
    development = not python.is_file()
    if development:
        python = Path(sys.executable)
        checkout_runtimes = {
            root / ".venv" / "Scripts" / "python.exe",
            root / "node_modules" / ".fulminate-setup" / "venv" / "Scripts" / "python.exe",
        }
        if python not in checkout_runtimes or not python.is_file():
            if (root / ".git").exists():
                message = "Start this checkout with StartFulminate.bat to enable MCP configuration."
            else:
                message = "The bundled Python runtime is missing. Run Fulminate setup, then try again."
            return {"available": False, "message": message}

    server = "fulminate-dev" if development else "fulminate"
    command = json.dumps(str(python), ensure_ascii=False)
    isolated, no_bytecode, entry = (json.dumps(value, ensure_ascii=False) for value in ("-I", "-B", str(script)))
    json_text = (
        f'"{server}": {{\n'
        f'  "command": {command},\n'
        f'  "args": [\n    {isolated},\n    {no_bytecode},\n    {entry}\n  ]\n'
        '}'
    )
    toml_text = f"[mcp_servers.{server}]\ncommand = {command}\nargs = [{isolated}, {no_bytecode}, {entry}]"
    return {
        "available": True,
        "development": development,
        "note": "Development checkout only. Do not share this configuration." if development else None,
        "clients": {
            "claude_desktop": {"copy_text": json_text},
            "antigravity": {"copy_text": json_text},
            "codex": {"copy_text": toml_text},
        },
    }


def _open_mcp_config_path(open_path: Callable[[Path], str], path: Path) -> dict[str, object]:
    try:
        open_path(path)
    except OSError as exc:
        logger.warning("Could not open MCP configuration path ({})", type(exc).__name__)
        return {"opened": False, "message": "Could not open it. Try again or open it manually."}
    return {"opened": True}


@router.post("/mcp-client-config/open-folder", dependencies=_MCP_CONFIG_ACCESS)
def open_mcp_client_folder(payload: McpClientFolderRequest, request: Request) -> dict[str, object]:
    if not is_host_desktop_request(request):
        return {"opened": False, "message": _MCP_CONFIG_LOCAL_ONLY}
    if payload.client == "claude_desktop":
        base, parts = os.environ.get("APPDATA"), ("Claude",)
    elif payload.client == "codex" and (codex_home := os.environ.get("CODEX_HOME")):
        base, parts = codex_home, ()
    else:
        base = os.environ.get("USERPROFILE")
        parts = (".gemini", "config") if payload.client == "antigravity" else (".codex",)
    if not base:
        return {"opened": False, "message": "This location could not be determined. Open Setup Help."}
    folder = Path(base).joinpath(*parts)
    if not folder.is_dir():
        return {"opened": False, "message": f"Folder not found: {folder}. Open Setup Help for other locations."}
    filename = {
        "claude_desktop": "claude_desktop_config.json",
        "antigravity": "mcp_config.json",
        "codex": "config.toml",
    }[payload.client]
    config_file = folder / filename
    if config_file.is_file():
        return _open_mcp_config_path(lambda path: folder_open.open_path_in_front(path, select_file=True), config_file)
    result = _open_mcp_config_path(folder_open.open_path_in_front, folder)
    if result["opened"]:
        result["message"] = f"{filename} was not found. Opened its folder."
    return result


@router.post("/mcp-client-config/open-help", dependencies=_MCP_CONFIG_ACCESS)
def open_mcp_setup_help(request: Request) -> dict[str, object]:
    if not is_host_desktop_request(request):
        return {"opened": False, "message": _MCP_CONFIG_LOCAL_ONLY}
    help_file = resolve_app_root() / "cli" / "README.md"
    if not help_file.is_file():
        return {"opened": False, "message": "Setup Help is not included in this build."}
    return _open_mcp_config_path(folder_open.open_file_with_default, help_file)
