from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from Application.browser_core.gst_session_identity import verify_active_gst_identity
from Application.business_rules.gstin_validation import normalize_gstin
from Application.business_workflows.settings_workflow import (
    load_settings,
    resolve_saved_browser_choice,
)
from Application.credentials.service import get_credential_service
from Application.processing.clients.folders import extract_gstin_from_folder
from Application.sidecar.browser_runtime import resolve_browser_runtime_choice
from Application.sidecar.config import resolve_app_root, resolve_default_download_dir
from Application.browser_core.auth_conditions import PortalAuthCondition, PortalAuthRequiredError


@dataclass(frozen=True)
class ConnectedGstClient:
    client_id: str
    login_id: str
    session_id: str
    gstin: str
    gstin_folder: str
    downloader: object
    reused: bool
    auth_condition: str = "authenticated"


def _browser_choice(app_root: Path) -> tuple[str, bool]:
    snapshot = load_settings(
        app_root / "app_settings.txt", app_root / "app_settings.json"
    )
    settings = dict(snapshot.values)
    return resolve_browser_runtime_choice(
        resolve_saved_browser_choice(settings),
        bool(settings.get("use_system_edge", False)),
    )


async def connect_saved_gst_client(
    *,
    login_id: str,
    username: str = "",
    expected_client_id: str = "",
    expected_gstin: str = "",
    gstin_folder: str = "",
) -> ConnectedGstClient:
    """Connect one exact saved GST login and verify its live portal identity."""
    # Executable-branch imports keep optional browser implementations out of startup.
    from Application.browser_core.download_workflow import ensure_logged_in_downloader
    from Application.sidecar.session_store import (
        acquire_or_create_session_for_client,
        destroy_session,
    )

    service = get_credential_service()
    resolved_login_id = str(login_id or "").strip()
    if not resolved_login_id and username:
        matches = [
            login
            for client_row in service.list_clients(portal_type="GST")
            for login in client_row.get("logins", ())
            if login.get("portal_type") == "GST"
            and str(login.get("username", "")).strip() == str(username).strip()
        ]
        if len(matches) == 1:
            resolved_login_id = str(matches[0].get("login_id", ""))
    try:
        lease = service.acquire_lease(resolved_login_id)
        client = service.get_client(lease.client_id)
    except KeyError as exc:
        raise RuntimeError("Saved GST login was not found.") from exc
    if lease.portal_type != "GST":
        raise RuntimeError("A GST login is required.")
    if expected_client_id and lease.client_id != expected_client_id:
        raise RuntimeError("The selected client does not own this GST login.")

    login = next(
        (item for item in client.get("logins", ()) if item.get("login_id") == lease.login_id),
        None,
    )
    if not login:
        raise RuntimeError("Saved GST login was not found.")
    saved_gstin = normalize_gstin(login.get("identifier_value", ""))
    requested_gstin = normalize_gstin(expected_gstin) or saved_gstin
    if not saved_gstin or requested_gstin != saved_gstin:
        raise RuntimeError("The selected client GST registration does not match its saved login.")

    app_root = resolve_app_root()
    download_dir = resolve_default_download_dir(app_root)
    browser_choice, use_system_edge = _browser_choice(app_root)
    password = lease.password
    acquired = await acquire_or_create_session_for_client(
        username=lease.username,
        password=password,
        download_dir=str(download_dir),
        use_system_edge=use_system_edge,
        browser_choice=browser_choice,
        gstin=requested_gstin,
        gstin_folder=str(gstin_folder or "").strip(),
        trade_name=str(client.get("name", "")),
        client_id=lease.client_id,
        login_id=lease.login_id,
        portal_type=lease.portal_type,
    )
    downloader = acquired.downloader
    try:
        downloader, resolved_gstin, resolved_folder = await ensure_logged_in_downloader(
            downloader_ref=lambda: downloader,
            username=lease.username,
            password=password,
            download_dir=download_dir,
            browser_choice=browser_choice,
            use_system_edge=use_system_edge,
            captcha_prompt_callback=None,
            download_notify_callback=None,
            report_cb=lambda _message: None,
            seed_gstin=requested_gstin,
            seed_gstin_folder=str(gstin_folder or "").strip(),
        )
        await verify_active_gst_identity(downloader, requested_gstin)
        folder_gstin = extract_gstin_from_folder(str(resolved_folder or ""))
        if folder_gstin and normalize_gstin(folder_gstin) != requested_gstin:
            raise RuntimeError("The selected client folder does not match its GST registration.")
        return ConnectedGstClient(
            client_id=lease.client_id,
            login_id=lease.login_id,
            session_id=acquired.session_id,
            gstin=normalize_gstin(resolved_gstin) or requested_gstin,
            gstin_folder=str(resolved_folder or ""),
            downloader=downloader,
            reused=acquired.reused,
        )
    except PortalAuthRequiredError as exc:
        if exc.condition == PortalAuthCondition.PASSWORD_EXPIRED:
            downloader._portal_login_state = "password_expired"
            downloader._portal_login_message = str(exc)
            return ConnectedGstClient(
                client_id=lease.client_id,
                login_id=lease.login_id,
                session_id=acquired.session_id,
                gstin=requested_gstin,
                gstin_folder=str(getattr(downloader, "gstin_folder", "") or gstin_folder),
                downloader=downloader,
                reused=acquired.reused,
                auth_condition=exc.condition.value,
            )
        raise
    except Exception:
        if not acquired.reused:
            await destroy_session(acquired.session_id)
        raise
    finally:
        downloader.password = ""
        password = ""
