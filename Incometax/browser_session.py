from __future__ import annotations

import asyncio
import json
import os
from pathlib import Path
import socket
import subprocess
import tempfile
from dataclasses import dataclass
from uuid import uuid4

from playwright.async_api import Browser, BrowserContext, Page, Playwright, async_playwright

@dataclass
class PendingIncomeTaxLogin:
    login_id: str
    pan: str
    playwright: Playwright | None
    browser: Browser | None
    context: BrowserContext | None
    page: Page | None
    cdp_port: int
    browser_process: subprocess.Popen
    profile_dir: tempfile.TemporaryDirectory
    manual_download_dir: Path
    launch_style: str = "cdp"
    browser_name: str = "unknown"
    headless: bool | None = False


async def launch_income_tax_browser(
    browser_choice: str,
    use_system_edge: bool,
    pan: str,
) -> PendingIncomeTaxLogin:
    from Application.sidecar.browser_runtime import resolve_browser_runtime_choice

    resolved_choice, _ = resolve_browser_runtime_choice(browser_choice, use_system_edge)
    playwright = await async_playwright().start()
    from Application.storage_paths import browser_directory, private_directory
    profile_dir = tempfile.TemporaryDirectory(
        dir=private_directory(browser_directory("cdp-profiles")),
        prefix="fulminate-income-tax-",
        ignore_cleanup_errors=True,
    )
    browser_process: subprocess.Popen | None = None
    try:
        executable = _resolve_executable(playwright, resolved_choice)
        manual_download_dir = resolve_income_tax_manual_download_dir(pan)
        _write_chromium_profile_preferences(
            Path(profile_dir.name),
            manual_download_dir,
        )
        cdp_port = _reserve_local_port()
        creation_flags = subprocess.CREATE_NEW_PROCESS_GROUP if os.name == "nt" else 0
        browser_process = subprocess.Popen(
            [
                executable,
                f"--user-data-dir={profile_dir.name}",
                f"--remote-debugging-port={cdp_port}",
                "--no-first-run",
                "--no-default-browser-check",
                "--disable-background-mode",
                "--disable-save-password-bubble",
                "--disable-features=PasswordManagerOnboarding,PasswordLeakDetection,AutofillServerCommunication",
                "--start-maximized",
                "about:blank",
            ],
            creationflags=creation_flags,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        browser = await _connect_over_cdp(playwright, cdp_port)
        context = browser.contexts[0]
        page = context.pages[0] if context.pages else await context.new_page()
        return PendingIncomeTaxLogin(
            login_id=uuid4().hex,
            pan=pan,
            playwright=playwright,
            browser=browser,
            context=context,
            page=page,
            cdp_port=cdp_port,
            browser_process=browser_process,
            profile_dir=profile_dir,
            manual_download_dir=manual_download_dir,
            launch_style="cdp",
            browser_name=resolved_choice,
            headless=False,
        )
    except Exception:
        if browser_process is not None and browser_process.poll() is None:
            browser_process.terminate()
            try:
                await asyncio.wait_for(asyncio.to_thread(browser_process.wait), timeout=5)
            except Exception:
                browser_process.kill()
        await playwright.stop()
        profile_dir.cleanup()
        raise


async def connect_income_tax_session(session: PendingIncomeTaxLogin) -> Page:
    if session.browser_process.poll() is not None:
        raise RuntimeError("Income Tax browser was closed. Start Income Tax login again.")
    if (
        session.playwright is not None
        and session.browser is not None
        and session.context is not None
        and session.page is not None
    ):
        try:
            if not session.page.is_closed():
                return session.page
        except Exception:
            pass

    playwright = await async_playwright().start()
    try:
        browser = await _connect_over_cdp(playwright, session.cdp_port)
        context = browser.contexts[0] if browser.contexts else await browser.new_context()
        page = _preferred_existing_page(context) or await context.new_page()
        session.playwright = playwright
        session.browser = browser
        session.context = context
        session.page = page
        return page
    except Exception:
        await playwright.stop()
        raise


async def detach_income_tax_session(session: PendingIncomeTaxLogin) -> None:
    page = session.page
    if page is not None:
        try:
            from Incometax.download_helpers import restore_browser_downloads

            await restore_browser_downloads(page)
        except Exception:
            pass

    browser = session.browser
    playwright = session.playwright
    session.page = None
    session.context = None
    session.browser = None
    session.playwright = None

    if browser is not None:
        # Playwright Python has no public CDP disconnect in this environment.
        # Do not replace this with browser.close(); that may close the user's
        # Chrome/Edge process and would break manual portal use.
        impl = getattr(browser, "_impl_obj", browser)
        connection = getattr(impl, "_connection", None)
        stop_async = getattr(connection, "stop_async", None)
        if stop_async is not None:
            try:
                await stop_async()
            except Exception:
                pass
    if playwright is not None:
        try:
            await playwright.stop()
        except Exception:
            pass
    if session.browser_process.poll() is not None:
        raise RuntimeError("Income Tax browser was closed.")


def _preferred_existing_page(context: BrowserContext) -> Page | None:
    live_pages = [page for page in context.pages if not page.is_closed()]
    efiling = next((page for page in live_pages if "eportal.incometax.gov.in" in str(page.url or "")), None)
    return efiling or (live_pages[0] if live_pages else None)


def _resolve_executable(playwright: Playwright, browser_choice: str) -> str:
    candidates: tuple[str, ...]
    if browser_choice == "edge":
        candidates = (
            r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
            r"C:\Program Files\Microsoft\Edge\Application\msedge.exe",
        )
    elif browser_choice == "chrome":
        candidates = (
            r"C:\Program Files\Google\Chrome\Application\chrome.exe",
            r"C:\Program Files (x86)\Google\Chrome\Application\chrome.exe",
        )
    else:
        return playwright.chromium.executable_path

    executable = next((candidate for candidate in candidates if Path(candidate).is_file()), "")
    if not executable:
        raise RuntimeError(f"Configured {browser_choice} browser executable was not found.")
    return executable


def _reserve_local_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as listener:
        listener.bind(("127.0.0.1", 0))
        return int(listener.getsockname()[1])


async def _connect_over_cdp(playwright: Playwright, port: int) -> Browser:
    endpoint = f"http://127.0.0.1:{port}"
    deadline = asyncio.get_running_loop().time() + 15
    while asyncio.get_running_loop().time() < deadline:
        try:
            return await playwright.chromium.connect_over_cdp(endpoint)
        except Exception:
            await asyncio.sleep(0.1)
    raise RuntimeError("Configured browser did not expose its local automation endpoint.")


def _write_chromium_profile_preferences(profile_path: Path, download_dir: Path) -> None:
    default_dir = profile_path / "Default"
    default_dir.mkdir(parents=True, exist_ok=True)
    target_dir = Path(download_dir).expanduser().resolve()
    target_dir.mkdir(parents=True, exist_ok=True)
    preferences = {
        "credentials_enable_service": False,
        "profile": {
            "password_manager_enabled": False,
            "password_manager_leak_detection": False,
        },
        "autofill": {
            "profile_enabled": False,
            "credit_card_enabled": False,
        },
        "download": {
            "default_directory": str(target_dir),
            "prompt_for_download": False,
        },
    }
    (default_dir / "Preferences").write_text(
        json.dumps(preferences, separators=(",", ":")),
        encoding="utf-8",
    )


def resolve_income_tax_manual_download_dir(pan: str) -> Path:
    """Prefer Windows Downloads; use the known PAN folder only as fallback."""
    from Application.browser_core.manual_downloads import system_download_dir
    from Application.sidecar.config import resolve_default_download_dir

    system_dir = system_download_dir()
    if _directory_is_writable(system_dir):
        return system_dir

    app_downloads = resolve_default_download_dir()
    clean_pan = str(pan or "").strip().upper()
    client_root = app_downloads / clean_pan
    fallback = client_root / "IncomeTax" / "Manual" if clean_pan and client_root.is_dir() else app_downloads
    fallback.mkdir(parents=True, exist_ok=True)
    return fallback.resolve()


def _directory_is_writable(directory: Path) -> bool:
    try:
        directory.mkdir(parents=True, exist_ok=True)
        with tempfile.NamedTemporaryFile(prefix=".fulminate-write-check-", dir=directory, delete=True):
            pass
        return True
    except OSError:
        return False
