from __future__ import annotations

import asyncio
from dataclasses import dataclass
from types import SimpleNamespace

from loguru import logger

from Application.browser_core.gstin import fetch_gstin_from_portal
from Application.browser_core.popup import dismiss_portal_popups
from Application.business_rules.gstin_validation import normalize_gstin


GST_IDENTITY_TIMEOUT_SECONDS = 5.0


class GstSessionIdentityError(RuntimeError):
    """Raised when the live portal registration cannot be trusted."""


def invalidate_gst_identity(downloader) -> None:
    """Prevent an older, in-flight verification from restoring account trust."""
    downloader._gst_identity_generation = getattr(downloader, "_gst_identity_generation", 0) + 1
    downloader._gst_identity_verified = False
    downloader._cdp_identity_verified = False


def set_gst_page(downloader, page) -> None:
    """A different page must establish its own registration verification."""
    if page is not getattr(downloader, "page", None):
        invalidate_gst_identity(downloader)
    downloader.page = page


@dataclass(frozen=True)
class VerifiedGstIdentity:
    gstin: str
    business_name: str = ""


async def verify_active_gst_identity(
    downloader,
    expected_gstin: str,
    *,
    timeout_seconds: float = GST_IDENTITY_TIMEOUT_SECONDS,
) -> VerifiedGstIdentity:
    """Fetch and verify the active GSTIN instead of trusting cached session fields.
    
    Ensures the portal is healthy and free of blocking popups before verification.
    """
    expected = normalize_gstin(expected_gstin)
    generation = getattr(downloader, "_gst_identity_generation", 0)
    bound_registration = str(getattr(downloader, "gstin", "") or "").strip().upper()
    downloader._gst_identity_verified = False
    if not expected:
        raise GstSessionIdentityError("The selected client has no valid GST registration.")
    if bound_registration and bound_registration != expected:
        raise GstSessionIdentityError("The selected GST client does not match this login request. Start login again.")

    # Ensure portal is clean and popups are dismissed before verifying identity.
    page = getattr(downloader, "page", None)
    if page is not None:
        try:
            from Application.browser_core.portal_health import ensure_portal_healthy

            session_obj = SimpleNamespace(page=page, gst_home_url="https://www.gst.gov.in/")

            async def dismiss_before_identity():
                await dismiss_portal_popups(page)

            await ensure_portal_healthy(
                session_obj,
                label="gstin-verify",
                before_retry=dismiss_before_identity,
                retries=1,
                settle_timeout_ms=5000,
            )
        except Exception as portal_exc:
            logger.warning(f"Portal health check before GSTIN verify failed: {portal_exc}")
            # Don't fail the verification due to health check; continue and let the actual
            # verification attempt reveal if the portal is truly inaccessible.

    try:
        needs_login = await asyncio.wait_for(
            downloader.check_login_status(), timeout=timeout_seconds
        )
        if needs_login:
            raise GstSessionIdentityError("GST portal login needs attention.")
        cookies = await asyncio.wait_for(
            downloader.extract_cookies(), timeout=timeout_seconds
        )
        actual_gstin, business_name = await asyncio.wait_for(
            fetch_gstin_from_portal(cookies), timeout=timeout_seconds
        )
    except GstSessionIdentityError:
        raise
    except Exception as exc:
        raise GstSessionIdentityError(
            "The active GST portal registration could not be verified."
        ) from exc

    actual = normalize_gstin(actual_gstin)
    if not actual or actual != expected:
        raise GstSessionIdentityError(
            "The active GST portal registration does not match the selected client."
        )
    if generation != getattr(downloader, "_gst_identity_generation", 0) or bound_registration != str(getattr(downloader, "gstin", "") or "").strip().upper():
        raise GstSessionIdentityError("The selected GST client changed during verification. Start login again.")
    downloader._gst_identity_verified = True
    return VerifiedGstIdentity(actual, str(business_name or "").strip())
