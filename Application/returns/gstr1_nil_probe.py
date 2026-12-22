from __future__ import annotations

from dataclasses import asdict, dataclass
import asyncio
import re
from typing import Any

from Application.browser_core.portal_health import ensure_portal_healthy, safe_action
from Application.returns.nil_return_cards import find_settled_return_card


@dataclass(frozen=True)
class Gstr1NilProbeResult:
    financial_year: str
    period: str
    state: str
    next_action: str
    message: str


@dataclass(frozen=True)
class Gstr1NilPrepareResult:
    financial_year: str
    period: str
    state: str
    message: str
    processed_record_counts: tuple[int, ...] = ()
    declaration_checked: bool = False
    signatory_count: int = 0
    sole_signatory_selected: bool = False
    evc_ready: bool = False

    def as_public_dict(self) -> dict[str, Any]:
        return asdict(self)


GSTR1_CARD_SELECTORS = (
    'xpath=//div[@data-ng-repeat="x in y.returns"][.//*[normalize-space(.)="GSTR-1"]]',
    "xpath=//*[contains(translate(normalize-space(.), 'abcdefghijklmnopqrstuvwxyz', 'ABCDEFGHIJKLMNOPQRSTUVWXYZ'), 'DETAILS OF OUTWARD SUPPLIES') and not(.//*[contains(translate(normalize-space(.), 'abcdefghijklmnopqrstuvwxyz', 'ABCDEFGHIJKLMNOPQRSTUVWXYZ'), 'DETAILS OF OUTWARD SUPPLIES')])]/ancestor::div[@data-ng-repeat='x in y.returns' or contains(@class, 'card') or contains(@class, 'rtn')][1]",
)
PREPARE_ONLINE_SELECTORS = (
    'button:has-text("Prepare Online")',
    'button:has-text("PREPARE ONLINE")',
)
FILE_STATEMENT_SELECTORS = (
    'button:has-text("FILE STATEMENT")',
    'button:has-text("File Statement")',
)
DECLARATION_SELECTOR = (
    'input[type="checkbox"][aria-label*="solemnly affirm"], '
    '#declaration, #declarationChk'
)
SIGNATORY_SELECTORS = ('#DscAuth', 'select:near-text("Authorised Signatory")')


async def probe_gstr1_nil_return(session, *, financial_year: str, quarter: str, period: str) -> Gstr1NilProbeResult:
    """Select one GSTR-1 period and report its portal card state without filing."""
    if not getattr(session, "page", None):
        raise RuntimeError("GST portal browser is not available.")
    await _ensure_authenticated(session)

    async def restore_returns() -> None:
        await session.navigate_to_returns(force_full=True)

    await ensure_portal_healthy(session, label="gstr1 nil probe start", before_retry=restore_returns)
    await session.navigate_to_returns()
    await session.set_period_and_search(financial_year, quarter, period)
    await ensure_portal_healthy(session, label="gstr1 nil probe period search", before_retry=restore_returns)

    card = await find_settled_return_card(
        session.page,
        GSTR1_CARD_SELECTORS,
        markers=("STATUS", "FILED", "PREPARE ONLINE", "VIEW", "DOWNLOAD"),
    )
    if card is None:
        return Gstr1NilProbeResult(financial_year, period, "unavailable", "none", "GSTR-1 card was not available after the period search.")

    text = ""
    try:
        text = re.sub(r"\s+", " ", await card.inner_text()).strip().upper()
    except Exception:
        pass
    filed_actions = "VIEW" in text and "DOWNLOAD" in text
    if ("FILED" in text and "NOT FILED" not in text) or filed_actions:
        return Gstr1NilProbeResult(financial_year, period, "filed", "none", "GSTR-1 is already filed for this period.")
    if "PREPARE ONLINE" in text:
        return Gstr1NilProbeResult(financial_year, period, "ready", "prepare_online", "GSTR-1 is available to prepare online; no filing action was taken.")
    if "VIEW" in text:
        return Gstr1NilProbeResult(financial_year, period, "draft_or_pending", "review", "GSTR-1 has an existing portal state and needs review before any nil-return action.")
    return Gstr1NilProbeResult(financial_year, period, "unknown", "review", "GSTR-1 card was found, but its filing state could not be classified safely.")


async def _first_visible(page, selectors: tuple[str, ...]):
    for selector in selectors:
        try:
            matches = page.locator(selector)
            for index in range(await matches.count()):
                locator = matches.nth(index)
                if await locator.is_visible():
                    return locator
        except Exception:
            continue
    return None


async def _restore_period(session, *, financial_year: str, quarter: str, period: str) -> None:
    await session.navigate_to_returns(force_full=True)
    await session.set_period_and_search(financial_year, quarter, period)


