from __future__ import annotations

from Application.sidecar.config import resolve_default_download_dir

import asyncio
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable

from loguru import logger
from playwright.async_api import BrowserContext, Page

from Incometax.ais_tis import download_ais_tis
from Incometax.errors import IncomeTaxPartialDownloadError, full_exception_detail, safe_exception_detail
from Incometax.form26as import download_26as
from Incometax.itrecover import recover_if_itr_file_return_page, recover_via_dashboard_button
from Incometax.models import IncomeTaxBasicDataItem, IncomeTaxDownloadedFile
from Incometax.prefill import download_prefill
from Incometax.prefill_password import decrypt_ais_tis_folder, extract_prefill_dob, extract_prefill_password, extract_password_protected_zip
from Incometax.portal_helpers import AIS_HOST, TRACES_HOST
from Incometax.selector_diagnostics import capture_failure_artifacts, log_module_event

PAN_PATTERN = re.compile(r"^[A-Z]{5}\d{4}[A-Z]$")
BASIC_DATA_ITEM_TIMEOUT_SECONDS = 420
BASIC_DATA_ITEM_ATTEMPTS = 3
NON_RETRYABLE_SKIP_MARKERS = (
    "traces website is down under maintenance",
    "ais portal reports a network issue",
)


@dataclass
class BasicDataDownloadResult:
    state: str = "completed"
    message: str = "Income Tax basic data downloaded."
    files: list[IncomeTaxDownloadedFile] = field(default_factory=list)

    def require_manual_action(self, message: str) -> None:
        self.state = "manual_action_required"
        self.message = message


@dataclass(frozen=True)
class BasicDataDownloadContext:
    page: Page
    browser_context: BrowserContext
    pan: str
    assessment_year: str
    output_root: Path
    launch_style: str = "unknown"
    browser_name: str = "unknown"
    headless: bool | None = None
    post_processing_tasks: list[asyncio.Task[IncomeTaxDownloadedFile | list[IncomeTaxDownloadedFile] | None]] = field(default_factory=list)
    post_processing_keys: set[str] = field(default_factory=set)
    prefill_files: list[IncomeTaxDownloadedFile] = field(default_factory=list)

    def folder_for(self, category: str) -> Path:
        folder = self.output_root / self.pan / "IncomeTax" / self.assessment_year / category
        folder.mkdir(parents=True, exist_ok=True)
        return folder


def normalize_pan(value: str) -> str:
    pan = re.sub(r"[^A-Za-z0-9]", "", value or "").upper()
    if not PAN_PATTERN.match(pan):
        raise ValueError("Income Tax PAN is unavailable for the active session.")
    return pan


def default_output_root() -> Path:
    return resolve_default_download_dir()


