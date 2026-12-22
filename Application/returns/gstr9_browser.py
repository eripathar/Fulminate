"""Browser workflow for the annual GSTR-9 dashboard.

The annual-return portal generates some exports asynchronously.  This module
keeps that state in the GSTR-9 workflow instead of treating it as a monthly
return download.
"""

from __future__ import annotations

import asyncio
import re
import shutil
import tempfile
from dataclasses import dataclass
from pathlib import Path

from playwright.async_api import TimeoutError as PlaywrightTimeoutError, expect

from Application.browser_core.login_detection import get_login_page_state, looks_authenticated_url
from Application.returns._io_context import ReturnIOContext
from Application.browser_core.portal_health import detect_portal_failure, _settle_page
from Application.browser_core.popup import dismiss_portal_popups
from Application.browser_core.gst_session_identity import GstSessionIdentityError, verify_active_gst_identity


GSTR9_FY = "2025-26"
GENERATION_TIMEOUT_SECONDS = 10 * 60
DOWNLOAD_TIMEOUT_SECONDS = 30
DOWNLOAD_FALLBACK_SECONDS = 5
NAVIGATION_TIMEOUT_MS = 8000
LOGIN_READY_TIMEOUT_SECONDS = 8.0


class Gstr9DownloadIncomplete(RuntimeError):
    """Keep saved artifacts available even when another export cannot finish."""

    def __init__(self, files: list[str], errors: list[str], outcomes: list[dict] | None = None):
        super().__init__("GSTR-9 downloads incomplete.")
        self.files = list(files)
        self.errors = list(errors)
        self.outcomes = list(outcomes or [])


class Gstr9SessionUnavailable(RuntimeError):
    pass


class Gstr9ExportUnavailable(RuntimeError):
    """An export failure with a message safe to show to the signed-in user."""


@dataclass(frozen=True)
class Gstr9Download:
    key: str
    label: str
    selectors: tuple[str, ...]
    suffixes: tuple[str, ...]
    waits_for_generation: bool = False
    # The portal names the system computed summary and the draft PDF identically
    # (GSTR9_<GSTIN>_<MMYYYY>.pdf); a suffix keeps one from overwriting the other.
    name_suffix: str = ""


GSTR9_DOWNLOADS = (
    Gstr9Download("summary_pdf", "GSTR-9 system computed summary", ('button:has-text("Download GSTR-9 System computed summary (PDF)")',), (".pdf",), name_suffix="_system_computed"),
    Gstr9Download("gstr1_summary_pdf", "GSTR-1/1A/IFF annual summary", ('button:has-text("DOWNLOAD GSTR-1/1A/IFF SUMMARY (PDF)")',), (".pdf",)),
    Gstr9Download("gstr3b_summary_pdf", "GSTR-3B annual summary", ('button:has-text("DOWNLOAD GSTR-3B SUMMARY (PDF)")',), (".pdf",)),
    Gstr9Download("table8a", "Table 8A document details", ('button:has-text("Download Table 8A document details")',), (".xlsx", ".xls", ".zip"), True),
    Gstr9Download("table12", "Table 12 HSN details", ('button:has-text("DOWNLOAD Table 12 of GSTR-1/GSTR-1A HSN Details")',), (".xlsx", ".xls", ".zip"), True),
    Gstr9Download("draft_pdf", "Draft GSTR-9 PDF", ('button:has-text("Preview Draft GSTR-9 (PDF)")',), (".pdf",), name_suffix="_draft"),
    Gstr9Download("draft_excel", "Draft GSTR-9 Excel", ('button:has-text("PREVIEW DRAFT GSTR-9 (EXCEL)")',), (".xlsx", ".xls"), True),
)


