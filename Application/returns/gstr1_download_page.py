"""GSTR-1 offline ZIP generation and complete browser download sets."""
from __future__ import annotations

import asyncio
import re
from pathlib import Path
from typing import Literal
from zipfile import BadZipFile

from playwright.async_api import Error as PlaywrightError
from playwright.async_api import TimeoutError as PlaywrightTimeoutError

from Application.browser_core.auth_conditions import PortalAuthRequiredError
from Application.browser_core.portal_health import GSTPortalRecoveryError, ensure_portal_healthy
from Application.browser_core.gst_session_identity import verify_active_gst_identity
from Application.processing.download_io import DownloadStorageFullError
from Application.processing.source_files.gstr1_sets import load_set, promote_set, staging_set
from Application.returns._dashboard_restore import restore_returns_dashboard_state

Gstr1BrowserGeneration = Literal["wait", "defer", "recheck"]
GENERATE_TIMEOUT_SECONDS = 90
GENERATION_RESPONSE_TIMEOUT_MS = 8_000
PART_DOWNLOAD_ATTEMPTS = 2
_LINK = re.compile(r'Click here to download\s*-\s*File\s*(\d+)', re.I)
_CARD_DOWNLOAD = 'button[data-ng-click="offlinepath(x.return_ty,x.status)"]:visible'
_GENERATION_PENDING = re.compile(r'generation.*(?:acknowledged|in progress|in process)', re.I)


class Gstr1GenerationPending(RuntimeError):
    """GST has accepted the generation request and has not provided a ZIP yet."""


class Gstr1ZipDownloadError(RuntimeError):
    """The browser could not produce a valid ZIP set for this period."""


async def _check_generation(session, page, links, *, mode: Gstr1BrowserGeneration, stop_check) -> None:
    if await links.count():
        return
    if stop_check and stop_check():
        raise RuntimeError('Download stopped by user')
    refresh = page.get_by_role('button', name=re.compile(r'^refresh$', re.I)).first
    if mode == "recheck":
        if await refresh.is_visible():
            await refresh.click()
        try:
            await links.first.wait_for(state="visible", timeout=GENERATION_RESPONSE_TIMEOUT_MS)
        except PlaywrightTimeoutError:
            raise Gstr1GenerationPending('GSTR-1 ZIP is still pending at GST.') from None
        return

    pending = page.get_by_text(_GENERATION_PENDING).first
    if not await pending.is_visible():
        await page.get_by_role('button', name=re.compile('generate json file to download', re.I)).click()
        if mode == "defer":
            await links.first.or_(pending).first.wait_for(state="visible", timeout=GENERATION_RESPONSE_TIMEOUT_MS)
    if mode == "defer":
        if not await links.count():
            raise Gstr1GenerationPending('GSTR-1 ZIP is pending at GST.')
        return

    deadline = asyncio.get_running_loop().time() + GENERATE_TIMEOUT_SECONDS
    while not await links.count():
        if stop_check and stop_check():
            raise RuntimeError('Download stopped by user')
        if asyncio.get_running_loop().time() >= deadline:
            raise Gstr1GenerationPending('GSTR-1 generation is still pending. Retry this period later.')
        await ensure_portal_healthy(session, label='GSTR-1 generation wait')
        if await refresh.is_visible():
            await refresh.click()
        await asyncio.sleep(2)


async def download_gstr1_zip(session, io_context, *, stop_check=None, generation: Gstr1BrowserGeneration = "wait") -> list[str]:
    page = session.page
    if not page or not getattr(session, '_current_period', ''):
        raise RuntimeError('Select a GSTR-1 return period before downloading ZIP files.')
    period = session._current_period
    await ensure_portal_healthy(session, label='GSTR-1 ZIP start')
    await verify_active_gst_identity(session, session.gstin)
    target = io_context.nested_download_dir('GSTR1', session._current_fy)
    target.mkdir(parents=True, exist_ok=True)
    opened = False
    try:
        await page.locator(_CARD_DOWNLOAD).click(timeout=8000)
        opened = True
        await page.get_by_text('Offline Download for GSTR-1', exact=True).wait_for(timeout=15000)
        await ensure_portal_healthy(session, label='GSTR-1 offline download')
        links = page.locator('a:visible').filter(has_text=_LINK)
        await _check_generation(session, page, links, mode=generation, stop_check=stop_check)
        labels = await links.all_text_contents()
        numbers = [int(_LINK.search(label).group(1)) for label in labels]
        if sorted(numbers) != list(range(1, len(numbers) + 1)):
            raise Gstr1ZipDownloadError('GSTR-1 download links contain missing or duplicate part numbers.')
        with staging_set(target) as staging_dir:
            await session.set_browser_download_dir(str(staging_dir))
            paths = []
            for index in sorted(range(len(labels)), key=lambda item: numbers[item]):
                if stop_check and stop_check():
                    raise RuntimeError('Download stopped by user')
                await ensure_portal_healthy(session, label='GSTR-1 ZIP part download')
                path = staging_dir / f'part{numbers[index]}.zip'
                for attempt in range(PART_DOWNLOAD_ATTEMPTS):
                    try:
                        async with page.expect_download(timeout=30000) as info:
                            await links.nth(index).click(timeout=8000)
                        download = await info.value
                        await io_context.save_playwright_download(download, path, None)
                        load_set([path], gstin=session.gstin, period=period)
                        break
                    except (DownloadStorageFullError, PortalAuthRequiredError, GSTPortalRecoveryError):
                        raise
                    except (TimeoutError, PlaywrightTimeoutError):
                        if attempt + 1 == PART_DOWNLOAD_ATTEMPTS:
                            raise
                    except (PlaywrightError, RuntimeError, ValueError, BadZipFile):
                        if attempt + 1 == PART_DOWNLOAD_ATTEMPTS:
                            raise Gstr1ZipDownloadError(f'GSTR-1 ZIP part {numbers[index]} failed download or validation.') from None
                paths.append(path)
            if await links.all_text_contents() != labels:
                raise Gstr1ZipDownloadError('GSTR-1 download links changed while downloading. Retry the period.')
            try:
                saved = promote_set(paths, target, gstin=session.gstin, period=period)
            except (ValueError, BadZipFile):
                raise Gstr1ZipDownloadError('The complete GSTR-1 ZIP set failed validation.') from None
        return [str(path) for path in saved]
    finally:
        await session._restore_default_download_dir()
        if opened:
            await restore_returns_dashboard_state(session, history_steps=1)
