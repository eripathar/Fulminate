"""
GST Portal Page Navigation Module

This module provides generic navigation functionality for GST portal pages
using the navigation registry. It handles:
- Robust multi-attempt clicking with retries
- Already-on-page detection
- Access denied error recovery
- Auto-login before navigation
- Two-step navigation pattern enforcement

Usage from GSTDownloader:
    from Application.browser_core.navigateto import NavigationHelper
    
    nav_helper = NavigationHelper(downloader)
    success, message = await nav_helper.navigate_to_page("returns_dashboard")
    
    # Or with auto-login:
    success, message = await nav_helper.navigate_with_auto_login("ecl")
"""

from __future__ import annotations

import asyncio
from typing import Tuple, Optional, Any

from Application.browser_core.gst_session_identity import set_gst_page
from Application.browser_core.login import ensure_portal_login
from loguru import logger

from Application.navigation_registry import (
    get_page_definition,
    PageDefinition,
    NavigationStep,
)
from Application.browser_core.login import handle_access_denied_error
from Application.browser_core.login_destination import select_gst_page
from Application.browser_core.popup import dismiss_portal_popups
from Application.browser_core.portal_health import detect_portal_failure, safe_goto
from playwright.async_api import Page


class NavigationHelper:
    """Helper class for navigating GST portal pages"""
    
    def __init__(self, downloader: Any):
        """
        Initialize navigation helper
        
        Args:
            downloader: GSTDownloader instance with active browser session
        """
        self.downloader = downloader
        self.page: Optional["Page"] = None
        self._recovery_attempts: int = 0
        self._max_recovery_attempts: int = 2

    @staticmethod
    def _is_access_denied_url(url: str) -> bool:
        u = (url or "").lower()
        return "accessdenied" in u or "forbidden" in u or "/error" in u

    def _ensure_active_page(self) -> bool:
        """Rebind navigation only to an eligible page in the GST context."""
        session = getattr(self.downloader, "_session", None)
        active = select_gst_page(
            getattr(self.downloader, "page", None), getattr(self.downloader, "context", None),
            allow_rebind=not getattr(session, "_page_is_borrowed", False),
        )
        if active is None:
            return False
        set_gst_page(self.downloader, active)
        self.page = active
        if session is not None:
            session.page = active
        return True

    async def _recover_portal_failure(self, reason: str, *, page_id: Optional[str] = None) -> bool:
        current_url = str(getattr(self.page, "url", "") or "").lower()
        if page_id == "returns_dashboard" or "return.gst.gov.in" in current_url:
            returns_url = "https://return.gst.gov.in/returns/auth/dashboard"
            logger.warning(f"Handling returns portal failure with direct returns recovery: {reason}")
            try:
                await self.page.goto(returns_url)
                try:
                    await self.page.wait_for_load_state("domcontentloaded", timeout=6000)
                except Exception as settle_err:
                    logger.debug(f"Returns recovery domcontentloaded settle fallback: {settle_err}")
                if not await detect_portal_failure(self.page):
                    try:
                        await dismiss_portal_popups(self.page)
                    except Exception:
                        pass
                    if not await self.downloader.check_login_status():
                        logger.info("Returns portal recovery succeeded without gst.gov.in bounce")
                        return True
                    logger.warning("Returns recovery landed on a login-required page")
            except Exception as exc:
                logger.warning(f"Direct returns recovery failed, falling back to homepage recovery: {exc}")

        logger.warning(f"Handling GST portal failure with controlled homepage recovery: {reason}")
        return await self._handle_access_denied()

    async def _current_returns_dashboard_ready(self) -> bool:
        """Return True when the current page is already a usable returns dashboard."""
        if not self.page:
            return False

        current_url = (self.page.url or "").lower()
        if "return.gst.gov.in" not in current_url or "dashboard" not in current_url:
            return False

        portal_reason = await detect_portal_failure(self.page)
        if portal_reason:
            logger.warning(f"Current returns dashboard is unhealthy: {portal_reason}")
            return False

        control_selectors = (
            'select[name="fin"]',
            'select[name="quarter"]',
            'select[name="mon"]',
            'button:has-text("Search")',
            'button[type="submit"]',
        )
        for selector in control_selectors:
            try:
                locator = self.page.locator(selector).first
                if await locator.count() > 0:
                    logger.info(f"Returns dashboard already ready via selector: {selector}")
                    return True
            except Exception:
                continue

        try:
            from Application.returns._dashboard_restore import returns_dashboard_has_loaded_cards

            if await returns_dashboard_has_loaded_cards(self.downloader):
                logger.info("Returns dashboard already ready via loaded return cards")
                return True
        except Exception as exc:
            logger.debug(f"Loaded-card check skipped while validating dashboard readiness: {exc}")

        return False
    
    async def navigate_to_page(self, page_id: str, force_full: bool = False, _restarts: int = 0) -> Tuple[bool, str]:
        """
        Navigate to a specific GST portal page using registry definition
        
        Args:
            page_id: Page identifier from navigation registry (e.g., 'returns_dashboard', 'ecl')
            force_full: If True, perform full navigation even if already on target page
        
        Returns:
            Tuple of (success: bool, message: str)
            - success: True if navigation succeeded, False otherwise
            - message: Human-readable status message
        
        Raises:
            RuntimeError: If browser not started or page definition not found
        """
        # Ensure browser is running
        if not self.downloader or not self._ensure_active_page():
            return False, "No GST tab available. Reconnect to GST and retry."
        
        self.page = self.downloader.page
        
        # Get page definition
        page_def = get_page_definition(page_id)
        if not page_def:
            return False, f"Unknown page: {page_id}"
        
        # Check if page is implemented
        if not page_def.implemented:
            return False, (
                f"Navigation to '{page_def.display_name}' is not yet implemented. "
                f"Run a guided MCP session to discover the navigation path, "
                f"then update navigation_registry.py with the steps."
            )
        
        logger.info(f"🧭 Navigating to {page_def.display_name}...")
        if not _restarts: self._recovery_attempts = 0
        
        try:
            # Check if already on target page (unless force_full)
            if not force_full and await self._is_on_target_page(page_def):
                logger.info(f"Already on {page_def.display_name}")
                return True, f"Already on {page_def.display_name}"
            
            # Check for recoverable GST portal failures before starting
            current_url = self.page.url
            portal_reason = await detect_portal_failure(self.page)
            if not portal_reason and self._is_access_denied_url(current_url):
                portal_reason = "access denied URL"
            if portal_reason:
                logger.warning(f"Portal failure detected before navigation: {portal_reason}")
                is_logged_in = await self._recover_portal_failure(portal_reason) if _restarts < self._max_recovery_attempts else False
                if not is_logged_in:
                    return False, "Portal recovery limit reached" if _restarts >= self._max_recovery_attempts else "Logged out for good"
                return await self.navigate_to_page(page_id, force_full=True, _restarts=_restarts + 1)

            if page_id == "returns_dashboard" and await self._current_returns_dashboard_ready():
                logger.info("Current Returns Dashboard is already usable; skipping forced homepage navigation")
                return True, f"Already on usable {page_def.display_name}"
            
            # Before running navbar-based steps, ensure we are on www.gst.gov.in
            # where the Services dropdown exists. From subdomains like
            # return.gst.gov.in the navbar is absent and all click steps would fail.
            _pre_url = self.page.url
            _gst_home = getattr(self.downloader, "gst_home_url", "https://www.gst.gov.in")
            if "www.gst.gov.in" not in _pre_url:
                logger.info(
                    f"Pre-step: current URL is '{_pre_url}' — navigating to GST home "
                    f"so the Services navbar is present before clicking steps..."
                )
                try:
                    await safe_goto(
                        self.downloader,
                        _gst_home,
                        wait_for="domcontentloaded",
                        timeout_ms=3000,
                    )
                except Exception as _pre_nav_err:
                    logger.warning(f"Pre-step goto gst home failed (continuing): {_pre_nav_err}")

            # Execute navigation steps
            for i, step in enumerate(page_def.navigation_steps, 1):
                logger.info(f"Step {i}/{len(page_def.navigation_steps)}: {step.description}")
                
                success, error_msg = await self._execute_step(step)
                if not success:
                    if self.page.is_closed():
                        return False, "The GST tab closed. Reconnect to GST and retry."
                    portal_reason = await detect_portal_failure(self.page)
                    if not portal_reason and self._is_access_denied_url(self.page.url):
                        portal_reason = "access denied URL"
                    if portal_reason:
                        logger.warning(f"Portal failure detected after failed navigation step: {portal_reason}")
                        is_logged_in = await self._recover_portal_failure(portal_reason, page_id=page_id) if _restarts < self._max_recovery_attempts else False
                        if not is_logged_in:
                            return False, "Portal recovery limit reached" if _restarts >= self._max_recovery_attempts else "Logged out for good"
                        return await self.navigate_to_page(page_id, force_full=True, _restarts=_restarts + 1)
                    logger.error(f"Navigation step failed: {error_msg}")
                    return False, f"Navigation failed at step {i}: {error_msg}"

                # Enforce portal health continuously during flow.
                portal_reason = await detect_portal_failure(self.page)
                if not portal_reason and self._is_access_denied_url(self.page.url):
                    portal_reason = "access denied URL"
                if portal_reason:
                    logger.warning(f"Portal failure detected during navigation flow: {portal_reason}")
                    is_logged_in = await self._recover_portal_failure(portal_reason, page_id=page_id) if _restarts < self._max_recovery_attempts else False
                    if not is_logged_in:
                        return False, "Portal recovery limit reached" if _restarts >= self._max_recovery_attempts else "Logged out for good"
                    return await self.navigate_to_page(page_id, force_full=True, _restarts=_restarts + 1)
            
            # Final verification
            if await self._is_on_target_page(page_def):
                logger.info(f"✅ Successfully navigated to {page_def.display_name}")
                return True, f"Successfully navigated to {page_def.display_name}"
            else:
                logger.warning(f"Navigation completed but URL doesn't match expected pattern")
                return False, f"Navigation uncertain - please check if on correct page"
        
        except Exception as e:
            logger.error(f"Navigation error: {e}")
            return False, f"Navigation error: {str(e)}"
    
    async def navigate_with_auto_login(self, page_id: str) -> Tuple[bool, str]:
        """
        Navigate to page with automatic login if needed
        
        This method checks login status and performs login if necessary
        before navigating to the target page.
        
        Args:
            page_id: Page identifier from navigation registry
        
        Returns:
            Tuple of (success: bool, message: str)
        """
        page_def = get_page_definition(page_id)
        if not page_def:
            return False, f"Unknown page: {page_id}"
        
        # Check if browser is running
        if not self.downloader:
            return False, "Downloader not initialized"
        
        # Check if browser session exists
        if not self.downloader.page:
            logger.info("Browser not started, starting browser for navigation...")
            try:
                await self.downloader.start()
                logger.info("Browser started, navigating to GST portal...")
                await self.downloader.navigate_to_gst_portal()
            except Exception as e:
                return False, f"Failed to start browser: {str(e)}"
        
        # If page is on about:blank or similar, navigate to GST portal first
        if self.downloader.page:
            current_url = self.downloader.page.url.lower()
            if current_url in ("about:blank", "", "data:,") or "about:" in current_url:
                logger.info("Browser on blank page, navigating to GST portal...")
                try:
                    await self.downloader.navigate_to_gst_portal()
                except Exception as e:
                    logger.warning(f"Could not navigate to GST portal: {e}")
        
        # Check login status
        try:
            performed_login = await ensure_portal_login(self.downloader)
            if performed_login:
                logger.info("Login successful")
        
        except Exception as e:
            logger.warning(f"Could not check login status: {e}")
            # Continue anyway, navigation will handle access denied if needed
        
        # Now navigate to the target page
        return await self.navigate_to_page(page_id)
    
    async def _is_on_target_page(self, page_def: PageDefinition) -> bool:
        """Check if currently on the target page based on URL fragments"""
        if not self.page:
            return False
        
        current_url = self.page.url.lower()
        
        # Check if any of the expected URL fragments are present
        for fragment in page_def.url_fragments:
            if fragment.lower() in current_url:
                return True
        
        return False
    
    async def _execute_step(self, step: NavigationStep) -> Tuple[bool, str]:
        """
        Execute a single navigation step
        
        Returns:
            Tuple of (success: bool, error_message: str)
        """
        if not self.page:
            return False, "Browser page not available"
        
        try:
            if step.action == "verify_url":
                # Just verify URL fragment
                if step.url_fragment:
                    current_url = self.page.url.lower()
                    # Support multiple alternatives in a single step (e.g. host migration)
                    # using pipe-delimited fragments: "a.example|b.example".
                    fragments = [f.strip().lower() for f in str(step.url_fragment).split("|") if f.strip()]
                    if any(fragment in current_url for fragment in fragments):
                        return True, ""
                    else:
                        return False, f"URL doesn't contain expected fragment: {step.url_fragment}"
                return True, ""
            
            elif step.action == "wait":
                # Simple wait
                await asyncio.sleep(step.wait_after_ms / 1000.0)
                return True, ""
            
            elif step.action in ("click_dropdown", "click_link", "click_button"):
                # Clear obstructive popups before attempting the click.
                await dismiss_portal_popups(self.page)

                # Find and click element
                success = await self._robust_click(step)
                if not success:
                    return False, f"Could not find or click element: {step.description}"
                
                # Wait after action
                if step.wait_after_ms > 0:
                    await asyncio.sleep(step.wait_after_ms / 1000.0)
                
                # Wait for networkidle if requested
                if step.wait_for_networkidle:
                    try:
                        await self.page.wait_for_load_state("networkidle", timeout=step.timeout_ms)
                    except Exception as e:
                        logger.debug(f"Networkidle wait timed out, falling back to domcontentloaded: {e}")
                        # Angular SPA: fall back to domcontentloaded + brief settle
                        await self.page.wait_for_load_state("domcontentloaded")
                        await asyncio.sleep(0.8)

                # For dropdown-open actions, avoid immediate post-click popup handling,
                # which can close the opened menu before the next step executes.
                if step.action != "click_dropdown":
                    await dismiss_portal_popups(self.page)
                
                return True, ""
            
            else:
                return False, f"Unknown action type: {step.action}"
        
        except Exception as e:
            return False, f"Step execution error: {str(e)}"
    
    async def _robust_click(self, step: NavigationStep) -> bool:
        """
        Robust clicking with multiple selector attempts and retries
        
        Tries in order:
        1. Role-based selector (most robust)
        2. CSS selectors
        3. Text match fallback
        
        Returns:
            True if click succeeded, False otherwise
        """
        if not self.page:
            return False
        
        max_attempts = step.max_attempts
        retry_interval = step.retry_interval_ms / 1000.0
        
        for attempt in range(max_attempts):
            if self.page.is_closed():
                return False
            try:
                # Try role-based selector first (preferred)
                if step.role and step.role_name:
                    try:
                        locator = self.page.get_by_role(
                            step.role,
                            name=step.role_name,
                            exact=step.role_exact
                        )
                        # Click directly - Playwright waits for element to be ready
                        await locator.first.click(timeout=step.timeout_ms)
                        logger.debug(f"Clicked using role: {step.role}[{step.role_name}]")
                        return True
                    except Exception as e:
                        logger.debug(f"Role selector failed: {e}")
                
                # Try CSS selectors
                for selector in step.css_selectors:
                    css_candidates = [selector]
                    if ":visible" not in selector:
                        css_candidates.insert(0, f"{selector}:visible")

                    for css in css_candidates:
                        try:
                            locator = self.page.locator(css)
                            # Click directly - Playwright waits for element to be ready
                            await locator.first.click(timeout=step.timeout_ms)
                            logger.debug(f"Clicked using CSS: {css}")
                            return True
                        except Exception as e:
                            logger.debug(f"CSS selector {css} failed: {e}")
                            # Fallback: perform a JS click on the first visible match;
                            # if none is visible, click the first matched element.
                            try:
                                js_selector = css.replace(":visible", "")
                                # querySelectorAll doesn't support Playwright pseudo-classes.
                                if ":has-text(" in js_selector:
                                    continue
                                js_clicked = await self.page.evaluate(
                                    """
                                    (sel) => {
                                      const nodes = Array.from(document.querySelectorAll(sel));
                                      if (!nodes.length) return false;
                                      const visible = nodes.find((el) => {
                                        const style = window.getComputedStyle(el);
                                        const rect = el.getBoundingClientRect();
                                        return style.visibility !== 'hidden' &&
                                               style.display !== 'none' &&
                                               rect.width > 0 &&
                                               rect.height > 0;
                                      });
                                      const target = visible || nodes[0];
                                      if (!target) return false;
                                      target.dispatchEvent(new MouseEvent('click', { bubbles: true, cancelable: true }));
                                      return true;
                                    }
                                    """,
                                    js_selector,
                                )
                                if js_clicked:
                                    logger.debug(f"Clicked using JS CSS fallback: {js_selector}")
                                    return True
                            except Exception as js_exc:
                                logger.debug(f"JS CSS fallback {js_selector} failed: {js_exc}")
                
                # Try text match fallback
                if step.text_match:
                    try:
                        await self.page.click(f'text="{step.text_match}"', timeout=step.timeout_ms)
                        logger.debug(f"Clicked using text: {step.text_match}")
                        return True
                    except Exception as e:
                        logger.debug(f"Text match failed: {e}")
                
                # If this wasn't the last attempt, wait before retry
                if attempt < max_attempts - 1:
                    logger.debug(f"Attempt {attempt + 1}/{max_attempts} failed, retrying in {retry_interval}s...")
                    await asyncio.sleep(retry_interval)
            
            except Exception as e:
                logger.debug(f"Click attempt {attempt + 1} error: {e}")
                if attempt < max_attempts - 1:
                    await asyncio.sleep(retry_interval)
        
        # All attempts failed
        logger.error(f"Could not click after {max_attempts} attempts: {step.description}")
        return False
    
    async def _handle_access_denied(self) -> bool:
        """
        Handle access denied error by navigating to GST homepage
        
        Returns:
            True if recovery succeeded and user is logged in, False otherwise
        """
        if not self.page:
            return False

        logger.warning("Handling access denied with controlled GST homepage recovery...")

        try:
            while self._recovery_attempts < self._max_recovery_attempts:
                self._recovery_attempts += 1
                logger.warning(
                    f"Recovery attempt {self._recovery_attempts}/{self._max_recovery_attempts}: navigate to gst.gov.in"
                )

                new_page, login_needed = await handle_access_denied_error(
                    self.downloader.context,
                    self.downloader.page,
                    self.downloader.gst_home_url,
                )
                set_gst_page(self.downloader, new_page)
                if getattr(self.downloader, "_session", None) is not None:
                    self.downloader._session.page = new_page
                self.page = new_page

                if not login_needed:
                    logger.info("Access denied recovery: still logged in")
                    return True

                logger.warning("Access denied recovery check: login is missing")

            logger.error("Logged out for good")
            return False

        except Exception as e:
            logger.error(f"Access denied recovery failed: {e}")
            return False


# Convenience function for standalone usage
async def navigate_to_page(
    downloader: Any,
    page_id: str,
    auto_login: bool = True,
    force_full: bool = False
) -> Tuple[bool, str]:
    """
    Convenience function to navigate to a page
    
    Args:
        downloader: GSTDownloader instance
        page_id: Page identifier from registry
        auto_login: Whether to automatically login if needed
        force_full: Whether to force full navigation even if already on page
    
    Returns:
        Tuple of (success: bool, message: str)
    """
    helper = NavigationHelper(downloader)
    
    if auto_login:
        return await helper.navigate_with_auto_login(page_id)
    else:
        return await helper.navigate_to_page(page_id, force_full=force_full)
