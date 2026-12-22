from __future__ import annotations

import asyncio
import os
from dataclasses import dataclass
from pathlib import Path
import shutil
from Application.storage_cleanup import remove_tree
import stat
import subprocess
import tempfile
import threading
from typing import Any, Iterator

from playwright.async_api import Browser as AsyncBrowser
from playwright.async_api import Playwright as AsyncPlaywright
from playwright.sync_api import Browser as SyncBrowser
from playwright.sync_api import Playwright as SyncPlaywright

from Application.browser_core.system_browser import system_browser_candidates
CDP_START_TIMEOUT_SECONDS = 15
from Application.storage_paths import browser_directory, private_directory
CDP_TEMP_ROOT = browser_directory("cdp-profiles")
CDP_PROFILE_OWNER_FILE = ".fulminate-cdp-owner"
PROCESS_QUERY_LIMITED_INFORMATION = 0x1000
WINDOWS_ERROR_ACCESS_DENIED = 5
WINDOWS_STILL_ACTIVE = 259


def _is_reparse_point(path: Path) -> bool:
    try:
        attributes = getattr(path.lstat(), "st_file_attributes", 0)
    except OSError:
        return True
    return path.is_symlink() or bool(attributes & getattr(stat, "FILE_ATTRIBUTE_REPARSE_POINT", 0))


def _is_safe_profile_directory(profile: Path) -> bool:
    try:
        if not CDP_TEMP_ROOT.is_dir() or _is_reparse_point(CDP_TEMP_ROOT):
            return False
        root = CDP_TEMP_ROOT.resolve()
        return profile.parent.resolve() == root and profile.is_dir() and not _is_reparse_point(profile)
    except OSError:
        return False


def _profile_owner_pid(profile: Path) -> int | None:
    try:
        return int((profile / CDP_PROFILE_OWNER_FILE).read_text(encoding="ascii").strip())
    except (OSError, ValueError):
        return None


def _is_process_alive(pid: int | None) -> bool:
    if not pid or pid <= 0:
        return False
    if os.name == "nt":
        # Windows os.kill(pid, 0) sends a console event; it is not a liveness probe.
        import ctypes
        from ctypes import wintypes

        kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
        kernel32.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
        kernel32.OpenProcess.restype = wintypes.HANDLE
        kernel32.GetExitCodeProcess.argtypes = [wintypes.HANDLE, ctypes.POINTER(wintypes.DWORD)]
        kernel32.GetExitCodeProcess.restype = wintypes.BOOL
        kernel32.CloseHandle.argtypes = [wintypes.HANDLE]
        kernel32.CloseHandle.restype = wintypes.BOOL
        handle = kernel32.OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, False, pid)
        if not handle:
            return ctypes.get_last_error() == WINDOWS_ERROR_ACCESS_DENIED
        try:
            exit_code = wintypes.DWORD()
            if not kernel32.GetExitCodeProcess(handle, ctypes.byref(exit_code)):
                return True  # Preserve the profile when process status is unknown.
            return exit_code.value == WINDOWS_STILL_ACTIVE
        finally:
            kernel32.CloseHandle(handle)
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    except OSError:
        return True
    return True


def _profile_directory(prefix: str = "gst-") -> Path:
    private_directory(CDP_TEMP_ROOT)
    if _is_reparse_point(CDP_TEMP_ROOT):
        raise RuntimeError("CDP temporary profile root is not a safe directory.")
    profile = Path(tempfile.mkdtemp(prefix=prefix, dir=CDP_TEMP_ROOT))
    (profile / CDP_PROFILE_OWNER_FILE).write_text(str(os.getpid()), encoding="ascii")
    _schedule_stale_profile_purge()
    return profile


def _remove_profile(profile: Path) -> bool:
    if not _is_safe_profile_directory(profile):
        return False
    for _ in range(3):
        try:
            remove_tree(profile, boundary=CDP_TEMP_ROOT)
        except OSError:
            continue
        if not profile.exists():
            return True
    return not profile.exists()


def _purge_stale_profiles() -> None:
    try:
        if not CDP_TEMP_ROOT.is_dir() or _is_reparse_point(CDP_TEMP_ROOT):
            return
        candidates = list(CDP_TEMP_ROOT.iterdir())
    except OSError:
        return
    for profile in candidates:
        if not _is_safe_profile_directory(profile):
            continue
        if _is_process_alive(_profile_owner_pid(profile)):
            continue
        _remove_profile(profile)


def _schedule_stale_profile_purge() -> None:
    threading.Thread(target=_purge_stale_profiles, name="cdp-profile-purge", daemon=True).start()


def _executable(playwright: Any, browser_choice: str) -> str:
    if browser_choice == "pw":
        return str(playwright.chromium.executable_path)
    resolved = next((candidate for candidate in system_browser_candidates(browser_choice) if candidate.is_file()), None)
    if resolved is None:
        raise RuntimeError(f"Configured {browser_choice} browser executable was not found.")
    return str(resolved)