async def download_gstr9_files(session, io_context: ReturnIOContext, *, artifacts: list[str] | None = None,
                              expected_gstin: str = "", outcomes: list[dict] | None = None,
                              conflict_action: str = "keep") -> list[str]:
    """Download the configured FY's GSTR-9 dashboard exports.

    The Nil-return answer is explicitly ``No``; this only opens the draft
    dashboard and never computes liabilities or files the return.
    """
    if not session.page:
        raise RuntimeError("Browser not started. Call start() first.")
    selected = select_gstr9_downloads(artifacts)
    # The caller supplies the saved-client identity, never an identity read from
    # the current portal. Fail closed when a legacy caller cannot supply it.
    await verify_active_gst_identity(session, expected_gstin)
    page = session.page
    target_dir = io_context.nested_download_dir("GSTR9", GSTR9_FY)
    target_dir.mkdir(parents=True, exist_ok=True)
    await session.set_browser_download_dir(str(target_dir))
    paths: list[str] = []
    failures: list[str] = []
    rows = outcomes if outcomes is not None else []
    try:
        await _open_dashboard(session)
        for index, spec in enumerate(selected):
            try:
                async with asyncio.timeout(GENERATION_TIMEOUT_SECONDS):
                    await _require_ready(session, dashboard=True)
                    await verify_active_gst_identity(session, expected_gstin)
                    if spec.key == "table8a":
                        from Application.path_layout import table8a_dir
                        from Application.sidecar.notice_paths import _has_reparse_or_symlink
                        root = Path(session.download_dir).resolve()
                        client_path = root / session.gstin_folder
                        if _has_reparse_or_symlink(root, client_path) or client_path.resolve().parent != root:
                            raise Gstr9ExportUnavailable("The selected client folder is invalid.")
                        folder = table8a_dir(root, session.gstin_folder, GSTR9_FY)
                        client = client_path.resolve()
                        if _has_reparse_or_symlink(client, folder) or not folder.resolve().is_relative_to(client):
                            raise Gstr9ExportUnavailable("The Table 8A folder is outside the selected client.")
                        folder.mkdir(parents=True, exist_ok=True)
                        existing = [p for p in folder.iterdir() if p.is_file() and not _has_reparse_or_symlink(client, p) and p.suffix.lower() in spec.suffixes]
                        if existing and conflict_action == "skip":
                            rows.append({"key": spec.key, "status": "skipped", "message": "Table 8A already exists."})
                            continue
                        with tempfile.TemporaryDirectory(prefix=".table8a-", dir=folder) as staging:
                            await session.set_browser_download_dir(staging)
                            saved = await _download_one(page, io_context, Path(staging), spec)
                            destination = folder / saved.name
                            if conflict_action == "keep" and destination.exists():
                                from Application.sidecar.routes.reco_books import _next_available_path
                                destination = _next_available_path(folder, saved.name)
                            if destination.is_symlink() or not destination.resolve().is_relative_to(folder.resolve()):
                                raise Gstr9ExportUnavailable("The Table 8A destination is invalid.")
                            moved = []
                            archive = None
                            try:
                                if existing and conflict_action == "overwrite":
                                    archive = Path(tempfile.mkdtemp(prefix="old_table8a_", dir=client))
                                    for old in existing:
                                        archived = archive / old.name
                                        shutil.move(str(old), str(archived))
                                        moved.append((old, archived))
                                saved.replace(destination)
                            except Exception:
                                for old, archived in reversed(moved):
                                    if archived.exists():
                                        shutil.move(str(archived), str(old))
                                if archive is not None:
                                    archive.rmdir()
                                raise
                            saved = destination
                    else:
                        await session.set_browser_download_dir(str(target_dir))
                        saved = await _download_one(page, io_context, target_dir, spec)
                paths.append(str(saved))
                from Application.sidecar.completed_output_identity import capture_outputs
                saved_identity = await asyncio.to_thread(capture_outputs, [str(saved)])
                rows.append({"key": spec.key, "status": "ready", "path": str(saved), "identity": saved_identity[str(saved)]})
            except Gstr9SessionUnavailable as exc:
                failures.extend(f"{pending.label}: {exc}" for pending in selected[index:])
                rows.extend({"key": pending.key, "status": "blocked", "message": str(exc)} for pending in selected[index:])
                break
            except TimeoutError:
                failures.append(f"{spec.label}: export did not finish within 10 minutes; retry later.")
                rows.append({"key": spec.key, "status": "pending", "message": "Export did not finish; retry later."})
            except Gstr9ExportUnavailable as exc:
                failures.append(f"{spec.label}: {exc}")
                rows.append({"key": spec.key, "status": "pending" if spec.waits_for_generation else "failed", "message": str(exc)})
            except Exception as exc:
                # An identity failure must stop all remaining portal work.
                if isinstance(exc, GstSessionIdentityError):
                    failures.append("The active GST registration could not be verified. Reconnect before retrying.")
                    rows.extend({"key": pending.key, "status": "blocked", "message": failures[-1]} for pending in selected[index:])
                    break
                failures.append(f"{spec.label}: export could not be saved; check the portal and retry.")
                rows.append({"key": spec.key, "status": "failed", "message": "Export could not be saved."})
    finally:
        try:
            await session._restore_default_download_dir()
        except Exception:
            # Cleanup must not discard the successful exports or their errors.
            failures.append("The browser download directory could not be restored. Reconnect before retrying.")
    if failures:
        raise Gstr9DownloadIncomplete(paths, failures, rows)
    return paths


