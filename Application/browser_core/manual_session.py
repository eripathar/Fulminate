from __future__ import annotations

import asyncio
import os
from pathlib import Path
import sqlite3
import subprocess
import time
from typing import Optional

from loguru import logger


DEFAULT_PROFILE_UNLOCK_TIMEOUT_SEC = 5.0
PROFILE_UNLOCK_POLL_SEC = 0.1

# Chrome epoch: microseconds since 1601-01-01
_CHROME_EPOCH_OFFSET_US = 11_644_473_600 * 1_000_000

_SAMESITE_MAP = {"Strict": 1, "Lax": 2, "None": 3}


def _unix_to_chrome_us(unix_seconds: float) -> int:
    return int(unix_seconds * 1_000_000) + _CHROME_EPOCH_OFFSET_US


def _write_cookies_to_profile(cookies: list[dict], profile_dir: Path) -> None:
    """Write cookies directly into the Chromium/Edge SQLite cookie store."""
    db_path = profile_dir / "Default" / "Network" / "Cookies"
    db_path.parent.mkdir(parents=True, exist_ok=True)

    far_future_unix = time.time() + 90 * 24 * 3600
    now_chrome = _unix_to_chrome_us(time.time())

    conn = sqlite3.connect(str(db_path))
    try:
        conn.execute("""
            CREATE TABLE IF NOT EXISTS cookies (
                creation_utc INTEGER NOT NULL UNIQUE PRIMARY KEY,
                host_key TEXT NOT NULL,
                top_frame_site_key TEXT NOT NULL DEFAULT '',
                name TEXT NOT NULL,
                value TEXT NOT NULL,
                encrypted_value BLOB NOT NULL DEFAULT X'',
                path TEXT NOT NULL,
                expires_utc INTEGER NOT NULL,
                is_secure INTEGER NOT NULL,
                is_httponly INTEGER NOT NULL,
                last_access_utc INTEGER NOT NULL,
                has_expires INTEGER NOT NULL DEFAULT 1,
                is_persistent INTEGER NOT NULL DEFAULT 1,
                priority INTEGER NOT NULL DEFAULT 1,
                samesite INTEGER NOT NULL DEFAULT -1,
                source_scheme INTEGER NOT NULL DEFAULT 0,
                source_port INTEGER NOT NULL DEFAULT -1,
                last_update_utc INTEGER NOT NULL DEFAULT 0,
                source_type INTEGER NOT NULL DEFAULT 0,
                has_cross_site_ancestor INTEGER NOT NULL DEFAULT 0,
                is_edgelegacycookie INTEGER NOT NULL DEFAULT 0,
                browser_provenance INTEGER NOT NULL DEFAULT 0
            )
        """)

        for i, c in enumerate(cookies):
            expires_unix = c.get("expires", -1)
            if expires_unix is None or expires_unix < 0:
                expires_unix = far_future_unix
            expires_chrome = _unix_to_chrome_us(expires_unix)
            # Use a unique creation_utc per cookie (offset by index to avoid collisions)
            creation_chrome = now_chrome + i

            samesite_str = str(c.get("sameSite") or "Lax")
            samesite_int = _SAMESITE_MAP.get(samesite_str, 2)
            is_secure = 1 if c.get("secure") else 0
            source_scheme = 2 if is_secure else 1  # 2=Secure, 1=NonSecure

            conn.execute("""
                INSERT OR REPLACE INTO cookies (
                    creation_utc, host_key, top_frame_site_key, name, value,
                    encrypted_value, path, expires_utc, is_secure, is_httponly,
                    last_access_utc, has_expires, is_persistent, priority,
                    samesite, source_scheme, source_port, last_update_utc,
                    source_type, has_cross_site_ancestor, is_edgelegacycookie,
                    browser_provenance
                ) VALUES (?, ?, '', ?, ?, X'', ?, ?, ?, ?, ?, 1, 1, 1, ?, ?, -1, ?, 0, 0, 0, 0)
            """, (
                creation_chrome,
                c["domain"],
                c["name"],
                c.get("value") or "",
                c.get("path") or "/",
                expires_chrome,
                is_secure,
                1 if c.get("httpOnly") else 0,
                creation_chrome,
                samesite_int,
                source_scheme,
                now_chrome,
            ))

        conn.commit()
        logger.info("manual bootstrap: wrote {} cookies to {}", len(cookies), db_path)
    finally:
        conn.close()


