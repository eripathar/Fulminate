from __future__ import annotations

import asyncio
import threading
from pathlib import Path
from typing import Optional

from loguru import logger

from Application.browser_core.manual_downloads import sanitize_filename
from Application.processing.download_io import DownloadStorageFullError, retain_download_blobs
from Application.processing.ingestion.gstr2b_files import is_gstr2b_portal_split_json_name
from Application.returns._io_context import ReturnIOContext
from Application.returns.gstr2b_download_ui import (
    click_generate_button,
    extract_visible_json_download_rows,
    open_gstr2b_download_page,
    wait_for_visible_json_download_rows,
)
from Application.returns.gstr2b_download_support import (
    assert_period_state_set,
    build_staging_raw_dir,
    cleanup_path,
    fallback_filename,
    portal_fallback_json_name,
    promote_raw_json_download_set,
    validate_downloaded_json_part,
    validate_downloaded_json_set,
)


_GSTR2B_UNAVAILABLE_LOCK = threading.Lock()
_GSTR2B_UNAVAILABLE_PERIODS: dict[str, str] = {}
_GSTR2B_UNAVAILABLE_PATTERNS: tuple[tuple[str, str], ...] = (
    ("not generated yet", "Not generated yet"), ("has not been generated yet", "Not generated yet"),
    ("not been generated yet", "Not generated yet"), ("not generated", "Not generated yet"),
    ("generation is in progress", "Not generated yet"), ("no data available", "No data available"),
    ("data not available", "No data available"), ("not available for this period", "No data available"),
    ("no records found", "No data available"), ("records not found", "No data available"),
)

def reset_gstr2b_unavailable_periods() -> None:
    with _GSTR2B_UNAVAILABLE_LOCK:
        _GSTR2B_UNAVAILABLE_PERIODS.clear()

def consume_gstr2b_unavailable_periods() -> dict[str, str]:
    with _GSTR2B_UNAVAILABLE_LOCK:
        out = dict(_GSTR2B_UNAVAILABLE_PERIODS)
        _GSTR2B_UNAVAILABLE_PERIODS.clear()
    return out

def _record_gstr2b_unavailable_period(period: str, reason: str) -> None:
    token = str(period or "").strip()
    if not token:
        return
    with _GSTR2B_UNAVAILABLE_LOCK:
        _GSTR2B_UNAVAILABLE_PERIODS[token] = str(reason or "").strip() or "No data available"

async def _detect_gstr2b_unavailable_reason(page) -> str | None:
    if page is None:
        return None

    try:
        body = await page.locator("body").inner_text(timeout=3000)
    except Exception:
        return None

    normalized = " ".join(str(body or "").split()).lower()
    if not normalized:
        return None

    for needle, label in _GSTR2B_UNAVAILABLE_PATTERNS:
        if needle in normalized:
            return label
    return None


async def download_gstr2b(
    session,
    format_type: str = "excel",
    io_context: ReturnIOContext | None = None,
):
    self = session
    if not self.page:
        raise RuntimeError("Browser not started. Call start() first.")
    if io_context is None:
        raise RuntimeError("ReturnIOContext is required for GSTR2B browser downloads")

    assert_period_state_set(self, context="download_gstr2b")
    await open_gstr2b_download_page(self, format_type=format_type)

    try:
        target_dir = io_context.nested_download_dir("GSTR2B", self._current_fy)
        target_dir.mkdir(parents=True, exist_ok=True)
        async with retain_download_blobs(self.page):
            if format_type.lower() == "json":
                return [str(path) for path in await _download_gstr2b_json_files(self, io_context, target_dir)]

            staging = build_staging_raw_dir(target_dir, self._current_period)
            staging.mkdir(parents=True, exist_ok=True)
            try:
                saved_file = await _download_single_gstr2b_file(self, io_context, staging, format_type=format_type)
                return str(saved_file.replace(target_dir / saved_file.name)) if saved_file else None
            finally:
                cleanup_path(staging)
    finally:
        try:
            await self._restore_default_download_dir()
        except Exception as exc:
            logger.warning("[GSTR-2B] Could not restore the default download directory ({})", type(exc).__name__)
        try:
            from Application.returns import gstr2b_browser as browser_module

            await browser_module.restore_returns_dashboard_state(self, history_steps=1)
        except Exception as exc:
            logger.warning("[GSTR-2B] Could not restore the Returns Dashboard ({})", type(exc).__name__)