def select_gstr9_downloads(artifacts: list[str] | None) -> tuple[Gstr9Download, ...]:
    if artifacts is None:
        return GSTR9_DOWNLOADS
    if not artifacts or set(artifacts) - {item.key for item in GSTR9_DOWNLOADS}:
        raise ValueError("Select valid GSTR-9 portal outputs.")
    return tuple(item for item in GSTR9_DOWNLOADS if item.key in artifacts)


async def _require_ready(session, *, dashboard: bool = False) -> None:
    page = session.page
    try:
        deadline = asyncio.get_running_loop().time() + LOGIN_READY_TIMEOUT_SECONDS
        while True:
            if not page or page.is_closed() or not session.is_browser_running():
                raise Gstr9SessionUnavailable("GST browser is closed. Reconnect and retry.")
            if await detect_portal_failure(page):
                raise Gstr9SessionUnavailable("GST login or page is unavailable. Reconnect and retry.")
            if not await session.check_login_status():
                break
            if (not looks_authenticated_url(getattr(page, "url", ""))
                    or await get_login_page_state(page) not in {"pending", "authenticated"}
                    or asyncio.get_running_loop().time() >= deadline):
                raise Gstr9SessionUnavailable("GST login or page is unavailable. Reconnect and retry.")
            await asyncio.sleep(0.2)
        await dismiss_portal_popups(page)
        if dashboard and not await page.get_by_role("heading", name="GSTR-9 Annual return for Normal taxpayers").is_visible():
            raise Gstr9SessionUnavailable("GSTR-9 dashboard is no longer open. Reconnect and retry.")
    except Gstr9SessionUnavailable:
        raise
    except Exception:
        raise Gstr9SessionUnavailable("GST session could not be verified. Reconnect and retry.") from None