async def download_basic_data(
    *,
    page: Page,
    browser_context: BrowserContext,
    pan: str,
    assessment_year: str,
    items: list[IncomeTaxBasicDataItem],
    progress_callback: Callable[[str, int], None] | None = None,
    launch_style: str = "unknown",
    browser_name: str = "unknown",
    headless: bool | None = None,
) -> BasicDataDownloadResult:
    ctx = BasicDataDownloadContext(
        page=page,
        browser_context=browser_context,
        pan=normalize_pan(pan),
        assessment_year=assessment_year,
        output_root=default_output_root(),
        launch_style=launch_style,
        browser_name=browser_name,
        headless=headless,
    )
    result = BasicDataDownloadResult()
    failures: list[str] = []
    logger.info("Income Tax basic data selected items: {}", ", ".join(_item_label(item) for item in items))
    _report(progress_callback, "Selected items: " + ", ".join(_item_label(item) for item in items), 5)

    total_items = max(1, len(items))
    itr_recovered_once = False
    for index, item in enumerate(items, start=1):
        label = _item_label(item)
        before_count = len(result.files)
        logger.info("Income Tax basic data item started: {}", label)
        base_percent = 10 + round((index - 1) * 75 / total_items)
        _report(progress_callback, f"{label} | Starting", base_percent)
        if not itr_recovered_once:
            recovered = await recover_if_itr_file_return_page(
                ctx.page,
                reason="post-login ITR filing page",
                expected_pan=ctx.pan,
            )
            if recovered:
                itr_recovered_once = True
                _report(progress_callback, f"{label} | Recovered Income Tax dashboard", base_percent)
        await log_module_event(ctx, module=str(item), event="start")
        last_error: Exception | None = None
        for attempt in range(1, BASIC_DATA_ITEM_ATTEMPTS + 1):
            try:
                downloaded_files = await _run_item(ctx, item)
                result.files.extend(downloaded_files)
                if item == "prefill":
                    ctx.prefill_files.extend(file for file in downloaded_files if file.kind == "prefill_json")
                _schedule_available_post_processing(ctx, result.files)
                logger.info("Income Tax basic data item completed: {} ({} file(s))", label, len(result.files) - before_count)
                await log_module_event(
                    ctx,
                    module=str(item),
                    event="success",
                    file_count=len(result.files) - before_count,
                )
                _report(
                    progress_callback,
                    f"{label} | Completed ({len(result.files) - before_count} file(s))",
                    10 + round(index * 75 / total_items),
                )
                break
            except IncomeTaxPartialDownloadError as exc:
                result.files.extend(exc.files)
                _schedule_available_post_processing(ctx, result.files)
                detail = str(exc) or "selected files did not download"
                failures.append(f"{label}: {detail}")
                logger.warning(
                    "Income Tax basic data item '{}' partially completed: {} file(s), {}",
                    item,
                    len(exc.files),
                    detail,
                )
                await log_module_event(
                    ctx,
                    module=str(item),
                    event="failure",
                    file_count=len(exc.files),
                    failure_bucket=detail,
                )
                _report(
                    progress_callback,
                    f"{label} | Partial: {detail}",
                    10 + round(index * 75 / total_items),
                )
                break
            except Exception as exc:
                last_error = exc
                detail = safe_exception_detail(exc)
                skip_reason = _non_retryable_skip_reason(exc)
                logger.warning(
                    "Income Tax basic data item '{}' attempt {}/{} failed: type={} bucket={} raw={}",
                    item,
                    attempt,
                    BASIC_DATA_ITEM_ATTEMPTS,
                    type(exc).__name__,
                    detail,
                    full_exception_detail(exc),
                )
                if skip_reason:
                    await _recover_item_context(ctx, item, attempt)
                    artifact_dir = await capture_failure_artifacts(ctx, module=str(item))
                    await log_module_event(
                        ctx,
                        module=str(item),
                        event="skipped",
                        file_count=len(result.files) - before_count,
                        failure_bucket=skip_reason,
                        artifact_dir=artifact_dir,
                    )
                    failures.append(f"{label}: {skip_reason}")
                    _report(progress_callback, f"{label} | Skipped: {skip_reason}", 10 + round(index * 75 / total_items))
                    break
                if attempt < BASIC_DATA_ITEM_ATTEMPTS:
                    _report(progress_callback, f"{label} | Retrying after {detail or type(exc).__name__}", base_percent)
                    await _recover_item_context(ctx, item, attempt)
                    continue

                artifact_dir = await capture_failure_artifacts(ctx, module=str(item))
                await log_module_event(
                    ctx,
                    module=str(item),
                    event="failure",
                    file_count=len(result.files) - before_count,
                    failure_bucket=detail or type(exc).__name__,
                    artifact_dir=artifact_dir,
                )
                failures.append(label)
                _report(progress_callback, f"{label} | Failed: {detail or type(exc).__name__}", 10 + round(index * 75 / total_items))
        if last_error is not None and any(failure == label for failure in failures):
            logger.warning("Income Tax basic data item '{}' exhausted retries.", item)

        if any(file.kind == "ais_json_manual_required" for file in result.files):
            result.state = "partial" if len(result.files) > 1 else "manual_action_required"
            result.message = "AIS JSON requires captcha completion in the browser; PDFs were downloaded where possible."

    if "ais_tis" in items and "prefill" in items:
        ais_tis_files = [file for file in result.files if file.kind in {"ais_pdf", "tis_pdf"}]
        prefill_file = next((file for file in result.files if file.kind == "prefill_json"), None)
        if ais_tis_files and prefill_file is not None:
            try:
                _report(progress_callback, "Removing AIS/TIS PDF password", 90)
                password = extract_prefill_password(prefill_file.path)
                decrypt_ais_tis_folder(prefill_file.path.parent.parent / "AIS_TIS", password)
                _report(progress_callback, "AIS/TIS PDF password removed", 95)
            except Exception as exc:
                logger.warning("Income Tax AIS/TIS password removal skipped: {}", type(exc).__name__)

    result.files.extend(await _collect_post_processing_files(ctx, progress_callback))

    if failures:
        failure_label = "Failed/skipped" if any("skipped." in failure.lower() for failure in failures) else "Failed"
        if result.files:
            result.state = "partial"
            result.message = f"Income Tax basic data partially downloaded. {failure_label}: {', '.join(failures)}."
        else:
            result.state = "manual_action_required"
            result.message = f"Income Tax portal did not complete selected downloads. {failure_label}: {', '.join(failures)}."

    return result


def _report(callback: Callable[[str, int], None] | None, message: str, percent: int) -> None:
    if callback is not None:
        callback(message, max(0, min(100, int(percent))))


