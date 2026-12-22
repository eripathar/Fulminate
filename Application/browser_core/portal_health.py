from __future__ import annotations

"""
Shared GST portal page-health sentinels and recovery helpers.

Current integration coverage in v0.0.66:
- GST home / recovery navigations via ``safe_goto``
- generic menu navigation in ``browser_core/navigateto.py`` via
  ``detect_portal_failure`` checks plus ``safe_goto`` for GST-home redirects
- returns dashboard search in ``returns/_dashboard.py`` via ``safe_action``
- returns dashboard restore in ``returns/_dashboard_restore.py`` via
  ``ensure_portal_healthy``
- GSTR-1 VIEW and VIEW SUMMARY route-changing clicks via ``safe_action``
- GSTR-3B sysgen VIEW GSTR3B route-changing click via ``safe_action``
- GSTR-2B download-page transition health check via ``ensure_portal_healthy``
- orchestrator pre-dispatch guard before each return download attempt

Not fully wired yet:
- notices flow
- ledger flows
- profile flow
- every direct click/download path outside returns

This module is the central place for GST poison-page detection, but some
feature areas still need to adopt these helpers explicitly.
"""

import asyncio
import tempfile
from datetime import datetime
from pathlib import Path
from typing import Any, Awaitable, Callable, Optional

from loguru import logger

from Application.browser_core.popup import dismiss_portal_popups
from Application.browser_core.login_destination import is_gst_home_url


class GSTPortalRecoveryError(RuntimeError):
    """Raised when GST portal health recovery exhausts its retry budget."""


def _normalize_text(text: str) -> str:
    return " ".join(str(text or "").split()).strip().lower()