async def _open_dashboard(session) -> None:
    page = session.page

    async def click(control):
        await _require_ready(session)
        await control.click()
        await _settle_page(page)

    await _require_ready(session)
    no = page.get_by_role("radio", name="No", exact=True)
    if "/gstr9/questionnaire" not in page.url or not await no.is_visible():
        annual = page.get_by_role("link", name="Annual Return", exact=True)
        for attempt in range(2):
            try:
                if not await annual.is_visible():
                    await click(page.get_by_role("button", name="Services", exact=True))
                    await _require_ready(session)
                    await page.get_by_role("link", name="Returns", exact=True).hover(timeout=NAVIGATION_TIMEOUT_MS)
                    await annual.wait_for(timeout=NAVIGATION_TIMEOUT_MS)
                break
            except PlaywrightTimeoutError:
                if attempt:
                    raise Gstr9SessionUnavailable("Annual Return menu is unavailable. Check GST login and retry.") from None
                await page.goto("https://www.gst.gov.in/", wait_until="domcontentloaded")
                try:
                    await page.get_by_role("link", name="Dashboard", exact=True).first.click(timeout=NAVIGATION_TIMEOUT_MS)
                except PlaywrightTimeoutError:
                    raise Gstr9SessionUnavailable("GST login needs attention. Sign in and retry.") from None
                await _settle_page(page)
                await _require_ready(session)
        await click(annual)
        await _require_ready(session)
        await page.get_by_role("combobox").select_option(label=GSTR9_FY)
        await click(page.get_by_role("button", name="Search", exact=True))
        await click(page.get_by_role("button", name="PREPARE-ONLINE"))
    await _require_ready(session)
    try:
        await expect(page.get_by_text(re.compile(rf"FY\s*-\s*{re.escape(GSTR9_FY)}"))).to_be_visible(timeout=NAVIGATION_TIMEOUT_MS)
        await expect(no).to_be_visible(timeout=NAVIGATION_TIMEOUT_MS)
        if not await no.is_checked():
            await page.locator('label[for="nilno"]').click(timeout=NAVIGATION_TIMEOUT_MS)
        await expect(no).to_be_checked(timeout=NAVIGATION_TIMEOUT_MS)
        await expect(page.get_by_role("button", name="Next", exact=True)).to_be_enabled(timeout=NAVIGATION_TIMEOUT_MS)
    except (PlaywrightTimeoutError, AssertionError):
        raise Gstr9SessionUnavailable("GSTR-9 could not select No or enable Next. Check FY 2025-26 and retry.") from None
    await click(page.get_by_role("button", name="Next", exact=True))
    await page.locator(GSTR9_DOWNLOADS[0].selectors[0]).first.wait_for(timeout=NAVIGATION_TIMEOUT_MS)


async def _download_one(page, io_context: ReturnIOContext, target_dir: Path, spec: Gstr9Download) -> Path:
    locator = await _find_visible(page, spec.selectors)
    if locator is None:
        raise Gstr9ExportUnavailable("portal download control was not found")
    before_names = {path.name for path in target_dir.iterdir() if path.is_file()}
    try:
        async with page.expect_download(timeout=DOWNLOAD_TIMEOUT_SECONDS * 1000) as download_info:
            await locator.click()
        download = await download_info.value
        suggested = download.suggested_filename or f"GSTR9_{GSTR9_FY}_{spec.key}{spec.suffixes[0]}"
        from Application.business_workflows.private_destinations import checked_destination
        if Path(suggested).name != suggested or Path(suggested).suffix.lower() not in spec.suffixes:
            raise Gstr9ExportUnavailable("portal returned an unexpected download filename")
        suggested = f"{Path(suggested).stem}{spec.name_suffix}{Path(suggested).suffix}"
        destination = checked_destination(target_dir, target_dir / suggested)
        await io_context.save_playwright_download(download, destination, download.url)
        if destination.is_file() and destination.stat().st_size > 0:
            return destination
    except Exception:
        fallback = await io_context.wait_for_new_downloaded_file(
            target_dir=target_dir, before_names=before_names, suffixes=spec.suffixes, timeout_sec=DOWNLOAD_FALLBACK_SECONDS
        )
        if fallback is not None and fallback.stat().st_size > 0:
            return fallback
    if spec.waits_for_generation:
        # No verified GSTR-9 status-refresh control is registered. A second click
        # could resubmit generation, so leave it pending rather than guessing.
        if spec.key == "table8a":
            raise Gstr9ExportUnavailable("The direct Table 8A download was not received. Automatic downloads from multiple part links are not verified; download the parts manually and import them.")
        raise Gstr9ExportUnavailable("generation readiness could not be verified safely. Retry this export later.")
    raise Gstr9ExportUnavailable("download was not received. Check the portal and retry.")


async def _find_visible(page, selectors: tuple[str, ...]):
    for selector in selectors:
        locator = page.locator(selector).first
        if await locator.count() and await locator.is_visible():
            return locator
    return None