async def _download_single_json_link(
    session,
    io_context: ReturnIOContext,
    *,
    row_index: int,
    link_label: str,
    target_dir: Path,
    expected_period: str,
) -> dict:
    before_names = {p.name for p in target_dir.iterdir() if p.is_file()}
    rows = session.page.locator("table:visible tr")
    row = rows.nth(row_index)
    link = row.locator(
        'a:has-text("Download here"), button:has-text("Download here")'
    ).first

    suggested: Optional[str] = None
    saved_path: Optional[Path] = None
    error: Optional[Exception] = None

    try:
        async with session.page.expect_download(timeout=15000) as download_info:
            await link.click(timeout=5000)
        download = await download_info.value
        try:
            suggested = download.suggested_filename
        except Exception:
            suggested = None

        fallback_name = portal_fallback_json_name(
            label=link_label,
            period=expected_period,
            gstin=getattr(session, "gstin", "") or "",
            index=row_index,
        )
        saved_path = target_dir / sanitize_filename(suggested or fallback_name)
        await io_context.save_playwright_download(download, saved_path, getattr(download, "url", None))
    except DownloadStorageFullError:
        raise
    except Exception as exc:
        saved_path = None
        error = exc
        fallback_file = await io_context.wait_for_new_downloaded_file(
            target_dir=target_dir,
            before_names=before_names,
            suffixes=(".json",),
            timeout_sec=15.0,
        )
        if fallback_file is not None:
            saved_path = fallback_file

    if not saved_path or not saved_path.exists():
        raise RuntimeError(
            f"{link_label} download did not complete"
            if error is None
            else f"{link_label} download failed: {error}"
        )

    return validate_downloaded_json_part(
        saved_path,
        expected_period=expected_period,
        link_label=link_label,
        expected_gstin=getattr(session, "gstin", "") or "",
    )


async def _capture_generated_json(page, io_context: ReturnIOContext, staging: Path, period: str):
    """Wait for either a download event or GST's table of download links."""
    direct = asyncio.get_running_loop().create_future()
    scan = None

    def capture(download) -> None:
        if not direct.done():
            direct.set_result(download)

    before_names = {path.name for path in staging.iterdir() if path.is_file()}
    page.on("download", capture)
    try:
        await click_generate_button(page, format_type="json")
        scan = asyncio.create_task(wait_for_visible_json_download_rows(page, timeout_sec=5.0))
        await asyncio.wait((direct, scan), return_when=asyncio.FIRST_COMPLETED)
        if scan.done() and (not direct.done() or (not scan.cancelled() and scan.exception() is None)):
            rows = scan.result()
            if rows:
                return rows, None
        if not direct.done():
            scan = asyncio.create_task(io_context.wait_for_new_downloaded_file(
                target_dir=staging, before_names=before_names, suffixes=(".json",), timeout_sec=25.0,
            ))
            await asyncio.wait((direct, scan), return_when=asyncio.FIRST_COMPLETED)
        if direct.done():
            scan.cancel()
            await asyncio.gather(scan, return_exceptions=True)
            download = direct.result()
            name = sanitize_filename(download.suggested_filename or fallback_filename("json", period))
            path = staging / name
            await io_context.save_playwright_download(download, path, getattr(download, "url", None))
            return [], path
        return [], scan.result()
    finally:
        page.remove_listener("download", capture)
        direct.cancel()
        if scan is not None:
            scan.cancel()
            await asyncio.gather(scan, return_exceptions=True)


async def _download_gstr2b_json_files(
    session,
    io_context: ReturnIOContext,
    target_dir: Path,
) -> list[Path]:
    period = str(session._current_period or "").strip()
    staging_raw_dir = build_staging_raw_dir(target_dir, period)
    staging_raw_dir.mkdir(parents=True, exist_ok=True)

    try:
        await session.set_browser_download_dir(str(staging_raw_dir))
    except Exception as e:
        logger.debug(f"[GSTR-2B] Could not set browser download dir: {e}")

    try:
        row_specs = await extract_visible_json_download_rows(session.page)
        captured_file = None
        if not row_specs:
            row_specs, captured_file = await _capture_generated_json(
                session.page, io_context, staging_raw_dir, period,
            )
        if row_specs:
            downloaded_entries = await _download_visible_rows(
                session, io_context, staging_raw_dir=staging_raw_dir,
                row_specs=row_specs, expected_period=period,
            )
        elif captured_file is not None:
            downloaded_entries = [validate_downloaded_json_part(
                captured_file, expected_period=period, link_label="GSTR-2B JSON",
                expected_gstin=getattr(session, "gstin", "") or "",
            )]
        else:
            reason = await _detect_gstr2b_unavailable_reason(session.page)
            if reason:
                _record_gstr2b_unavailable_period(period, reason)
                logger.info(f"[GSTR-2B] {period} unavailable for JSON download: {reason}")
                return []
            raise RuntimeError("GST did not provide a GSTR-2B JSON download or any download links.")

        description = validate_downloaded_json_set(downloaded_entries, expected_period=period)
        if description.get("reason") == "full_single_file" and len(downloaded_entries) == 1:
            single_entry = downloaded_entries[0]
            source_path = Path(single_entry["path"])
            final_path = target_dir / source_path.name
            source_path.replace(final_path)
            logger.info(f"[GSTR-2B] Saved single JSON to: {final_path}")
            return [final_path]

        raw_dir = promote_raw_json_download_set(
            base_dir=target_dir,
            period=period,
            staging_raw_dir=staging_raw_dir,
        )
        saved_paths = [raw_dir / Path(entry["path"]).name for entry in downloaded_entries]
        logger.info(f"[GSTR-2B] Saved raw split JSON set to: {raw_dir}")
        return saved_paths
    finally:
        cleanup_path(staging_raw_dir)


