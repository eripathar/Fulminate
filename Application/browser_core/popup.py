from __future__ import annotations

import asyncio
import re
from typing import Optional

from loguru import logger
from playwright.async_api import Page


_PORTAL_NUISANCE_ACTION_TEXTS = (
    "Remind me later",
    "Not now",
    "No Thanks",
    "Skip",
)

_PORTAL_GENERIC_CLOSE_TEXTS = (
    "Close",
    "Cancel",
)

_GENERIC_CLOSE_ALLOWED_MARKERS = (
    "advisory",
    "important update",
    "news and updates",
    "remind me later",
    "what's new",
)

_PORTAL_SAFE_GEOCODE_MARKERS = (
    "geocode",
    "existing business addresses",
    "continue to update the geocoded addresses",
)

_DISMISSAL_BLOCKER_PATTERNS = (
    "otp",
    "one time password",
    "one-time password",
    "please enter otp",
    "validate otp",
    "verification",
)

# Only look for dismiss buttons inside known overlay/modal containers so we
# don't accidentally scroll-to-and-click regular page buttons with the same label.
_OVERLAY_SELECTORS = (
    "#lbnrPopup.lbnr-popup.is-open",
    ".cdk-overlay-container",
    ".modal.show",
    ".modal.in",
    "[role='dialog']",
    ".overlay",
    ".popup",
)

_GST_UPDATES_POPUP_ID = "lbnrPopup"
_GST_UPDATES_POPUP_CLASS = "lbnr-popup"
_GST_UPDATES_CLOSE_SELECTOR = "#lbnrPopupClose.lbnr-popup-close"
POPUP_METADATA_TIMEOUT_MS = 300


def _normalize_overlay_text(text: str) -> str:
    return re.sub(r"\s+", " ", str(text or "")).strip().lower()


def _overlay_requires_user_input(text: str) -> bool:
    normalized = _normalize_overlay_text(text)
    return any(pattern in normalized for pattern in _DISMISSAL_BLOCKER_PATTERNS)


def _dismiss_texts_for_overlay(text: str) -> tuple[str, ...]:
    """Return globally safe dismiss actions for the visible portal overlay."""
    if _overlay_requires_user_input(text):
        return ()

    normalized = _normalize_overlay_text(text)
    if "collecting metadata" in normalized and "principal place of business" in normalized:
        return ("NO-REMIND ME LATER", "Remind me later")
    if any(marker in normalized for marker in _PORTAL_SAFE_GEOCODE_MARKERS):
        return ("Continue",)

    texts = list(_PORTAL_NUISANCE_ACTION_TEXTS)
    if any(marker in normalized for marker in _GENERIC_CLOSE_ALLOWED_MARKERS):
        texts.extend(_PORTAL_GENERIC_CLOSE_TEXTS)
    return tuple(texts)


def _is_gst_updates_popup(element_id: str | None, class_name: str | None) -> bool:
    """Recognize GST's image-only home-page updates popup by its stable markup."""
    return (
        element_id == _GST_UPDATES_POPUP_ID
        and _GST_UPDATES_POPUP_CLASS in (class_name or "").split()
    )


async def dismiss_portal_popups(page: Optional[Page], *, max_rounds: int = 2) -> bool:
    """Best-effort dismissal for known nuisance overlays.

    Generic CLOSE/CANCEL buttons are intentionally not treated as safe by
    default because GST OTP/security dialogs use the same labels.
    """
    if not page:
        return False

    # First check if any overlay container is even visible on the page.
    overlay = None
    for sel in _OVERLAY_SELECTORS:
        try:
            loc = page.locator(sel).first
            if await loc.count() > 0 and await loc.is_visible(timeout=300):
                overlay = loc
                break
        except Exception:
            continue

    if overlay is None:
        # No overlay/modal/dialog visible - nothing to dismiss.
        return False

    try:
        overlay_id = await overlay.get_attribute("id", timeout=POPUP_METADATA_TIMEOUT_MS)
        overlay_class = await overlay.get_attribute("class", timeout=POPUP_METADATA_TIMEOUT_MS)
    except Exception:
        # Another navigation hook may already have dismissed this overlay.
        return False
    if _is_gst_updates_popup(overlay_id, overlay_class):
        close_button = overlay.locator(_GST_UPDATES_CLOSE_SELECTOR).first
        try:
            if await close_button.count() and await close_button.is_visible(timeout=400):
                await close_button.click(timeout=2000)
                await asyncio.sleep(0.35)
                logger.info("Dismissed GST home-page updates popup")
                return True
        except Exception:
            pass

    try:
        overlay_text = await overlay.text_content(timeout=500) or ""
    except Exception:
        overlay_text = ""

    popup_texts = _dismiss_texts_for_overlay(overlay_text)
    if not popup_texts:
        if _overlay_requires_user_input(overlay_text):
            logger.info("Portal popup auto-dismiss skipped for user-input/security dialog")
        return False

    dismissed_any = False
    for _ in range(max(1, int(max_rounds))):
        clicked = False
        for text in popup_texts:
            # Scope searches inside the overlay container only.
            locators = [
                overlay.get_by_role("button", name=re.compile(rf"^{re.escape(text)}$", re.IGNORECASE)).first,
                overlay.get_by_role("link", name=re.compile(rf"^{re.escape(text)}$", re.IGNORECASE)).first,
                overlay.locator(f'button:has-text("{text}"), a:has-text("{text}"), span:has-text("{text}")').first,
            ]
            for locator in locators:
                try:
                    if await locator.count() <= 0:
                        continue
                    if not await locator.is_visible(timeout=400):
                        continue
                    await locator.click(timeout=2000)
                    await asyncio.sleep(0.35)
                    logger.info(f"Dismissed portal popup using '{text}'")
                    dismissed_any = True
                    clicked = True
                    break
                except Exception:
                    continue
            if clicked:
                break
        if not clicked:
            break
    return dismissed_any


def install_portal_popup_hooks(page: Optional[Page], schedule_fn) -> None:
    if not page:
        return
    try:
        page.on("load", lambda *_, pg=page: schedule_fn(pg))
    except Exception:
        pass
    try:
        page.on("domcontentloaded", lambda *_, pg=page: schedule_fn(pg))
    except Exception:
        pass
    schedule_fn(page)
