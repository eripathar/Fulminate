from __future__ import annotations

import asyncio
from typing import Callable, Literal, Optional
from urllib.parse import urlsplit

from playwright.async_api import Page

PASSWORD_EXPIRED_MESSAGE = "Password Expired. Reset password and update it."
PASSWORD_EXPIRED_URL_TOKEN = "/services/auth/changepassword"
LOGIN_RESPONSE_TIMEOUT_SECONDS = 8.0
LOGIN_PROBE_TIMEOUT_SECONDS = 1.5
LOGIN_POLL_INTERVAL_SECONDS = 0.15
LoginPageState = Literal["pending", "authenticated", "wrong_password", "password_expired", "invalid_captcha", "rejected", "browser_closed"]

# Return only state flags; portal text and account identifiers stay in the browser.
_LOGIN_STATE_SCRIPT = r"""() => {
    const visible = e => e.checkVisibility
        ? e.checkVisibility({checkOpacity: true, checkVisibilityCSS: true})
        : !!e.getClientRects().length && getComputedStyle(e).visibility !== 'hidden';
    const text = (document.body?.innerText || '').toLowerCase();
    const controls = [...document.querySelectorAll('a,button,h1,h2,h3,h4,h5,h6')].filter(visible);
    return {
        ready: !!text.trim(),
        form: [...document.querySelectorAll('#username,input[name="user_name"],input[type="password"]')].some(visible),
        shell: controls.some(e => /^(dashboard|logout|log out)$/i.test(e.innerText.trim()) ||
            (/^H[1-6]$/.test(e.tagName) && /^welcome\b/i.test(e.innerText.trim()))),
        wrong: /invalid username or password/.test(text),
        expired: /password (has been expired|has expired|expired)/.test(text),
        captcha: /enter valid letters shown|invalid captcha|incorrect captcha|captcha[^.\n]{0,45}(incorrect|invalid)/.test(text)
    };
}"""


async def get_login_page_state(page: Optional[Page], *, observe_captcha: Callable[[bool], None] | None = None) -> LoginPageState:
    """Require a healthy, visible authenticated shell as well as a trusted route."""
    from Application.browser_core.login_destination import trusted_login_destination
    from Application.browser_core.portal_health import detect_portal_failure

    if page is None or page.is_closed():
        return "browser_closed"
    url = page.url
    authenticated_route = looks_authenticated_url(url)
    if not authenticated_route and not trusted_login_destination(page):
        return "password_expired" if is_password_expired_url(url) else "pending"
    try:
        flags = await asyncio.wait_for(page.evaluate(_LOGIN_STATE_SCRIPT), LOGIN_PROBE_TIMEOUT_SECONDS)
        if observe_captcha is not None:
            observe_captcha(bool(flags["captcha"]))
        if flags["expired"]:
            return "password_expired"
        if flags["wrong"]:
            return "wrong_password"
        if await asyncio.wait_for(detect_portal_failure(page), LOGIN_PROBE_TIMEOUT_SECONDS):
            return "rejected"
        if flags["captcha"]:
            return "invalid_captcha"
        if authenticated_route and page.url == url and flags["ready"] and flags["shell"] and not flags["form"]:
            return "authenticated"
    except Exception:
        # A redirect, detached document, or incomplete probe cannot establish login.
        pass
    return "pending"


async def is_authenticated_page(page: Optional[Page]) -> bool:
    return await get_login_page_state(page) == "authenticated"


async def wait_for_login_result(
    page: Optional[Page],
    *,
    timeout_seconds: float = LOGIN_RESPONSE_TIMEOUT_SECONDS,
    submission_pending: Callable[[], bool] | None = None,
    previous_result: LoginPageState | None = None,
) -> LoginPageState:
    """Wait for an explicit outcome; never mistake a slow request for a retry."""
    from Application.browser_core.auth_conditions import PASSWORD_EXPIRED_USER_MESSAGE, PortalAuthCondition, PortalAuthRequiredError
    from Application.browser_core.login_common import GSTAutomationRejectedError, WrongPasswordError

    loop = asyncio.get_running_loop()
    deadline = loop.time() + timeout_seconds
    captcha_cleared = previous_result != "invalid_captcha"

    def observe_captcha(has_error: bool) -> None:
        nonlocal captcha_cleared
        if not has_error:
            captcha_cleared = True

    while loop.time() < deadline:
        remaining = deadline - loop.time()
        if page is None or page.is_closed():
            raise RuntimeError("Portal browser is closed.")
        try:
            state = await asyncio.wait_for(get_login_page_state(page, observe_captcha=observe_captcha), timeout=remaining)
        except asyncio.TimeoutError:
            return "pending"
        if submission_pending is None or not submission_pending():
            if state == "password_expired":
                raise PortalAuthRequiredError(PortalAuthCondition.PASSWORD_EXPIRED, PASSWORD_EXPIRED_USER_MESSAGE)
            if state == "wrong_password":
                raise WrongPasswordError("Invalid Username or Password. Please update the password and try again.")
            if state == "rejected":
                raise GSTAutomationRejectedError("GST rejected the login page. Please retry.", portal_rejected=True)
            if state == "authenticated" or (state == "invalid_captcha" and captcha_cleared):
                return state
        await asyncio.sleep(min(LOGIN_POLL_INTERVAL_SECONDS, max(0.0, deadline - loop.time())))
    return "pending"


async def check_wrong_password(page: Page) -> bool:
    try:
        body = await page.text_content("body", timeout=2000)
        if body and "invalid username or password" in body.lower():
            return True
    except Exception:
        pass
    return False


def is_password_expired_url(url: str) -> bool:
    return PASSWORD_EXPIRED_URL_TOKEN in str(url or "").lower()


async def is_password_expired_page(page: Optional[Page]) -> bool:
    if not page:
        return False

    try:
        if str(page.url or "") in {"", "about:blank"}:
            return False
        if is_password_expired_url(page.url):
            return True
    except Exception:
        return False

    try:
        body = await page.text_content("body", timeout=2000)
    except Exception:
        body = None

    body_lower = str(body or "").lower()
    return "password" in body_lower and (
        "password has been expired" in body_lower
        or "password has expired" in body_lower
        or "password expired" in body_lower
    )


def looks_authenticated_url(url: str) -> bool:
    try:
        target = urlsplit(str(url or ""))
        prefix = {"services.gst.gov.in": ("/services/auth/",),
                  "return.gst.gov.in": ("/returns/auth/", "/returns2/auth/"),
                  "payment.gst.gov.in": ("/payment/auth/",)}.get(target.hostname)
        return bool(prefix and target.scheme == "https" and target.port in (None, 443)
                    and not target.username and not target.password
                    and target.path.startswith(prefix) and "login" not in target.path.lower()
                    and not is_password_expired_url(target.path))
    except ValueError:
        return False