async def _download_visible_rows(
    session,
    io_context: ReturnIOContext,
    *,
    staging_raw_dir: Path,
    row_specs: list[tuple[int, str]],
    expected_period: str,
) -> list[dict]:
    downloaded_entries: list[dict] = []
    failed_labels: list[str] = []

    for row_index, label in row_specs:
        try:
            downloaded_entries.append(
                await _download_single_json_link(
                    session,
                    io_context,
                    row_index=row_index,
                    link_label=label,
                    target_dir=staging_raw_dir,
                    expected_period=expected_period,
                )
            )
        except Exception as exc:
            logger.error(f"[GSTR-2B] Failed JSON row '{label}': {exc}")
            failed_labels.append(label)

    if failed_labels:
        joined = ", ".join(failed_labels)
        raise RuntimeError(
            f"GSTR-2B JSON download incomplete. Failed link(s): {joined}"
        )

    if len(downloaded_entries) != len(row_specs):
        raise RuntimeError(
            "GSTR-2B JSON download incomplete: downloaded file count did not match visible link count"
        )

    split_entries = [
        entry for entry in downloaded_entries
        if is_gstr2b_portal_split_json_name(str(Path(entry["path"]).name))
    ]
    non_split_entries = [entry for entry in downloaded_entries if entry not in split_entries]
    if split_entries and non_split_entries:
        raise RuntimeError("GSTR-2B JSON download returned mixed full and split files")
    return downloaded_entries


async def _download_single_gstr2b_file(
    session,
    io_context: ReturnIOContext,
    target_dir: Path,
    *,
    format_type: str,
) -> Path | None:
    try:
        await session.set_browser_download_dir(str(target_dir))
    except Exception as e:
        logger.debug(f"[GSTR-2B] Could not set browser download dir: {e}")

    before_names: set[str] = set()
    try:
        before_names = {p.name for p in target_dir.iterdir() if p.is_file()}
    except Exception:
        before_names = set()

    page = session.page
    if page is None or page.is_closed():
        raise RuntimeError("The GST GSTR-2B tab closed. Reconnect to GST and retry.")

    try:
        async with page.expect_download(timeout=30000) as download_info:
            await click_generate_button(page, format_type=format_type)
            download = await download_info.value

            suggested: Optional[str] = None
            try:
                suggested = download.suggested_filename
            except Exception:
                pass

            filename = sanitize_filename(suggested or fallback_filename(format_type, session._current_period))
            filepath = target_dir / filename
            await io_context.save_playwright_download(download, filepath, getattr(download, "url", None))

            if not io_context.validate_download_identity(
                filepath,
                return_type="GSTR2B",
                format_type=format_type,
                expected_period=session._current_period,
                suggested_filename=suggested,
                download_url=None,
            ):
                cleanup_path(filepath)
                raise RuntimeError(
                    f"Downloaded file failed GSTR2B {format_type} identity validation"
                )
            return filepath
    except DownloadStorageFullError:
        raise
    except Exception as e:
        logger.warning(
            f"[GSTR-2B] expect_download/save_as failed, attempting folder-detect fallback: {e}"
        )
        suffixes = (".json",) if format_type.lower() == "json" else (".xlsx", ".xls")
        fallback_file = await io_context.wait_for_new_downloaded_file(
            target_dir=target_dir,
            before_names=before_names,
            suffixes=suffixes,
            timeout_sec=25.0,
        )
        if fallback_file and io_context.validate_download_identity(
            fallback_file,
            return_type="GSTR2B",
            format_type=format_type,
            expected_period=session._current_period,
        ):
            logger.info(f"[GSTR-2B] Fallback detected and validated: {fallback_file}")
            return fallback_file
        reason = await _detect_gstr2b_unavailable_reason(page)
        if reason:
            period = str(getattr(session, "_current_period", "") or "").strip()
            _record_gstr2b_unavailable_period(period, reason)
            logger.info(
                f"[GSTR-2B] {period or 'unknown period'} unavailable for {format_type} download: {reason}"
            )
            return None
        raise RuntimeError(f"Could not start {format_type} download for GSTR2B: {e}")
