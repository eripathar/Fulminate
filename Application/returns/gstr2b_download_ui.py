from __future__ import annotations

import asyncio

from loguru import logger

from Application.browser_core.portal_health import ensure_portal_healthy
from Application.returns.gstr2b_download_support import assert_period_state_set


async def open_gstr2b_download_page(session, *, format_type: str) -> None:
    self = session
    scoped_selector = None
    scoped_click_method = None
    xpath_selector_used = None
    xpath_click_method = None

    try:
        from Application.returns import gstr2b_browser as browser_module

        try:
            scoped_clicked, scoped_selector, scoped_click_method = (
                await browser_module.click_download_within_gstr2b_card(
                    self, format_type=format_type
                )
            )
            scoped_used = bool(scoped_clicked)
            if scoped_used:
                logger.info(
                    f"Scoped GSTR2B card click succeeded - selector={scoped_selector} "
                    f"method={scoped_click_method}"
                )
        except Exception as sc_e:
            logger.debug(f"Scoped card click raised exception: {sc_e}")
            scoped_used = False

        if not scoped_used:
            xpaths = [
                '//text()[contains(., "GSTR2B")]/ancestor::*[1]//button[contains(text(), "Download")]',
                '//p[@class="inv" and contains(.,"Auto - drafted ITC Statement")]/following::button[contains(.,"Download")][1]',
                '//*[contains(text(), "GSTR2B")]/following::button[contains(.,"Download")][1]',
            ]
            clicked = False
            last_error = None

            for xpath in xpaths:
                try:
                    locator = self.page.locator(xpath)
                    logger.info(f"Trying GSTR2B XPath: {xpath}")
                    try:
                        await locator.first.wait_for(state="visible", timeout=3000)
                    except Exception as wf_err:
                        msg = str(wf_err)
                        if (
                            "Execution context was destroyed" in msg
                            or "page was closed" in msg.lower()
                        ):
                            logger.warning(
                                f"Locator wait interrupted by navigation/close: {msg}"
                            )
                            last_error = wf_err
                            await asyncio.sleep(1)
                            await locator.first.wait_for(state="visible", timeout=2000)
                        else:
                            raise

                    count = await locator.count()
                    logger.info(
                        f"Found {count} matching element(s) for GSTR2B download XPath: {xpath}"
                    )
                    if count <= 0:
                        continue

                    click_attempts = []
                    for method in ("normal", "scroll_click", "force_click", "js_click"):
                        try:
                            if method == "normal":
                                await locator.first.click(timeout=8000)
                            elif method == "scroll_click":
                                await locator.first.scroll_into_view_if_needed()
                                await asyncio.sleep(0.2)
                                await locator.first.click(timeout=8000)
                            elif method == "force_click":
                                await locator.first.click(timeout=8000, force=True)
                            else:
                                await self.page.evaluate(
                                    "element => element.click()",
                                    locator.first,
                                )
                            click_attempts.append(method)
                            clicked = True
                            break
                        except Exception as click_err:
                            last_error = click_err
                            logger.debug(
                                f"{method} failed for xpath {xpath}: {click_err}"
                            )

                    if not clicked:
                        continue

                    xpath_selector_used = xpath
                    xpath_click_method = ",".join(click_attempts) if click_attempts else None
                    break
                except Exception as e:
                    logger.debug(f"XPath attempt failed: {xpath} -> {e}")
                    last_error = e

            if not clicked:
                logger.error(
                    f"GSTR2B download failed using all XPath variants. last_error={repr(last_error)}"
                )
                raise RuntimeError(
                    "Could not find GSTR2B Download button using XPath variants"
                )

    except Exception as exc:
        if self.page is None or self.page.is_closed():
            raise RuntimeError("The GST tab closed. Reconnect to GST and retry.") from exc
        raise RuntimeError("Could not open the GSTR-2B download page.") from exc

    async def _recover_download_page() -> None:
        from Application.returns import gstr2b_browser as browser_module

        assert_period_state_set(self, context="_recover_download_page")
        await self.navigate_to_returns(force_full=True)
        await self.set_period_and_search(
            self._current_fy,
            self._current_quarter,
            self._current_period_label,
        )
        scoped_clicked, _, _ = await browser_module.click_download_within_gstr2b_card(
            self,
            format_type=format_type,
        )
        if not scoped_clicked:
            raise RuntimeError("Could not reopen GSTR2B download page during retry")

    await self.page.wait_for_load_state("networkidle")
    await ensure_portal_healthy(
        self,
        label="gstr2b download page",
        retries=2,
        settle_timeout_ms=8000,
        before_retry=_recover_download_page,
    )

    try:
        await self.page.wait_for_selector(
            'text="Offline Download for GSTR-2B"',
            timeout=5000,
        )
    except Exception:
        logger.warning("May not be on GSTR2B download page, continuing...")

    selector_used = scoped_selector or xpath_selector_used
    click_method_used = scoped_click_method or xpath_click_method
    logger.debug(
        f"[GSTR-2B] download page ready selector={selector_used} "
        f"click_method={click_method_used}"
    )