async def _ensure_authenticated(session) -> None:
    if await session.check_login_status():
        raise RuntimeError("Logged out for good. Log in again before preparing GSTR-1.")


async def _processed_record_counts(page) -> tuple[int, ...]:
    def single_integer(raw: Any) -> int | None:
        matches = re.findall(r"(?<![A-Za-z0-9])\d+(?![A-Za-z0-9])", str(raw or ""))
        return int(matches[0]) if len(matches) == 1 else None

    patterns = (
        re.compile(r"Processed\s+Records\s*[:\-]?\s*(\d+)", re.IGNORECASE),
        re.compile(r"(\d+)\s*[:\-]?\s*Processed\s+Records", re.IGNORECASE),
    )
    for _ in range(20):
        accessible_counts = page.get_by_role("generic", name="Processed Records", exact=True)
        accessible_count = await accessible_counts.count()
        if accessible_count:
            values: list[int] = []
            for index in range(accessible_count):
                raw = await accessible_counts.nth(index).evaluate(
                    "el => el.textContent || el.getAttribute('aria-valuenow') || el.getAttribute('data-count') || ''"
                )
                value = single_integer(raw)
                if value is None:
                    values = []
                    break
                values.append(value)
            if values:
                return tuple(values)

        generated_values = await page.locator("body").evaluate(
            """body => Array.from(body.querySelectorAll('*'))
              .filter(el => {
                const before = getComputedStyle(el, '::before').content || '';
                const after = getComputedStyle(el, '::after').content || '';
                return (before + ' ' + after).toLowerCase().includes('processed records');
              })
              .map(el => (el.textContent || '').trim())"""
        )
        generated_counts = [single_integer(value) for value in generated_values]
        if generated_counts and all(value is not None for value in generated_counts):
            return tuple(int(value) for value in generated_counts if value is not None)

        for selector in (
            '[aria-label="Processed Records"]',
            '[title="Processed Records"]',
            '[data-original-title="Processed Records"]',
        ):
            count_elements = page.locator(selector)
            element_count = await count_elements.count()
            if not element_count:
                continue
            values: list[int] = []
            for index in range(element_count):
                raw = str(await count_elements.nth(index).text_content() or "").strip()
                value = single_integer(raw)
                if value is None:
                    values = []
                    break
                values.append(value)
            if values:
                return tuple(values)

        body_text = str(await page.locator("body").inner_text() or "").replace("\xa0", " ")
        for pattern in patterns:
            values = pattern.findall(body_text)
            if values:
                return tuple(int(value) for value in values)
        await asyncio.sleep(0.5)
    raise RuntimeError("Could not verify GSTR-1 processed-record counts; nil preparation stopped.")


