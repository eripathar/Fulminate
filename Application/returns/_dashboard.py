from __future__ import annotations

import asyncio

from loguru import logger

from Application.browser_core.portal_health import safe_action


async def set_period_and_search(session, financial_year, quarter, period):
    """Set period selection and search for returns using MCP-discovered selectors."""
    self = session
    logger.info(f"Setting period: FY={financial_year}, Q={quarter}, Period={period}")

    def _normalize_token(text: str) -> str:
        return "".join(ch for ch in (text or "").lower() if ch.isalnum())

    def _quarter_alias_tokens(qtr: str) -> list[str]:
        q = _normalize_token(qtr)
        aliases = {
            "q1": ["q1", "quarter1", "aprjun", "apriljune"],
            "q2": ["q2", "quarter2", "julsep", "julyseptember"],
            "q3": ["q3", "quarter3", "octdec", "octoberdecember"],
            "q4": ["q4", "quarter4", "janmar", "januarymarch"],
        }
        return aliases.get(q, [q])

    async def _select_option_by_alias_tokens(selector: str, tokens: list[str]) -> bool:
        try:
            options = await self.page.eval_on_selector_all(
                f"{selector} option",
                "els => els.map(el => ({ value: (el.value || '').trim(), label: (el.textContent || '').trim() }))",
            )
        except Exception:
            return False

        for opt in options or []:
            value = _normalize_token(opt.get("value", ""))
            label = _normalize_token(opt.get("label", ""))
            merged = f"{value}{label}"
            if any(tok and tok in merged for tok in tokens):
                try:
                    await self.page.select_option(selector, value=opt.get("value", ""), timeout=5000)
                    logger.info(
                        f"Quarter set via alias matching: selector={selector}, value={opt.get('value','')}, label={opt.get('label','')}"
                    )
                    return True
                except Exception:
                    continue

        return False

    async def _get_selected_option_text(selector: str) -> str:
        try:
            return await self.page.eval_on_selector(
                selector,
                "el => { const i = el.selectedIndex; return (i >= 0 && el.options && el.options[i]) ? (el.options[i].textContent || '').trim() : ''; }",
            )
        except Exception:
            return ""

    async def _wait_for_returns_results() -> None:
        try:
            await self.page.wait_for_load_state("networkidle", timeout=8000)
        except Exception as net_err:
            logger.debug(f"Returns search networkidle fallback: {net_err}")
            try:
                await self.page.wait_for_load_state("domcontentloaded", timeout=4000)
            except Exception as dom_err:
                logger.debug(f"Returns search domcontentloaded fallback: {dom_err}")

        result_selectors = [
            'xpath=//p[@class="inv" and contains(.,"Auto - drafted ITC Statement")]',
            'xpath=//div[@data-ng-if="x.return_ty==\'GSTR1\'"]',
            'xpath=//div[@data-ng-if="x.return_ty==\'GSTR3B\'"]',
            'text="Nil return for GSTR-1"',
        ]
        for _ in range(16):
            for selector in result_selectors:
                try:
                    if await self.page.locator(selector).count() > 0:
                        return
                except Exception:
                    continue
            await asyncio.sleep(0.25)

    async def _apply_period_selection() -> None:
        if financial_year:
            fy_selectors = [
                'select[name="fin"]',
                'select:first-of-type',
            ]

            fy_set = False
            fy_selector_used = None
            for selector in fy_selectors:
                if fy_set:
                    break
                current_fy = await _get_selected_option_text(selector)
                if current_fy and financial_year in current_fy:
                    logger.info(f"Financial Year already set to: {financial_year} (selector={selector}), skipping")
                    fy_set = True
                    fy_selector_used = selector
                    break
                for match_kwargs in (
                    {"label": financial_year},
                    {"value": financial_year},
                ):
                    try:
                        await self.page.select_option(selector, timeout=5000, **match_kwargs)
                        logger.info(f"Financial Year set to: {financial_year} (selector={selector}, match={match_kwargs})")
                        fy_set = True
                        fy_selector_used = selector
                        break
                    except Exception as e:
                        logger.debug(f"Failed with FY selector {selector} {match_kwargs}: {e}")

            if not fy_set:
                raise RuntimeError(f"Could not set Financial Year to: {financial_year}")
            if fy_selector_used is None:
                raise RuntimeError("Financial Year selector resolution failed")

            selected_fy = await _get_selected_option_text(fy_selector_used)
            if financial_year not in selected_fy:
                raise RuntimeError(
                    f"Financial Year mismatch after selection (expected '{financial_year}', got '{selected_fy or 'unknown'}')"
                )

        if quarter:
            quarter_selectors = [
                'select[name="quarter"]',
                'select:nth-of-type(2)',
            ]

            qt_set = False
            quarter_selector_used = None
            for selector in quarter_selectors:
                if qt_set:
                    break
                for match_kwargs in (
                    {"label": quarter},
                    {"value": quarter},
                ):
                    try:
                        await self.page.select_option(selector, timeout=5000, **match_kwargs)
                        logger.info(f"Quarter set to: {quarter} (selector={selector})")
                        qt_set = True
                        quarter_selector_used = selector
                        break
                    except Exception as e:
                        logger.debug(f"Failed with Quarter selector {selector} {match_kwargs}: {e}")

                if not qt_set:
                    tokens = _quarter_alias_tokens(quarter)
                    if await _select_option_by_alias_tokens(selector, tokens):
                        qt_set = True
                        quarter_selector_used = selector

            if not qt_set:
                raise RuntimeError(f"Could not set Quarter to: {quarter}")
            if quarter_selector_used is None:
                raise RuntimeError("Quarter selector resolution failed")

            selected_quarter = await _get_selected_option_text(quarter_selector_used)
            selected_norm = _normalize_token(selected_quarter)
            if not any(tok in selected_norm for tok in _quarter_alias_tokens(quarter)):
                raise RuntimeError(
                    f"Quarter mismatch after selection (expected '{quarter}', got '{selected_quarter or 'unknown'}')"
                )

        if period:
            period_selectors = [
                'select[name="mon"]',
                'select:nth-of-type(3)',
            ]

            pd_set = False
            period_selector_used = None
            for selector in period_selectors:
                if pd_set:
                    break
                current_period = await _get_selected_option_text(selector)
                if current_period and period.lower() in current_period.lower():
                    logger.info(f"Period already set to: {period} (selector={selector}), skipping")
                    pd_set = True
                    period_selector_used = selector
                    break
                for match_kwargs in (
                    {"label": period},
                    {"value": period},
                ):
                    try:
                        await self.page.select_option(selector, timeout=5000, **match_kwargs)
                        logger.info(f"Period set to: {period} (selector={selector})")
                        pd_set = True
                        period_selector_used = selector
                        break
                    except Exception as e:
                        logger.debug(f"Failed with Period selector {selector} {match_kwargs}: {e}")

            if not pd_set:
                raise RuntimeError(f"Could not set Period to: {period}")
            if period_selector_used is None:
                raise RuntimeError("Period selector resolution failed")

            selected_period = await _get_selected_option_text(period_selector_used)
            if period.lower() not in selected_period.lower():
                raise RuntimeError(
                    f"Period mismatch after selection (expected '{period}', got '{selected_period or 'unknown'}')"
                )

    async def _click_search_once() -> None:
        search_selectors = [
            'button:has-text("Search")',
            'input[type="submit"][value*="Search"]',
            'button[type="submit"]',
            'button:near(select):has-text("Search")',
        ]

        for selector in search_selectors:
            try:
                await self.page.click(selector, timeout=10000)
                logger.info(f"Search clicked with selector: {selector}")
                await _wait_for_returns_results()
                return
            except Exception as e:
                logger.debug(f"Failed with search selector {selector}: {e}")

        raise RuntimeError("Could not find Search button")

    async def _restore_returns_for_retry() -> None:
        await self.navigate_to_returns(force_full=True)

    async def _run_search_flow() -> None:
        await _apply_period_selection()
        await _click_search_once()
        logger.info("Search completed, returns loaded")

        try:
            gstr2b_card = self.page.locator('//p[@class="inv" and contains(.,"Auto - drafted ITC Statement")]').first
            if await gstr2b_card.count() > 0:
                logger.info("GSTR2B card detected immediately after search")
        except Exception:
            pass

    try:
        await safe_action(
            self,
            _run_search_flow,
            label="returns search",
            retries=2,
            settle_timeout_ms=8000,
            before_retry=_restore_returns_for_retry,
        )
    except Exception as e:
        logger.error(f"Error setting period and searching: {e}")
        raise