def generate_selectors(format_type: str) -> list[str]:
    if format_type.lower() == "json":
        return [
            'button:has-text("GENERATE JSON FILE TO DOWNLOAD")',
            'button:has-text("GENERATE JSON FILE")',
            'button:has-text("GENERATE JSON")',
            "xpath=//button[contains(translate(normalize-space(.), 'abcdefghijklmnopqrstuvwxyz', 'ABCDEFGHIJKLMNOPQRSTUVWXYZ'),'GENERATE') and contains(translate(normalize-space(.), 'abcdefghijklmnopqrstuvwxyz', 'ABCDEFGHIJKLMNOPQRSTUVWXYZ'),'JSON')]",
        ]
    return [
        'button:has-text("GENERATE EXCEL FILE TO DOWNLOAD")',
        'button:has-text("GENERATE EXCEL FILE")',
        'button:has-text("GENERATE EXCEL")',
        "xpath=//button[contains(translate(normalize-space(.), 'abcdefghijklmnopqrstuvwxyz', 'ABCDEFGHIJKLMNOPQRSTUVWXYZ'),'GENERATE') and contains(translate(normalize-space(.), 'abcdefghijklmnopqrstuvwxyz', 'ABCDEFGHIJKLMNOPQRSTUVWXYZ'),'EXCEL')]",
    ]


async def click_generate_button(page, *, format_type: str) -> str:
    last_error = None
    for selector in generate_selectors(format_type):
        try:
            locator = page.locator(selector).first
            await locator.wait_for(state="visible", timeout=5000)
        except Exception as e:
            last_error = e
            continue

        for method in ("normal", "force", "js"):
            try:
                if method == "normal":
                    await locator.click(timeout=10000)
                elif method == "force":
                    await locator.click(timeout=10000, force=True)
                else:
                    await page.evaluate("el => el.click()", locator)
                logger.info(
                    f"Clicked generate button using selector={selector}, method={method}"
                )
                return selector
            except Exception as e:
                last_error = e
                continue

    raise RuntimeError(f"Could not click generate {format_type} button: {last_error}")


async def extract_visible_json_download_rows(page) -> list[tuple[int, str]]:
    rows = page.locator("table:visible tr")
    row_count = await rows.count()
    discovered: list[tuple[int, str]] = []

    for row_index in range(row_count):
        row = rows.nth(row_index)
        try:
            link_count = await row.locator(
                'a:has-text("Download here"), button:has-text("Download here")'
            ).count()
        except Exception:
            link_count = 0
        if link_count <= 0:
            continue

        try:
            cells = [
                str(text or "").strip()
                for text in await row.locator("td").all_text_contents()
                if str(text or "").strip()
            ]
        except Exception:
            cells = []

        label = next(
            (
                cell
                for cell in cells
                if "download here" not in cell.lower()
            ),
            "",
        )
        if not label:
            label = f"GSTR-2B file {len(discovered) + 1}"
        discovered.append((row_index, label))

    return discovered


async def wait_for_visible_json_download_rows(
    page,
    timeout_sec: float,
) -> list[tuple[int, str]]:
    deadline = asyncio.get_event_loop().time() + max(1.0, float(timeout_sec))
    while asyncio.get_event_loop().time() < deadline:
        rows = await extract_visible_json_download_rows(page)
        if rows:
            return rows
        await asyncio.sleep(0.5)
    return []
