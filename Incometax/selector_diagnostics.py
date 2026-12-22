from __future__ import annotations

from Application.storage_paths import logs_root

from datetime import datetime
from collections.abc import Awaitable, Callable
from pathlib import Path
import re

from loguru import logger
from playwright.async_api import BrowserContext, Page

from Incometax.portal_helpers import click_when_ready

PAN_RE = re.compile(r"\b[A-Z]{5}\d{4}[A-Z]\b")
LONG_QUERY_VALUE_RE = re.compile(r"([?&][A-Za-z0-9_]*=)[A-Za-z0-9%._~+\-/=]{30,}")
PASSWORD_VALUE_RE = re.compile(r"(?i)(password[\"'\s:=]+)[^\"'<\s]+")


def diagnostic_mode(headless: bool | None) -> str:
    if headless is True:
        return "headless"
    if headless is False:
        return "headed"
    return "unknown"


async def page_diagnostic_snapshot(page: Page | object) -> tuple[str, str]:
    url = ""
    title = ""
    try:
        url = str(getattr(page, "url", "") or "")
    except Exception:
        url = "<unreadable>"
    try:
        title_method = getattr(page, "title", None)
        if callable(title_method):
            title = str(await title_method())
    except Exception:
        title = "<unreadable>"
    return _redact(url), _redact(title)


async def log_module_event(
    ctx: object,
    *,
    module: str,
    event: str,
    file_count: int = 0,
    failure_bucket: str = "",
    selector_index: int | str = "",
    artifact_dir: Path | None = None,
) -> None:
    page = getattr(ctx, "page", None)
    url, title = await page_diagnostic_snapshot(page)
    logger.info(
        "Income Tax diagnostics event={} module={} launch_style={} browser={} mode={} url={} title={} "
        "file_count={} failure_bucket={} selector_index={} artifact_dir={}",
        event,
        module,
        str(getattr(ctx, "launch_style", "") or "unknown"),
        str(getattr(ctx, "browser_name", "") or "unknown"),
        diagnostic_mode(getattr(ctx, "headless", None)),
        url,
        title,
        int(file_count or 0),
        failure_bucket,
        selector_index,
        str(artifact_dir or ""),
    )


async def capture_failure_artifacts(ctx: object, *, module: str) -> Path | None:
    page = getattr(ctx, "page", None)
    if page is None or not hasattr(page, "locator"):
        return None

    stamp = datetime.now().strftime("%Y%m%d-%H%M%S-%f")
    folder = logs_root() / "income-tax" / "diagnostics" / f"{stamp}-{_safe_slug(module)}"
    folder.mkdir(parents=True, exist_ok=True)

    body_text = ""
    try:
        body_text = await page.locator("body").inner_text(timeout=2_000)
    except Exception:
        body_text = ""

    try:
        content = await page.content()
        (folder / "page.html").write_text(_redact(content), encoding="utf-8")
    except Exception as exc:
        (folder / "html_error.txt").write_text(type(exc).__name__, encoding="utf-8")

    if not PAN_RE.search(str(body_text or "").upper()):
        try:
            await page.screenshot(path=str(folder / "page.png"), full_page=True)
        except Exception as exc:
            (folder / "screenshot_error.txt").write_text(type(exc).__name__, encoding="utf-8")
    else:
        (folder / "screenshot_skipped.txt").write_text(
            "Screenshot skipped because page text contained a PAN-like identifier.",
            encoding="utf-8",
        )
    return folder


async def describe_open_pages(context: BrowserContext) -> str:
    pages: list[str] = []
    for index, page in enumerate(context.pages):
        try:
            pages.append(f"[{index}] {_redact(page.url or 'about:blank')} closed={page.is_closed()}")
        except Exception:
            pages.append(f"[{index}] <unreadable>")
    return "; ".join(pages) or "<no pages>"


async def click_first_available(page: Page, selectors: list, description: str) -> None:
    await click_first_visible_enabled(
        page,
        selectors,
        description,
        failure_message=f"Income Tax portal did not show {description}.",
    )


async def click_first_visible_enabled(
    page: Page,
    selectors: list,
    description: str,
    *,
    attempts: int = 1,
    wait_ms: int = 0,
    before_attempt: Callable[[], Awaitable[None]] | None = None,
    wait_domcontentloaded: bool = False,
    failure_message: str | None = None,
) -> None:
    states: list[str] = []
    for attempt in range(1, attempts + 1):
        if before_attempt is not None:
            await before_attempt()
        for index, locator in enumerate(selectors):
            target = locator.first
            try:
                count = await target.count()
                visible = await target.is_visible() if count else False
                enabled = await target.is_enabled() if count and visible else False
                states.append(f"attempt={attempt} selector=#{index} count={count} visible={visible} enabled={enabled}")
                if count and visible and enabled:
                    logger.info("Income Tax portal click candidate: {} matched selector #{}", description, index)
                    logger.info(
                        "Income Tax diagnostics event=selector_match module=selector description={} selector_index={} url={}",
                        description,
                        index,
                        _redact(str(getattr(page, "url", "") or "")),
                    )
                    await click_when_ready(page, target, description, timeout_ms=5_000, flaky=True)
                    if wait_domcontentloaded:
                        await page.wait_for_load_state("domcontentloaded", timeout=15_000)
                    return
            except Exception as exc:
                states.append(f"attempt={attempt} selector=#{index} error={type(exc).__name__}: {str(exc) or '<empty>'}")
        if wait_ms:
            await page.wait_for_timeout(wait_ms)
    message = failure_message or f"Income Tax portal did not show an enabled {description}."
    raise RuntimeError(f"{message} Selector states: {' | '.join(states)}")


def _redact(text: str) -> str:
    redacted = PAN_RE.sub("<PAN>", str(text or ""))
    redacted = LONG_QUERY_VALUE_RE.sub(r"\1<redacted>", redacted)
    redacted = PASSWORD_VALUE_RE.sub(r"\1<redacted>", redacted)
    return redacted


def _safe_slug(value: str) -> str:
    return re.sub(r"[^A-Za-z0-9_.-]+", "_", str(value or "module")).strip("_") or "module"
