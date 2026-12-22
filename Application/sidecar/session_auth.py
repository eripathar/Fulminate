from __future__ import annotations

import asyncio
from typing import Any

from Application.browser_core.auth_conditions import PASSWORD_EXPIRED_USER_MESSAGE
from Application.browser_core.login_detection import is_password_expired_page


async def is_portal_password_expired(downloader: Any) -> bool:
    page = getattr(downloader, "page", None)
    return await is_password_expired_page(page)


async def is_portal_authenticated(
    downloader: Any, *, recover: bool = False, timeout_sec: float = 8.0, require_verified_identity: bool = True,
) -> tuple[bool, bool, str]:
    """Return (browser_running, logged_in, message) using one shared auth check."""

    if downloader is None:
        return False, False, "Session not found."

    if getattr(downloader, "_portal_adoption_in_progress", False):
        return True, False, "Connecting the system browser..."
    try:
        if recover and not downloader.is_browser_running():
            await downloader.ensure_browser_started()
            await downloader.navigate_to_gst_portal()

        browser_running = bool(downloader.is_browser_running())
        if not browser_running:
            return False, False, "Portal browser is closed."

        if await is_portal_password_expired(downloader):
            return True, False, PASSWORD_EXPIRED_USER_MESSAGE

        needs_login = await asyncio.wait_for(downloader.check_login_status(), timeout=timeout_sec)
        if require_verified_identity:
            expected_identity = bool(str(getattr(downloader, "gstin", "") or "").strip())
            if not getattr(downloader, "_gst_identity_verified", not expected_identity):
                return True, False, "The active GST registration must be verified for the selected client. Start login again."
            if getattr(getattr(downloader, "_session", None), "_cdp_adopted", False) and not getattr(downloader, "_cdp_identity_verified", False):
                return True, False, "Verifying the system-browser GST login."
        return True, not bool(needs_login), "Portal is live." if not needs_login else "Portal login is required."
    except Exception as exc:
        browser_running = bool(downloader.is_browser_running())
        if not browser_running:
            return False, False, "Portal browser is closed."
        return True, False, f"Portal status check failed: {exc}"
