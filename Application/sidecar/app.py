from __future__ import annotations

import asyncio
import inspect
import os
import secrets
from contextlib import asynccontextmanager

from fastapi import Depends, FastAPI
from fastapi.middleware.cors import CORSMiddleware
from loguru import logger

from Application.modules.registry import ModuleRegistry, get_module_registry
from Application.sidecar.config import resolve_app_root, resolve_default_download_dir, runtime_mode_label
from Application.sidecar.activity_adapters import run_activity_adapter
from Application.business_workflows.settings_workflow import as_bool_setting, load_settings, resolve_saved_browser_choice
from Application.sidecar.downloads_runtime import get_downloads_runtime
from Application.sidecar.reco_coordination import reco_job_manager
from Application.sidecar.browser_runtime import get_browser_prewarm_manager, resolve_browser_runtime_choice
from Application.sidecar.routes.auth import router as auth_router
from Application.security.authentication.routes import router as app_auth_router
from Application.sidecar.routes.clients import router as clients_router
from Application.sidecar.routes.client_contact import router as client_contact_router
from Application.sidecar.routes.client_workbooks import router as client_workbooks_router
from Application.sidecar.routes.client_backups import router as client_backups_router
from Application.sidecar.routes.login_jobs import router as login_jobs_router
from Application.sidecar.routes.conso import router as conso_router
from Application.sidecar.routes.conso_actions import router as conso_actions_router
from Application.sidecar.routes.navigation import router as navigation_router
from Application.sidecar.routes.reco_books import router as reco_books_router
from Application.sidecar.routes.reco import router as reco_router
from Application.sidecar.routes.reco_review import router as reco_review_router
from Application.sidecar.routes.reco_outward import router as reco_outward_router
from Application.sidecar.routes.refund import router as refund_router
from Application.sidecar.routes.return_import import router as return_import_router
from Application.sidecar.routes.search_tp import router as search_tp_router
from Application.sidecar.routes.browser_mode import router as browser_mode_router
from Application.sidecar.routes.manual_download import router as manual_download_router
from Application.sidecar.routes.modules import router as modules_router
from Application.sidecar.routes.remote import router as remote_router
from Application.sidecar.routes.remote_access import router as remote_access_router
from Application.sidecar.routes.remote_policy import router as remote_policy_router
from Application.sidecar.routes.settings import router as settings_router
from Application.sidecar.routes.app_update import router as app_update_router
from Application.sidecar.routes.activity import router as activity_router
from Application.sidecar.routes.schedules import router as schedules_router
from Application.sidecar.routes.tools import router as tools_router
from Application.sidecar.routes.utilities import router as utilities_router
from Application.sidecar.routes.compare_files import router as compare_files_router
from Application.sidecar.routes.self_invoice_utilities import router as self_invoice_utilities_router
from Application.sidecar.routes.gstr1_nil import router as gstr1_nil_router
from Application.sidecar.routes.gstr3b_nil import router as gstr3b_nil_router
from Application.sidecar.routes.portal_pw_session import router as portal_pw_session_router
from Application.sidecar.routes.gstr9 import router as gstr9_router
from Application.sidecar.routes.annual_package import router as annual_package_router
from Application.sidecar.session_store import destroy_all_sessions
from Application.sidecar.security import (
    SidecarCallerAuthMiddleware,
    configured_caller_tokens,
    trusted_principal_id,
    require_scope,
)
from Application.sidecar.upload_limits import UploadBodyLimitMiddleware, local_upload_budgets
from Application.sidecar.remote_access_policy import RemoteAccessPolicy
from Application.sidecar.runtime_locator import remove_runtime_locator, write_runtime_locator
from Application.sidecar.config import resolve_sidecar_address
from Application.sidecar.runtime_control import workspace_owned
from Application.sidecar.tally_import_store import tally_import_store
from Incometax.routes import router as income_tax_router
from Incometax.session import income_tax_login_manager


