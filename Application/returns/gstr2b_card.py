import asyncio
from typing import Optional

from loguru import logger


async def click_download_within_gstr2b_card(
    session, format_type: str = "excel"
) -> tuple[bool, Optional[str], Optional[str]]:
    self = session
    if not self.page:
        raise RuntimeError("Browser not started. Call start() first.")

    try:
        scope_xpath = (
            '//*[contains(.,"Auto - drafted ITC Statement") and contains(.,"GSTR2B")][1]'
        )
        scope = self.page.locator(f"xpath={scope_xpath}").first

        if await scope.count() == 0:
            inv = self.page.locator(
                'p.inv:has-text("Auto - drafted ITC Statement")'
            ).first
            if await inv.count() > 0:
                scope = inv.locator("xpath=ancestor::div[1]")

            if not scope or await scope.count() == 0:
                logger.debug("Could not find GSTR2B card scope for scoped click")
                return False, None, None

        candidates = [
            './/p[@class="inv" and contains(.,"Auto - drafted ITC Statement")]/following::button[contains(.,"Download")][1]',
            './/button[contains(.,"Download")]',
            './/a[contains(.,"Download")]',
            './/button[contains(text(),"Download")]',
        ]

        for sel in candidates:
            try:
                locator = scope.locator(f"xpath={sel}")
                cnt = await locator.count()
                logger.info(
                    f"Scoped selector {sel} matched {cnt} element(s) in GSTR2B card"
                )

                if cnt == 0:
                    continue

                try:
                    await locator.first.click(timeout=8000)
                    logger.info(f"Clicked scoped selector (normal): {sel}")
                    return True, sel, "normal"
                except Exception as e_normal:
                    logger.debug(f"Normal click failed for {sel}: {e_normal}")
                    try:
                        await locator.first.scroll_into_view_if_needed()
                        await asyncio.sleep(0.2)
                        await locator.first.click(timeout=8000)
                        logger.info(f"Clicked scoped selector (scroll+click): {sel}")
                        return True, sel, "scroll_click"
                    except Exception as e_scroll:
                        logger.debug(f"Scroll+click failed for {sel}: {e_scroll}")
                        try:
                            await locator.first.click(force=True, timeout=8000)
                            logger.info(f"Clicked scoped selector (force): {sel}")
                            return True, sel, "force_click"
                        except Exception as e_force:
                            logger.debug(f"Force click failed for {sel}: {e_force}")
                            try:
                                await self.page.evaluate(
                                    "el => el.click()", locator.first
                                )
                                logger.info(f"Clicked scoped selector (js): {sel}")
                                return True, sel, "js_click"
                            except Exception as e_js:
                                logger.debug(f"JS click failed for {sel}: {e_js}")
                                continue

            except Exception as e:
                logger.debug(f"Error testing scoped selector {sel}: {e}")
                continue

        return False, None, None

    except Exception as e:
        logger.exception(f"Error in scoped GSTR2B card click helper: {e}")
        return False, None, None