async def _settle_page(page: Any, *, wait_for: str = "networkidle", timeout_ms: int = 8000) -> None:
    used_fallback = False
    try:
        await page.wait_for_load_state(wait_for, timeout=timeout_ms)
    except Exception as primary_err:
        logger.debug(f"Portal settle {wait_for} fallback: {primary_err}")
        used_fallback = True
        try:
            await page.wait_for_load_state("domcontentloaded", timeout=max(2000, timeout_ms // 2))
        except Exception as fallback_err:
            logger.debug(f"Portal settle domcontentloaded fallback: {fallback_err}")
    await asyncio.sleep(0.35 if used_fallback else 0.1)


def _resolve_log_path(session: Any) -> Path:
    existing = getattr(session, "_portal_health_log_path", None)
    if existing:
        return Path(existing)

    from Application.storage_paths import logs_root
    base_dir = logs_root() / "portal"

    log_path = base_dir / f"gst_portal_health_{datetime.now().strftime('%Y%m%d_%H%M%S')}.log"
    try:
        setattr(session, "_portal_health_log_path", str(log_path))
    except Exception:
        pass
    return log_path


def _log_occurrence(session: Any, *, url: str, reason: str, attempt: int, label: str) -> None:
    try:
        log_path = _resolve_log_path(session)
        line = (
            f"{datetime.now().isoformat(timespec='seconds')} | "
            f"attempt={attempt} | label={label} | url={url} | reason={reason}\n"
        )
        log_path.parent.mkdir(parents=True, exist_ok=True)
        with log_path.open("a", encoding="utf-8") as handle:
            handle.write(line)
    except Exception as exc:
        logger.debug(f"Portal health occurrence log failed: {exc}")


async def detect_portal_failure(page: Any) -> Optional[str]:
    if not page:
        return "browser page missing"

    url = str(getattr(page, "url", "") or "")
    url_lower = url.lower()
    if "/services/error/system" in url_lower:
        return "gst system error page"
    if "/error" in url_lower:
        return "gst portal error route"

    try:
        body = await page.text_content("body")
    except Exception as exc:
        logger.debug(f"Portal health body read failed: {exc}")
        body = ""

    body_norm = _normalize_text(body)
    if (
        "the requested url was rejected" in body_norm
        and "please consult with your administrator" in body_norm
        and "support id" in body_norm
    ):
        return "gst portal URL rejected page"
    if "this site can't be reached" in body_norm and "err_connection_reset" in body_norm:
        return "browser connection reset error page"
    if "the connection was reset" in body_norm and "services.gst.gov.in/services/login" in url_lower:
        return "gst login connection reset page"
    if "unable to load template" in body_norm:
        return "angular template load failure"
    if "there seems to be an inadvertent problem while communicating with gst system" in body_norm:
        return "gst system communication error page"
    if "server is unable to fetch data from backend application" in body_norm and "gst system" in body_norm:
        return "gst backend communication error page"

    return None


async def hard_reset_portal(session: Any) -> None:
    page = getattr(session, "page", None)
    if not page:
        raise RuntimeError("Browser page not available for GST portal reset")

    gst_home_url = getattr(session, "gst_home_url", "https://www.gst.gov.in/")
    logger.warning(f"Hard-resetting GST portal via gst.gov.in home: {gst_home_url}")

    await page.goto(gst_home_url)
    await _settle_page(page, wait_for="networkidle", timeout_ms=12000)
    await asyncio.sleep(0.5)
    await page.reload()
    await _settle_page(page, wait_for="networkidle", timeout_ms=12000)

    try:
        await dismiss_portal_popups(page)
    except Exception as exc:
        logger.debug(f"Portal popup dismiss after reset failed: {exc}")


async def _recover_after_portal_failure(
    session: Any,
    *,
    reason: str,
    before_retry: Optional[Callable[[], Awaitable[None]]] = None,
) -> None:
    if before_retry is not None:
        try:
            logger.warning(f"Attempting scoped portal recovery before hard reset: {reason}")
            await before_retry()
            return
        except Exception as retry_exc:
            logger.warning(f"Scoped portal recovery failed; falling back to gst.gov.in hard reset: {retry_exc}")

    await hard_reset_portal(session)


async def _dismiss_portal_popup_before_action(
    session: Any,
    *,
    label: str,
    before_retry: Optional[Callable[[], Awaitable[None]]] = None,
) -> bool:
    page = getattr(session, "page", None)
    if not page:
        return False

    try:
        await _settle_page(page, wait_for="domcontentloaded", timeout_ms=2500)
        dismissed = await dismiss_portal_popups(page)
        if dismissed:
            logger.warning(f"Suppressed portal nuisance popup before {label}")
            return True
    except Exception as exc:
        logger.debug(f"Portal popup dismiss check failed for {label}: {exc}")

    try:
        for sel in (".cdk-overlay-container", ".modal.show", ".modal.in", "[role='dialog']", ".overlay", ".popup"):
            loc = page.locator(sel).first
            if await loc.count() > 0 and await loc.is_visible(timeout=250):
                logger.warning(f"Portal popup remains visible before {label}; triggering recovery")
                if before_retry is not None:
                    try:
                        await before_retry()
                        return True
                    except Exception as retry_exc:
                        logger.warning(f"Scoped recovery before {label} failed: {retry_exc}")
                await hard_reset_portal(session)
                return True
    except Exception:
        pass

    return False


async def ensure_portal_healthy(
    session: Any,
    *,
    label: str,
    retries: int = 2,
    before_retry: Optional[Callable[[], Awaitable[None]]] = None,
    settle_timeout_ms: int = 8000,
) -> bool:
    page = getattr(session, "page", None)
    if not page:
        raise RuntimeError("Browser page not available for portal health check")

    await _dismiss_portal_popup_before_action(session, label=f"health:{label}", before_retry=before_retry)

    attempt = 0
    while True:
        await _settle_page(page, wait_for="domcontentloaded", timeout_ms=min(settle_timeout_ms, 4000))
        reason = await detect_portal_failure(page)
        if not reason:
            await _dismiss_portal_popup_before_action(session, label=f"health:{label}", before_retry=before_retry)
            return True

        url = str(getattr(page, "url", "") or "")
        _log_occurrence(session, url=url, reason=reason, attempt=attempt + 1, label=label)
        logger.warning(f"Portal failure detected after {label}: {reason} @ {url}")

        if attempt >= retries:
            raise GSTPortalRecoveryError(
                f"GST portal repeatedly failed after {label} at {url} after {retries} hard resets"
            )

        attempt += 1
        await _recover_after_portal_failure(
            session,
            reason=reason,
            before_retry=before_retry,
        )


async def safe_goto(
    session: Any,
    url: str,
    *,
    retries: int = 2,
    wait_for: str = "networkidle",
    timeout_ms: int = 12000,
) -> Any:
    page = getattr(session, "page", None)
    if not page:
        raise RuntimeError("Browser page not available for navigation")

    await _dismiss_portal_popup_before_action(session, label=f"goto:{url}")

    dom_home = is_gst_home_url(url) and wait_for == "domcontentloaded"
    attempt = 0
    while True:
        try:
            if dom_home:
                response = await page.goto(url, wait_until="domcontentloaded")
            else:
                response = await page.goto(url)
            await _settle_page(page, wait_for=wait_for, timeout_ms=timeout_ms)
            reason = await detect_portal_failure(page)
        except Exception as exc:
            # Navigation itself raised — treat it as a portal failure
            reason = f"goto raised {type(exc).__name__}: {exc}"
            response = None

        if not reason:
            try:
                await dismiss_portal_popups(page)
            except Exception:
                pass
            await _dismiss_portal_popup_before_action(session, label=f"goto:{url}")
            # Home DOM readiness is not a health guarantee. Check again after
            # popup work, which can overlap deferred page/error rendering.
            reason = await detect_portal_failure(page) if dom_home else None
            if not reason:
                return response

        current_url = str(getattr(page, "url", "") or url or "")
        _log_occurrence(session, url=current_url, reason=reason, attempt=attempt + 1, label=f"goto:{url}")
        logger.warning(f"Portal failure detected after goto({url}): {reason}")

        if attempt >= retries:
            raise GSTPortalRecoveryError(
                f"GST portal repeatedly failed to load after goto({url}) at {current_url} after {retries} hard resets"
            )

        attempt += 1
        await hard_reset_portal(session)


async def safe_action(
    session: Any,
    action: Callable[[], Awaitable[Any]],
    *,
    label: str,
    retries: int = 2,
    settle_timeout_ms: int = 8000,
    before_retry: Optional[Callable[[], Awaitable[None]]] = None,
) -> Any:
    page = getattr(session, "page", None)
    if not page:
        raise RuntimeError("Browser page not available for GST action")

    await _dismiss_portal_popup_before_action(session, label=label, before_retry=before_retry)

    attempt = 0
    while True:
        try:
            result = await action()
            await _settle_page(page, wait_for="networkidle", timeout_ms=settle_timeout_ms)
            reason = await detect_portal_failure(page)
        except Exception as exc:
            # Action itself raised — treat it as a portal failure
            reason = f"action raised {type(exc).__name__}: {exc}"
            result = None

        if not reason:
            try:
                await dismiss_portal_popups(page)
            except Exception:
                pass
            await _dismiss_portal_popup_before_action(session, label=label, before_retry=before_retry)
            return result

        url = str(getattr(page, "url", "") or "")
        _log_occurrence(session, url=url, reason=reason, attempt=attempt + 1, label=label)
        logger.warning(f"Portal failure detected after {label}: {reason} @ {url}")

        if attempt >= retries:
            raise GSTPortalRecoveryError(
                f"GST portal repeatedly failed after {label} at {url} after {retries} hard resets"
            )

        attempt += 1
        await _recover_after_portal_failure(
            session,
            reason=reason,
            before_retry=before_retry,
        )