def _schedule_available_post_processing(
    ctx: BasicDataDownloadContext,
    files: list[IncomeTaxDownloadedFile],
) -> None:
    zip_file = next((file for file in files if file.kind == "26as_text" and file.path.suffix.lower() == ".zip"), None)
    prefill_file = next((file for file in files if file.kind == "prefill_json"), None)
    if zip_file is None or prefill_file is None:
        return
    key = f"26as_zip_extract:{zip_file.path}"
    if key in ctx.post_processing_keys:
        return
    ctx.post_processing_keys.add(key)

    async def _extract() -> list[IncomeTaxDownloadedFile]:
        try:
            extracted_paths = await asyncio.to_thread(_extract_26as_zip, zip_file.path, prefill_file.path)
            logger.info("Income Tax 26AS: ZIP extracted ({} file(s))", len(extracted_paths))
            return [
                IncomeTaxDownloadedFile(
                    kind="26as_text_extracted",
                    filename=path.name,
                    path=path,
                )
                for path in extracted_paths
            ]
        except Exception as exc:
            logger.warning("Income Tax 26AS: ZIP extraction skipped: {}", full_exception_detail(exc))
            return []

    ctx.post_processing_tasks.append(asyncio.create_task(_extract()))


def _extract_26as_zip(zip_path: Path, prefill_path: Path) -> list[Path]:
    dob = extract_prefill_dob(prefill_path)
    return extract_password_protected_zip(zip_path, dob)


async def _run_item(ctx: BasicDataDownloadContext, item: IncomeTaxBasicDataItem) -> list[IncomeTaxDownloadedFile]:
    try:
        await ctx.page.bring_to_front()
    except Exception:
        pass
    if item == "26as":
        ctx_result = await asyncio.wait_for(download_26as(ctx), timeout=BASIC_DATA_ITEM_TIMEOUT_SECONDS)
    elif item == "ais_tis":
        ctx_result = await asyncio.wait_for(download_ais_tis(ctx), timeout=BASIC_DATA_ITEM_TIMEOUT_SECONDS)
    elif item == "prefill":
        ctx_result = await asyncio.wait_for(download_prefill(ctx), timeout=BASIC_DATA_ITEM_TIMEOUT_SECONDS)
    else:
        ctx_result = []
    return list(ctx_result)


async def _collect_post_processing_files(
    ctx: BasicDataDownloadContext,
    progress_callback: Callable[[str, int], None] | None,
) -> list[IncomeTaxDownloadedFile]:
    if not ctx.post_processing_tasks:
        return []
    _report(progress_callback, "Finishing downloaded file processing", 96)
    files: list[IncomeTaxDownloadedFile] = []
    for task in list(ctx.post_processing_tasks):
        try:
            item = await task
        except Exception as exc:
            logger.warning("Income Tax downloaded file processing skipped: {}", full_exception_detail(exc))
            continue
        if item is None:
            continue
        if isinstance(item, list):
            files.extend(item)
        else:
            files.append(item)
    ctx.post_processing_tasks.clear()
    ctx.post_processing_keys.clear()
    if files:
        _report(progress_callback, f"Generated {len(files)} derived file(s)", 98)
    return files


async def _recover_item_context(ctx: BasicDataDownloadContext, item: IncomeTaxBasicDataItem, attempt: int) -> None:
    host = TRACES_HOST if item == "26as" else AIS_HOST if item == "ais_tis" else ""
    if host:
        for page in list(getattr(ctx.browser_context, "pages", []) or []):
            try:
                if page != ctx.page and host in str(page.url or "") and not page.is_closed():
                    await page.close()
            except Exception:
                continue
    try:
        await ctx.page.bring_to_front()
        await ctx.page.keyboard.press("Escape")
    except Exception:
        pass
    if attempt >= 1:
        try:
            recovered = await recover_via_dashboard_button(
                ctx.page,
                reason=f"{_item_label(item)} attempt {attempt} recovery",
                expected_pan=ctx.pan,
            )
            if recovered:
                return
        except Exception as exc:
            logger.warning("Income Tax dashboard recovery failed after {} attempt {}: {}", item, attempt, type(exc).__name__)
    await asyncio.sleep(min(3.0, 0.75 * attempt))


def _non_retryable_skip_reason(exc: BaseException) -> str:
    raw = full_exception_detail(exc).lower()
    if any(marker in raw for marker in NON_RETRYABLE_SKIP_MARKERS):
        if "ais portal reports a network issue" in raw:
            return "AIS portal reports a network issue. AIS/TIS skipped."
        return "TRACES website is down under maintenance. 26AS skipped."
    return ""


def _item_label(item: IncomeTaxBasicDataItem) -> str:
    if item == "26as":
        return "26AS"
    if item == "ais_tis":
        return "AIS & TIS"
    if item == "prefill":
        return "Prefill JSON"
    return str(item)