def _allowed_dev_origins() -> list[str]:
    origins = [
        "tauri://localhost",
        "http://tauri.localhost",
        "https://tauri.localhost",
    ]
    if not str(os.environ.get("FULMINATE_APP_ROOT", "") or "").strip():
        for host in ("localhost", "127.0.0.1"):
            for port in range(5173, 5179):
                origins.append(f"http://{host}:{port}")
    return origins


@workspace_owned
def create_app(
    *,
    module_registry: ModuleRegistry | None = None,
    sidecar_token: str | None = None,
    caller_tokens: dict[str, str] | None = None,
) -> FastAPI:
    registry = module_registry or get_module_registry()

    from Application.security.authentication.startup import setup_lifespan

    @asynccontextmanager
    async def operational_lifespan(_app: FastAPI):
        from pathlib import Path
        app_root = Path(getattr(registry, "app_root", resolve_app_root())).resolve()
        storage = _app.state.storage
        if not await asyncio.to_thread(storage.prepare, _app.state.runtime_owner):
            _app.state.runtime_cleanup_complete = True
            yield
            return
        default_download_dir = resolve_default_download_dir(app_root)
        from Application.mdlog import init_run_logger
        init_run_logger(storage.root)
        from Application.sidecar.temp_cleanup import cleanup_legacy_temp_directories, temp_root

        temp_root(app_root).mkdir(parents=True, exist_ok=True)
        await asyncio.to_thread(cleanup_legacy_temp_directories, app_root)
        from Application.sidecar.remote_staging_cleanup import cleanup_abandoned_transfers
        await asyncio.to_thread(cleanup_abandoned_transfers, app_root)
        from Application.browser_core.session_persistence import session_exists

        await asyncio.to_thread(session_exists)
        logger.info(
            f"Sidecar startup mode={runtime_mode_label()} app_root={app_root} default_download_root={default_download_dir}"
        )
        registry.log_summary()
        from Application.sidecar.remote_context import DefaultWorkspaceResolver
        await asyncio.to_thread(DefaultWorkspaceResolver(
            app_root / "app_settings.txt", app_root / "app_settings.json"
        ).resolve)
        from Application.tool_runtime.runtime import ToolRuntime
        from Application.credentials.workbook_io import client_workbook_staging
        client_workbook_staging.cleanup()
        available_modules = tuple(record.module_id for record in registry.records() if record.available)
        mcp_token = resolved_caller_tokens.get("mcp", "")
        mcp_principal_id = trusted_principal_id("mcp", mcp_token) if mcp_token else ""
        tool_runtime = ToolRuntime(
            app_root=app_root, available_modules=available_modules, mcp_principal_id=mcp_principal_id,
        )
        initialized = reco_started = False
        runtime = activity_task = None
        locator_paths = []
        activity_stop = asyncio.Event()
        cleanup_results = []

        async def cleanup(label, operation, *args) -> bool:
            try:
                result = operation(*args)
                if inspect.isawaitable(result):
                    result = await result
                cleanup_results.append(result is not False)
                return result is not False
            except (Exception, asyncio.CancelledError) as exc:
                logger.warning("Sidecar {} cleanup failed: {}", label, type(exc).__name__)
                cleanup_results.append(False)
                return False

        _app.state.runtime_cleanup_complete = False
        try:
            await tool_runtime.initialize(before_workers=storage.mark_initialized)
            initialized = True
            _app.state.tool_runtime = tool_runtime
            reco_started = True
            await reco_job_manager.startup()
            from Application.browser_core.cdp_runtime import _schedule_stale_profile_purge
            _schedule_stale_profile_purge()
            await asyncio.to_thread(tally_import_store.cleanup, remove_all=True)
            runtime = get_downloads_runtime(default_download_dir)
            runtime.start()
            settings = load_settings(app_root / "app_settings.txt", app_root / "app_settings.json").values
            try:
                if as_bool_setting(settings, "keep_browser_ready", False):
                    browser_choice, _use_system_edge = resolve_browser_runtime_choice(
                        resolve_saved_browser_choice(settings),
                        as_bool_setting(settings, "use_system_edge", False),
                    )
                    await get_browser_prewarm_manager().configure(enabled=True, browser_choice=browser_choice)
            except Exception as exc:
                logger.warning("Browser prewarm startup skipped: {}", type(exc).__name__)
            activity_task = asyncio.create_task(run_activity_adapter(activity_stop, registry, tool_runtime))
            storage.phase = "ready"
            yield
        finally:
            gateway_stopped = await cleanup("gateway", _app.state.remote_gateway_runtime.shutdown)
            remote = getattr(_app.state, "remote_services", None)
            remote_drained = await cleanup("private invocations", remote.drain_invocations) if remote else True
            reco_stopped = await cleanup("reconciliation", reco_job_manager.shutdown) if reco_started else True
            from Application.sidecar.conso_jobs import shutdown_conso_jobs
            from Application.sidecar.preparation_jobs import shutdown as shutdown_packages
            await cleanup("annual packages", shutdown_packages)
            conso_stopped = await cleanup("consolidation", shutdown_conso_jobs)
            workers_stopped = gateway_stopped and remote_drained and reco_stopped and conso_stopped
            if remote and workers_stopped:
                await cleanup("private transfers", remote.aclose)
            activity_stop.set()
            if activity_task is not None:
                await cleanup("activity", lambda: activity_task)
            for locator_path in locator_paths:
                await cleanup("locator", remove_runtime_locator, locator_path)
            tools_closed = (await cleanup("tool runtime", tool_runtime.close)
                            if initialized and workers_stopped else tool_runtime.cleanup_complete)
            if workers_stopped and tools_closed:
                await cleanup("imports", lambda: asyncio.to_thread(tally_import_store.cleanup, remove_all=True))
                if runtime is not None:
                    scans_finished = await cleanup("file scans", runtime.finish_scans)
                    if scans_finished:
                        await cleanup("file index", runtime.stop)
                await cleanup("income tax sessions", income_tax_login_manager.close)
                await cleanup("GST sessions", destroy_all_sessions)
                await cleanup("workbook staging", client_workbook_staging.cleanup)
                await cleanup("browser prewarm", get_browser_prewarm_manager().shutdown)
                interaction = registry.load_interaction("captcha-interaction")
                if interaction is not None:
                    await cleanup("CAPTCHA worker", lambda: asyncio.to_thread(interaction.shutdown))
            else:
                logger.warning("Worker dependencies retained because sidecar shutdown is incomplete.")
            _app.state.runtime_cleanup_complete = workers_stopped and tools_closed and all(cleanup_results)


    lifespan = setup_lifespan(operational_lifespan, registry)

    from Application.sidecar.storage_lifespan import with_runtime_locators
    app = FastAPI(title="GSTR Sidecar", version="0.63.0a0", lifespan=with_runtime_locators(lifespan))
    app.state.module_registry = registry
    from Application.storage_setup import StorageState
    from Application.sidecar.storage_gate import StorageGate
    from Application.sidecar.storage_routes import router as storage_router, remote_router as remote_storage_router
    from pathlib import Path
    app.state.storage = StorageState(Path(getattr(registry, "app_root", resolve_app_root())).resolve())
    app.add_middleware(StorageGate, application=app)
    app.include_router(storage_router)
    app.include_router(remote_storage_router)
    resolved_caller_tokens = configured_caller_tokens(caller_tokens, legacy_token=sidecar_token)
    if resolved_caller_tokens.get("browser_dev"):
        resolved_caller_tokens.setdefault("vite_proxy", secrets.token_hex(32))
        resolved_caller_tokens["full_development"] = secrets.token_hex(32)
    app.state.runtime_locator_tokens = resolved_caller_tokens
    remote_token = resolved_caller_tokens.get("remote_browser") or secrets.token_hex(32)
    resolved_caller_tokens.setdefault("remote_browser", remote_token)
    from Application.sidecar.remote_gateway_runtime import RemoteGatewayRuntime
    from pathlib import Path
    app_root = Path(getattr(registry, "app_root", resolve_app_root())).resolve()
    startup_settings = load_settings(app_root / "app_settings.txt", app_root / "app_settings.json").values
    app.state.upcoming_flags = {
        key: startup_settings.get(key) is True for key in ("upcoming_enabled", "upcoming_updates_enabled")
    }
    legacy_scoped_identity = str(startup_settings.get(
        "remote_allowed_identity", startup_settings.get("remote allowed identity", "")
    ) or "").strip()
    app.state.remote_access_policy = RemoteAccessPolicy(
        app_root, legacy_scoped_identity=legacy_scoped_identity,
    )
    app.state.remote_principal_id = ""
    app.state.remote_gateway_runtime = RemoteGatewayRuntime(
        app_root=app_root, upstream_url=resolve_sidecar_address().base_url,
        token=remote_token, sidecar_app=app,
    )
    app.state.sidecar_token_configured = bool(resolved_caller_tokens)
    app.state.runtime_caller_tokens = tuple(resolved_caller_tokens.values())
    app.add_middleware(UploadBodyLimitMiddleware, budgets=local_upload_budgets())
    app.add_middleware(
        SidecarCallerAuthMiddleware,
        tokens=resolved_caller_tokens,
    )
    app.add_middleware(
        CORSMiddleware,
        allow_origins=_allowed_dev_origins(),
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    @app.get("/health", tags=["system"])
    def health() -> dict[str, str]:
        return {"status": "ok"}

    app.include_router(auth_router)
    app.include_router(app_auth_router)
    from Application.security.authentication.setup_routes import router as setup_router
    app.include_router(setup_router)
    from Application.sidecar.routes.gstr9_workbook_entry import router as gstr9_entry_router
    app.include_router(gstr9_entry_router)
    ordinary = [Depends(require_scope("ui:ordinary"))]
    app.include_router(modules_router, dependencies=ordinary)
    app.include_router(remote_router)
    app.include_router(remote_access_router)
    app.include_router(remote_policy_router)
    app.include_router(clients_router)
    app.include_router(client_contact_router)
    app.include_router(client_workbooks_router)
    app.include_router(client_backups_router)
    app.include_router(login_jobs_router)
    app.include_router(browser_mode_router, dependencies=ordinary)
    app.include_router(manual_download_router, dependencies=ordinary)
    app.include_router(settings_router, dependencies=ordinary)
    app.include_router(app_update_router, dependencies=ordinary)
    # The chatbot is switched off for now  63; its code stays in routes/chatbot.py.
    app.include_router(activity_router)
    app.include_router(schedules_router)
    app.include_router(tools_router)
    app.include_router(utilities_router, dependencies=ordinary)
    app.include_router(compare_files_router)
    app.include_router(self_invoice_utilities_router, dependencies=ordinary)
    app.include_router(navigation_router, dependencies=ordinary)
    app.include_router(gstr1_nil_router)
    app.include_router(gstr3b_nil_router)
    app.include_router(portal_pw_session_router)
    app.include_router(gstr9_router, dependencies=ordinary)
    app.include_router(annual_package_router, prefix="/api/annual-package", dependencies=ordinary)
    app.include_router(annual_package_router, prefix="/api/preparation-package", dependencies=ordinary)
    app.include_router(reco_books_router, dependencies=ordinary)
    app.include_router(reco_router, dependencies=ordinary)
    app.include_router(reco_review_router, dependencies=ordinary)
    app.include_router(reco_outward_router, dependencies=ordinary)
    app.include_router(conso_router, dependencies=ordinary)
    app.include_router(conso_actions_router, dependencies=ordinary)
    app.include_router(refund_router, dependencies=ordinary)
    app.include_router(return_import_router)
    app.include_router(search_tp_router, dependencies=ordinary)
    app.include_router(income_tax_router, dependencies=ordinary)

    # Catalog declaration order is the global optional-router registration order.
    for record in registry.records():
        if not record.available:
            continue
        for optional_router in registry.load_routers(record.module_id):
            app.include_router(optional_router, dependencies=[] if optional_router.dependencies else ordinary)

    return app