def _arguments(
    executable: str,
    profile: Path,
    *,
    headless: bool,
    args: list[str],
    startup_window: bool,
) -> list[str]:
    result = [
        executable,
        "--remote-debugging-address=127.0.0.1",
        "--remote-debugging-port=0",
        f"--user-data-dir={profile}",
        "--no-first-run",
        "--no-default-browser-check",
        "--disable-background-mode",
    ]
    if headless:
        result.append("--headless=new")
    result.extend(args)
    if startup_window:
        result.append("about:blank")
    else:
        # Playwright's launch() starts without a page.  Match that for CDP
        # prewarming so it does not expose a blank Chrome window in the UI.
        result.append("--no-startup-window")
    return result


async def _read_endpoint(profile: Path) -> str:
    marker = profile / "DevToolsActivePort"
    deadline = asyncio.get_running_loop().time() + CDP_START_TIMEOUT_SECONDS
    while asyncio.get_running_loop().time() < deadline:
        try:
            lines = marker.read_text(encoding="utf-8").splitlines()
            port = int(lines[0])
            if 1 <= port <= 65535:
                return f"http://127.0.0.1:{port}"
        except (OSError, ValueError, IndexError):
            pass
        await asyncio.sleep(0.1)
    raise RuntimeError("GST CDP browser did not publish its local debugging endpoint.")


def _stop_process_tree(process: subprocess.Popen[bytes] | subprocess.Popen[str]) -> None:
    if process.poll() is not None:
        return
    if os.name == "nt":
        subprocess.run(["taskkill", "/PID", str(process.pid), "/T", "/F"], capture_output=True, check=False, timeout=10)
        return
    process.terminate()


@dataclass
class AsyncCdpBrowserHandle:
    playwright: AsyncPlaywright
    browser: AsyncBrowser
    process: subprocess.Popen[Any]
    profile_dir: Path
    owns_playwright: bool

    async def close(self) -> None:
        try:
            await self.browser.close()
        except Exception:
            pass
        _stop_process_tree(self.process)
        if self.owns_playwright:
            try:
                await self.playwright.stop()
            except Exception:
                pass
        if not await asyncio.to_thread(_remove_profile, self.profile_dir):
            from Application.mdlog import log_md
            log_md("WARNING", "System-browser temporary profile cleanup deferred until next startup.")


async def launch_async_cdp_browser(
    playwright: AsyncPlaywright,
    *,
    browser_choice: str,
    headless: bool,
    args: list[str],
    owns_playwright: bool,
    startup_window: bool = True,
) -> AsyncCdpBrowserHandle:
    profile = _profile_directory()
    process = subprocess.Popen(
        _arguments(
            _executable(playwright, browser_choice),
            profile,
            headless=headless,
            args=args,
            startup_window=startup_window,
        ),
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        creationflags=subprocess.CREATE_NEW_PROCESS_GROUP if os.name == "nt" else 0,  # type: ignore[attr-defined]
    )
    try:
        endpoint = await _read_endpoint(profile)
        browser = await playwright.chromium.connect_over_cdp(endpoint, timeout=CDP_START_TIMEOUT_SECONDS * 1000)
        if process.poll() is not None:
            raise RuntimeError("GST CDP browser stopped before attachment completed.")
        return AsyncCdpBrowserHandle(playwright, browser, process, profile, owns_playwright)
    except Exception:
        _stop_process_tree(process)
        await asyncio.to_thread(_remove_profile, profile)
        raise


@dataclass
class SyncCdpBrowserHandle:
    browser: SyncBrowser
    process: subprocess.Popen[Any]
    profile_dir: Path

    def close(self) -> None:
        try:
            self.browser.close()
        except Exception:
            pass
        _stop_process_tree(self.process)
        _remove_profile(self.profile_dir)


def launch_sync_cdp_browser(
    playwright: SyncPlaywright,
    *,
    browser_choice: str,
    headless: bool,
    args: list[str],
    startup_window: bool = True,
) -> SyncCdpBrowserHandle:
    profile = _profile_directory()
    process = subprocess.Popen(
        _arguments(
            _executable(playwright, browser_choice),
            profile,
            headless=headless,
            args=args,
            startup_window=startup_window,
        ),
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        creationflags=subprocess.CREATE_NEW_PROCESS_GROUP if os.name == "nt" else 0,  # type: ignore[attr-defined]
    )
    marker = profile / "DevToolsActivePort"
    deadline = __import__("time").monotonic() + CDP_START_TIMEOUT_SECONDS
    try:
        while __import__("time").monotonic() < deadline:
            try:
                port = int(marker.read_text(encoding="utf-8").splitlines()[0])
                browser = playwright.chromium.connect_over_cdp(f"http://127.0.0.1:{port}", timeout=CDP_START_TIMEOUT_SECONDS * 1000)
                return SyncCdpBrowserHandle(browser, process, profile)
            except Exception:
                __import__("time").sleep(0.1)
        raise RuntimeError("GST CDP browser did not publish its local debugging endpoint.")
    except Exception:
        _stop_process_tree(process)
        _remove_profile(profile)
        raise