async def prepare_gstr1_nil_return(
    session,
    *,
    financial_year: str,
    quarter: str,
    period: str,
    confirm_declaration: bool = False,
    resume_prepared_nil: bool = False,
) -> Gstr1NilPrepareResult:
    """Prepare a verified nil GSTR-1 and stop before either signing button.

    This workflow intentionally has no code path that clicks File With EVC or
    File With DSC. ``confirm_declaration`` is required before the legal
    declaration is checked and the sole authorised signatory is selected.
    """
    await _ensure_authenticated(session)
    probe = await probe_gstr1_nil_return(
        session,
        financial_year=financial_year,
        quarter=quarter,
        period=period,
    )
    if probe.state != "ready":
        return Gstr1NilPrepareResult(
            financial_year,
            period,
            probe.state,
            probe.message,
        )

    page = session.page

    async def restore_dashboard() -> None:
        await _restore_period(
            session,
            financial_year=financial_year,
            quarter=quarter,
            period=period,
        )

    card = await _first_visible(page, GSTR1_CARD_SELECTORS)
    if card is None:
        raise RuntimeError("GSTR-1 card disappeared before Prepare Online.")
    async def click_prepare_online() -> None:
        if "/returns/auth/gstr1" in str(page.url).lower():
            return
        current_card = await _first_visible(page, GSTR1_CARD_SELECTORS)
        if current_card is None:
            raise RuntimeError("GSTR-1 card disappeared before Prepare Online.")
        current_button = await _first_visible(current_card, PREPARE_ONLINE_SELECTORS)
        if current_button is None:
            raise RuntimeError("GSTR-1 Prepare Online action is unavailable.")
        await current_button.click(timeout=8000)

    await safe_action(
        session,
        click_prepare_online,
        label="gstr1 nil prepare online",
        retries=2,
        before_retry=restore_dashboard,
    )
    await ensure_portal_healthy(session, label="gstr1 nil details page", before_retry=restore_dashboard)
    await _ensure_authenticated(session)

    if financial_year not in str(await page.locator("body").inner_text()) or period.lower() not in str(await page.locator("body").inner_text()).lower():
        raise RuntimeError("GSTR-1 period identity could not be verified on the preparation page.")

    nil_checkbox = page.locator("#nilCheckbox").first
    if not await nil_checkbox.count() or not await nil_checkbox.is_visible():
        raise RuntimeError("File Nil GSTR-1 checkbox is unavailable.")
    page_text = str(await page.locator("body").inner_text() or "")
    already_prepared = "Status - Ready to File" in page_text and await nil_checkbox.is_checked()
    if already_prepared:
        if not resume_prepared_nil:
            return Gstr1NilPrepareResult(
                financial_year,
                period,
                "draft_or_pending",
                "A prepared nil GSTR-1 already exists; resume was not authorised.",
            )
        counts: tuple[int, ...] = ()
    else:
        counts = await _processed_record_counts(page)
        if any(count != 0 for count in counts):
            return Gstr1NilPrepareResult(
                financial_year,
                period,
                "non_nil_records",
                "GSTR-1 contains processed records; nil preparation stopped.",
                counts,
            )
        await nil_checkbox.check()

    async def click_file_statement() -> None:
        if "/returns/auth/file" in str(page.url).lower():
            return
        current_button = await _first_visible(page, FILE_STATEMENT_SELECTORS)
        if current_button is None:
            raise RuntimeError("File Statement did not become available after selecting nil GSTR-1.")
        await current_button.click(timeout=8000)

    await safe_action(
        session,
        click_file_statement,
        label="gstr1 nil file statement page",
        retries=2,
    )
    await ensure_portal_healthy(session, label="gstr1 nil signing page")
    await _ensure_authenticated(session)

    page_text = ""
    signing_page_ready = False
    for _ in range(20):
        page_text = str(await page.locator("body").inner_text() or "")
        normalized = re.sub(r"[^A-Z0-9]", "", page_text.upper())
        signing_page_ready = (
            "READYTOFILE" in normalized
            and "GSTR1" in normalized
            and financial_year in page_text
            and period.lower() in page_text.lower()
        )
        if signing_page_ready:
            break
        await asyncio.sleep(0.5)
    if not signing_page_ready:
        raise RuntimeError("GSTR-1 signing page identity could not be verified.")

    if not confirm_declaration:
        return Gstr1NilPrepareResult(
            financial_year,
            period,
            "declaration_required",
            "Nil GSTR-1 is ready; confirm the legal declaration before signer selection.",
            counts,
        )

    declaration = page.get_by_role("checkbox", name=re.compile("solemnly affirm", re.IGNORECASE)).first
    if not await declaration.count() or not await declaration.is_visible():
        declaration = page.locator(DECLARATION_SELECTOR).first
    if not await declaration.count() or not await declaration.is_visible():
        raise RuntimeError("GSTR-1 legal declaration checkbox is unavailable.")
    await declaration.check()

    signatory = await _first_visible(page, SIGNATORY_SELECTORS)
    if signatory is None:
        raise RuntimeError("Authorised Signatory selector is unavailable.")
    usable: list[dict[str, Any]] = []
    signatory_selected = False
    for _ in range(20):
        signatory = await _first_visible(page, SIGNATORY_SELECTORS)
        if signatory is None:
            await asyncio.sleep(0.5)
            continue
        options = await signatory.locator("option:not([disabled])").evaluate_all(
            "els => els.map(el => ({index: el.index, value: (el.value || '').trim(), label: (el.label || el.textContent || '').trim()}))"
        )
        usable = [
            item
            for item in options
            if item.get("label") and "select" not in item.get("label", "").lower()
        ]
        if len(usable) > 1:
            break
        if len(usable) == 1:
            try:
                await signatory.select_option(index=int(usable[0]["index"]), timeout=1000)
                signatory_selected = True
                break
            except Exception:
                pass
        await asyncio.sleep(0.5)
    if not signatory_selected:
        return Gstr1NilPrepareResult(
            financial_year,
            period,
            "signatory_selection_required",
            "Select an authorised signatory manually.",
            counts,
            declaration_checked=True,
            signatory_count=len(usable),
        )

    evc = page.get_by_role("button", name=re.compile("File With EVC", re.IGNORECASE)).first
    evc_ready = bool(await evc.count() and await evc.is_visible() and await evc.is_enabled())
    return Gstr1NilPrepareResult(
        financial_year,
        period,
        "ready_for_manual_evc" if evc_ready else "evc_unavailable",
        "Nil GSTR-1 is prepared and stopped before File With EVC.",
        counts,
        declaration_checked=True,
        signatory_count=1,
        sole_signatory_selected=True,
        evc_ready=evc_ready,
    )
