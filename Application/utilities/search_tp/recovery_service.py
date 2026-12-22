from __future__ import annotations

import threading

from playwright.sync_api import sync_playwright

from Application.business_rules.gstin_validation import normalize_pan, validate_pan

from Application.modules.registry import get_module_registry
from Application.browser_core.gst_engine import launch_sync_gst_browser
from .pan_portal import PanSearchPortal
from .recovery_models import PanRegistrationMatch

_PAN_CACHE: dict[str, tuple[PanRegistrationMatch, ...]] = {}
_PAN_CACHE_LOCK = threading.Lock()


def search_registrations_by_pan(
    pan: str,
    *,
    headless: bool = True,
    browser_choice: str = "pw",
    max_attempts: int = 5,
    cancel_event: threading.Event | None = None,
) -> list[PanRegistrationMatch]:
    normalized = normalize_pan(pan)
    if not validate_pan(normalized).is_valid:
        raise ValueError("A structurally valid PAN is required")
    with _PAN_CACHE_LOCK:
        cached = _PAN_CACHE.get(normalized)
    if cached is not None:
        return list(cached)

    registry = get_module_registry()
    module = registry.load_interaction("captcha-interaction")
    events = registry.load_interaction("captcha-events")
    interaction = module.create_search_interaction() if module else None
    observer = events.create_search_observer() if events else None
    with sync_playwright() as playwright:
        browser_headless = False if interaction is None or not interaction.automatic else headless
        browser_handle = launch_sync_gst_browser(
            playwright, browser_choice=browser_choice, headless=browser_headless, args=[]
        )
        browser = getattr(browser_handle, "browser", browser_handle)
        context = browser.new_context()
        try:
            matches = PanSearchPortal(context.new_page(), interaction, observer=observer).search(
                normalized,
                max_attempts=max_attempts,
                cancel_event=cancel_event,
            )
        finally:
            context.close()
            browser_handle.close()
    with _PAN_CACHE_LOCK:
        _PAN_CACHE[normalized] = tuple(matches)
    return matches