class ManualSessionBridge:
    """Owns the system-browser side of headed_manual mode."""

    def __init__(self, *, manual_profile_dir: Path, browser_choice: str) -> None:
        self.manual_profile_dir = Path(manual_profile_dir).expanduser().resolve()
        self.browser_choice = str(browser_choice or "pw").strip().lower()
        self.browser_process: Optional[subprocess.Popen] = None

    def _resolve_browser_executable(self) -> Optional[str]:
        """Path to the system browser executable used for headed_manual."""
        edge_candidates = (
            r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
            r"C:\Program Files\Microsoft\Edge\Application\msedge.exe",
        )
        chrome_candidates = (
            r"C:\Program Files\Google\Chrome\Application\chrome.exe",
            r"C:\Program Files (x86)\Google\Chrome\Application\chrome.exe",
        )
        if self.browser_choice == "edge":
            for candidate in edge_candidates:
                if Path(candidate).exists():
                    return candidate
        elif self.browser_choice == "chrome":
            for candidate in chrome_candidates:
                if Path(candidate).exists():
                    return candidate

        # Never use the Playwright bundled Chromium as the manual subprocess —
        # it requires CDP control and crashes without it.
        for candidate in (*edge_candidates, *chrome_candidates):
            if Path(candidate).exists():
                return candidate
        return None

    def bootstrap_profile(self, storage_state: Optional[dict] = None) -> None:
        """Write saved cookies into the manual browser profile's SQLite store."""
        from Application.storage_paths import private_directory
        private_directory(self.manual_profile_dir)
        if not storage_state:
            logger.warning("No session-scoped storage state - manual browser will start logged out.")
            return
        cookies = [c for c in (storage_state.get("cookies") or []) if c.get("name") and c.get("domain")]
        if not cookies:
            logger.warning("manual bootstrap: session has no cookies.")
            return
        _write_cookies_to_profile(cookies, self.manual_profile_dir)
        logger.info("manual bootstrap: profile populated at {}", self.manual_profile_dir)

    async def wait_for_profile_unlock(self, *, timeout_sec: float = DEFAULT_PROFILE_UNLOCK_TIMEOUT_SEC) -> None:
        """Wait briefly for Chromium to release the manual profile lock."""
        lock_path = self.manual_profile_dir / "SingletonLock"
        deadline = asyncio.get_event_loop().time() + max(0.1, float(timeout_sec))
        while lock_path.exists() and asyncio.get_event_loop().time() < deadline:
            await asyncio.sleep(PROFILE_UNLOCK_POLL_SEC)
        if lock_path.exists():
            logger.warning("manual profile lock still present after {:.1f}s: {}", timeout_sec, lock_path)

    def launch_subprocess(self, *, url: str) -> None:
        """Spawn Chrome/Edge/Chromium with the manual profile and browser-owned downloads."""
        exe = self._resolve_browser_executable()
        if exe is None:
            raise RuntimeError("Could not locate a system Chrome/Edge executable for manual mode.")

        target_url = str(url or "").strip() or "https://www.gst.gov.in/"
        args = [
            exe,
            f"--user-data-dir={self.manual_profile_dir}",
            "--start-maximized",
            "--no-first-run",
            "--no-default-browser-check",
            "--disable-pdf-viewer",
            target_url,
        ]
        creationflags = 0
        if os.name == "nt":
            creationflags = (
                subprocess.CREATE_NEW_PROCESS_GROUP | subprocess.DETACHED_PROCESS  # type: ignore[attr-defined]
            )
        self.browser_process = subprocess.Popen(
            args,
            creationflags=creationflags,
            close_fds=True,
        )
        (self.manual_profile_dir / ".fulminate-browser-owner").write_text(str(self.browser_process.pid), encoding="ascii")
        logger.info("manual subprocess launched pid={} exe={}", self.browser_process.pid, exe)

    async def close_subprocess(self) -> None:
        """Terminate the manual-mode browser subprocess (best-effort)."""
        proc = self.browser_process
        self.browser_process = None
        if proc is None:
            return
        try:
            if proc.poll() is None:
                proc.terminate()
                try:
                    await asyncio.wait_for(asyncio.to_thread(proc.wait), timeout=5.0)
                except (asyncio.TimeoutError, Exception):
                    try:
                        proc.kill()
                    except Exception:
                        pass
        except Exception as exc:
            logger.warning("manual subprocess close failed: {}", exc)
