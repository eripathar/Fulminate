from __future__ import annotations

import asyncio
import re
from dataclasses import asdict, dataclass
from typing import Any

from Application.browser_core.portal_health import ensure_portal_healthy, safe_action
from Application.returns.nil_return_cards import find_settled_return_card


@dataclass(frozen=True)
class Gstr3bNilProbeResult:
    financial_year: str
    period: str
    state: str
    next_action: str
    message: str


@dataclass(frozen=True)
class Gstr3bNilPrepareResult:
    financial_year: str
    period: str
    state: str
    message: str
    declaration_checked: bool = False
    signatory_count: int = 0
    sole_signatory_selected: bool = False
    evc_ready: bool = False

    def as_public_dict(self) -> dict[str, Any]:
        return asdict(self)


GSTR3B_CARD_SELECTORS = (
    'xpath=//div[@data-ng-repeat="x in y.returns"][.//*[normalize-space(.)="GSTR-3B"]]',
    "xpath=//*[contains(normalize-space(.), 'Monthly Return') and not(.//*[contains(normalize-space(.), 'Monthly Return')])]/ancestor::div[@data-ng-repeat='x in y.returns' or contains(@class, 'card') or contains(@class, 'rtn')][1]",
)
PREPARE_ONLINE_SELECTORS = ('button:has-text("Prepare Online")', 'button:has-text("PREPARE ONLINE")')
SIGNATORY_SELECTORS = ("#DscAuth", 'select[name="pandsc"]')


async def _first_visible(root, selectors: tuple[str, ...]):
    for selector in selectors:
        try:
            matches = root.locator(selector)
            for index in range(await matches.count()):
                locator = matches.nth(index)
                if await locator.is_visible():
                    return locator
        except Exception:
            continue
    return None


async def _ensure_authenticated(session) -> None:
    if await session.check_login_status():
        raise RuntimeError("Logged out for good. Log in again before preparing GSTR-3B.")


async def _restore_period(session, financial_year: str, quarter: str, period: str) -> None:
    await session.navigate_to_returns(force_full=True)
    await session.set_period_and_search(financial_year, quarter, period)


async def probe_gstr3b_nil_return(session, *, financial_year: str, quarter: str, period: str) -> Gstr3bNilProbeResult:
    """Report the selected GSTR-3B card state without changing the return."""
    if not getattr(session, "page", None):
        raise RuntimeError("GST portal browser is not available.")
    await _ensure_authenticated(session)

    async def restore_returns() -> None:
        await _restore_period(session, financial_year, quarter, period)

    await ensure_portal_healthy(session, label="gstr3b nil probe start", before_retry=restore_returns)
    await session.navigate_to_returns()
    await session.set_period_and_search(financial_year, quarter, period)
    await ensure_portal_healthy(session, label="gstr3b nil probe period search", before_retry=restore_returns)

    card = await find_settled_return_card(
        session.page,
        GSTR3B_CARD_SELECTORS,
        markers=("STATUS", "FILED", "PREPARE ONLINE", "VIEW GSTR3B", "DOWNLOAD"),
    )
    if card is None:
        return Gstr3bNilProbeResult(financial_year, period, "unavailable", "none", "GSTR-3B card was not available after the period search.")
    text = re.sub(r"\s+", " ", str(await card.inner_text() or "")).strip().upper()
    filed_actions = "VIEW GSTR3B" in text and "DOWNLOAD" in text
    if ("FILED" in text and "NOT FILED" not in text) or filed_actions:
        return Gstr3bNilProbeResult(financial_year, period, "filed", "none", "GSTR-3B is already filed for this period.")
    if "PREPARE ONLINE" in text:
        return Gstr3bNilProbeResult(financial_year, period, "ready", "prepare_online", "GSTR-3B is available to prepare online; no filing action was taken.")
    if "VIEW" in text:
        return Gstr3bNilProbeResult(financial_year, period, "draft_or_pending", "review", "GSTR-3B has an existing portal state and needs review.")
    return Gstr3bNilProbeResult(financial_year, period, "unknown", "review", "GSTR-3B card state could not be classified safely.")


async def _dismiss_summary(page) -> None:
    for close in (
        page.get_by_role("button", name="CLOSE", exact=True).first,
        page.get_by_role("link", name="CLOSE", exact=True).first,
        page.locator('button:has-text("CLOSE"), a:has-text("CLOSE")').first,
    ):
        try:
            if await close.count() and await close.is_visible():
                await close.click(timeout=5000)
                return
        except Exception:
            continue


async def prepare_gstr3b_nil_return(
    session,
    *,
    financial_year: str,
    quarter: str,
    period: str,
    confirm_declaration: bool = False,
    resume_prepared_nil: bool = False,
) -> Gstr3bNilPrepareResult:
    """Prepare nil GSTR-3B and stop before either signing button.

    There is intentionally no code path that clicks File GSTR-3B with EVC or
    File GSTR-3B with DSC.
    """
    await _ensure_authenticated(session)
    probe = await probe_gstr3b_nil_return(session, financial_year=financial_year, quarter=quarter, period=period)
    if probe.state != "ready":
        return Gstr3bNilPrepareResult(financial_year, period, probe.state, probe.message)

    page = session.page

    async def restore_dashboard() -> None:
        await _restore_period(session, financial_year, quarter, period)

    async def click_prepare() -> None:
        if "/returns/auth/gstr3b" in str(page.url).lower():
            return
        card = await _first_visible(page, GSTR3B_CARD_SELECTORS)
        button = await _first_visible(card, PREPARE_ONLINE_SELECTORS) if card else None
        if button is None:
            raise RuntimeError("GSTR-3B Prepare Online action is unavailable.")
        await button.click(timeout=8000)

    await safe_action(session, click_prepare, label="gstr3b nil prepare online", retries=2, before_retry=restore_dashboard)
    await ensure_portal_healthy(session, label="gstr3b nil question page", before_retry=restore_dashboard)
    await _ensure_authenticated(session)

    if "/returns/auth/gstr3b/filing" not in str(page.url).lower():
        body = str(await page.locator("body").inner_text() or "")
        if financial_year not in body or period.lower() not in body.lower() or "GSTR-3B" not in body.upper():
            raise RuntimeError("GSTR-3B period identity could not be verified.")
        if "Do you want to file Nil return?" not in body:
            raise RuntimeError("Portal nil-return eligibility question is unavailable.")
        yes = page.get_by_role("radio", name="Yes", exact=True).first
        if not await yes.count() or not await yes.is_visible():
            raise RuntimeError("GSTR-3B nil-return Yes option is unavailable.")
        already_selected = await yes.is_checked()
        if already_selected and not resume_prepared_nil:
            return Gstr3bNilPrepareResult(financial_year, period, "draft_or_pending", "A nil GSTR-3B draft already exists; resume was not authorised.")
        if not already_selected:
            await yes.check()
        next_button = page.get_by_role("button", name="Next", exact=True).first
        if not await next_button.count() or not await next_button.is_visible():
            raise RuntimeError("GSTR-3B Next action is unavailable.")
        await next_button.click(timeout=8000)
        try:
            await page.wait_for_url(re.compile(r"/returns/auth/gstr3b/filing", re.I), timeout=15000)
        except Exception:
            pass
    elif not resume_prepared_nil:
        return Gstr3bNilPrepareResult(financial_year, period, "draft_or_pending", "A nil GSTR-3B draft already exists; resume was not authorised.")

    await ensure_portal_healthy(session, label="gstr3b nil filing page")
    await _ensure_authenticated(session)
    await _dismiss_summary(page)
    body = str(await page.locator("body").inner_text() or "")
    if "Verification" not in body or "GSTR-3B" not in body.upper() or "solemnly affirm" not in body.lower():
        raise RuntimeError("GSTR-3B verification page identity could not be verified.")

    if not confirm_declaration:
        return Gstr3bNilPrepareResult(financial_year, period, "declaration_required", "Nil GSTR-3B is ready; confirm the legal declaration before signer selection.")

    declaration = page.get_by_role("checkbox", name=re.compile("solemnly affirm", re.I)).first
    if not await declaration.count() or not await declaration.is_visible():
        raise RuntimeError("GSTR-3B legal declaration checkbox is unavailable.")
    await declaration.check()

    usable: list[dict[str, Any]] = []
    selected = False
    for _ in range(20):
        signatory = await _first_visible(page, SIGNATORY_SELECTORS)
        if signatory is None:
            await asyncio.sleep(0.5)
            continue
        options = await signatory.locator("option:not([disabled])").evaluate_all(
            "els => els.map(el => ({index: el.index, label: (el.label || el.textContent || '').trim()}))"
        )
        usable = [item for item in options if item.get("label") and "select" not in item["label"].lower()]
        if len(usable) == 1:
            try:
                await signatory.select_option(index=int(usable[0]["index"]), timeout=1000)
                selected = True
                break
            except Exception:
                pass
        if len(usable) > 1:
            break
        await asyncio.sleep(0.5)
    if not selected:
        return Gstr3bNilPrepareResult(financial_year, period, "signatory_selection_required", "Select an authorised signatory manually.", True, len(usable))

    evc = page.get_by_role("button", name=re.compile("File GSTR-3B with EVC", re.I)).first
    evc_ready = bool(await evc.count() and await evc.is_visible() and await evc.is_enabled())
    return Gstr3bNilPrepareResult(
        financial_year, period, "ready_for_manual_evc" if evc_ready else "evc_unavailable",
        "Nil GSTR-3B is prepared and stopped before File GSTR-3B with EVC.", True, 1, True, evc_ready,
    )
