from __future__ import annotations

import json
import re
import threading
import time
from dataclasses import replace
from pathlib import Path
from typing import Any

from playwright.sync_api import Error as PlaywrightError
from playwright.sync_api import Locator, Page
from playwright.sync_api import TimeoutError as PlaywrightTimeoutError

from .filing_sections import extract_filing_sections
from .models import (
    DEFAULT_WAIT_MS,
    GSTIN_API_PATH,
    GSTIN_SEARCH_URL,
    MANUAL_CAPTCHA_TIMEOUT_SECONDS,
    PORTAL_INVALID_GSTIN_NOTE,
    PORTAL_INVALID_GSTIN_TEXT,
    SearchTpRecord,
)


def _ensure_not_cancelled(cancel_event: threading.Event | None) -> None:
    if cancel_event is not None and cancel_event.is_set():
        raise RuntimeError("Stopped by user")


def _text(value: Any) -> str:
    if value is None:
        return ""
    if isinstance(value, list):
        return ", ".join(_text(item) for item in value if _text(item))
    if isinstance(value, dict):
        return ", ".join(_text(item) for item in value.values() if _text(item))
    return str(value).strip()


def _clean_ws(value: Any) -> str:
    return re.sub(r"\s+", " ", str(value or "")).strip()


def _safe_filename_part(value: str, *, fallback: str = "Unknown") -> str:
    cleaned = re.sub(r'[<>:"/\\|?*\x00-\x1f]+', "_", _clean_ws(value))
    cleaned = re.sub(r"\s+", "_", cleaned).strip(" ._")
    return (cleaned or fallback)[:80]


def _next_png_path(directory: Path, filename: str) -> Path:
    candidate = directory / filename
    if not candidate.exists():
        return candidate
    stem = candidate.stem
    for index in range(1, 1000):
        numbered = directory / f"{stem} {index:03d}{candidate.suffix}"
        if not numbered.exists():
            return numbered
    return candidate


def _first(data: dict[str, Any], *keys: str) -> str:
    for key in keys:
        value = data.get(key)
        text = _text(value)
        if text:
            return text
    return ""


def _address_text(raw: Any) -> str:
    if isinstance(raw, dict):
        direct = _first(raw, "adr", "address", "completeAddress")
        if direct:
            return direct
        addr = raw.get("addr") if isinstance(raw.get("addr"), dict) else raw
        parts = [
            addr.get("bnm"),
            addr.get("bno"),
            addr.get("flno"),
            addr.get("st"),
            addr.get("loc"),
            addr.get("dst"),
            addr.get("stcd"),
            addr.get("pncd"),
        ]
        return ", ".join(str(part).strip() for part in parts if str(part or "").strip())
    return _text(raw)


def _activity_items(raw: Any) -> list[str]:
    if raw is None:
        return []
    if isinstance(raw, dict):
        for key in (
            "nature_of_business",
            "natureOfBusiness",
            "business_activities",
            "businessActivities",
            "nba",
        ):
            items = _activity_items(raw.get(key))
            if items:
                return items
        label = _first(raw, "ntr", "nature", "activity", "name", "description", "text", "value")
        return [label] if label else []
    if isinstance(raw, list):
        items: list[str] = []
        for item in raw:
            items.extend(_activity_items(item))
        return list(dict.fromkeys(item for item in items if item))
    text = _text(raw)
    if not text:
        return []
    lines = [line.strip() for line in re.split(r"\r\n|\r|\n", text) if line.strip()]
    if len(lines) > 1:
        return lines
    split_numbered = [part.strip() for part in re.split(r"(?=\b\d+\.\s)", text) if part.strip()]
    if len(split_numbered) > 1 and all(re.match(r"^\d+\.\s", part) for part in split_numbered):
        return split_numbered
    return [text]


def _format_activity_items(items: list[str]) -> str:
    if not items:
        return ""
    cleaned = [item.strip() for item in items if item and item.strip()]
    if not cleaned:
        return ""
    if len(cleaned) > 1 and not all(re.match(r"^\d+\.\s", item) for item in cleaned):
        cleaned = [f"{index}. {item}" for index, item in enumerate(cleaned, start=1)]
    return "\n".join(cleaned)


def _activities(raw: Any) -> str:
    return _format_activity_items(_activity_items(raw))


def _extract_core_activity(data: dict[str, Any]) -> str:
    for key in ("core_business_activity", "coreBusinessActivity", "coreBusinessActivityText", "core_activity"):
        text = _text(data.get(key))
        if text:
            return text
    nba = data.get("nba")
    if isinstance(nba, dict):
        for key in ("core_business_activity", "coreBusinessActivity", "coreBusinessActivityText", "core_activity"):
            text = _text(nba.get(key))
            if text:
                return text
    return ""


def _extract_business_activities(data: dict[str, Any]) -> str:
    for key in ("nature_of_business", "natureOfBusiness", "business_activities", "businessActivities"):
        activities = _activities(data.get(key))
        if activities:
            return activities
    nba = data.get("nba")
    if isinstance(nba, dict):
        for key in ("nature_of_business", "natureOfBusiness", "business_activities", "businessActivities"):
            activities = _activities(nba.get(key))
            if activities:
                return activities
    return _activities(nba)


def _with_dom_activity_fallbacks(record: SearchTpRecord, page: Page) -> SearchTpRecord:
    core = record.core_business_activity or _extract_panel_value_by_heading(page, "Nature Of Core Business Activity")
    activities = record.business_activities or _extract_business_activities_from_dom(page)
    if core == record.core_business_activity and activities == record.business_activities:
        return record
    return replace(record, core_business_activity=core, business_activities=activities)


def _extract_panel_value_by_heading(page: Page, heading: str) -> str:
    try:
        value = page.evaluate(
            """(headingText) => {
                const clean = (value) => String(value || '').replace(/\\s+/g, ' ').trim();
                const visible = (el) => {
                    const style = getComputedStyle(el);
                    const rect = el.getBoundingClientRect();
                    return style.display !== 'none' && style.visibility !== 'hidden' && rect.width > 0 && rect.height > 0;
                };
                const nodes = Array.from(document.querySelectorAll('body *')).filter(visible);
                const heading = nodes.find((el) => clean(el.textContent) === headingText);
                if (!heading) return '';
                let panel = heading.parentElement;
                while (panel && panel !== document.body) {
                    const text = clean(panel.textContent).replace(headingText, '').trim();
                    if (text) break;
                    panel = panel.parentElement;
                }
                const candidates = Array.from((panel || document.body).querySelectorAll('p, span, div, td, li'))
                    .filter((el) => visible(el) && el !== heading && !el.contains(heading));
                for (const el of candidates) {
                    const text = clean(el.textContent);
                    if (text && text !== headingText && !text.includes('Nature of Business Activities')) return text;
                }
                return clean((panel || document.body).textContent).replace(headingText, '').trim();
            }""",
            heading,
        )
        return _clean_ws(value)
    except Exception:
        return ""


def _extract_business_activities_from_dom(page: Page) -> str:
    try:
        value = page.evaluate(
            """() => {
                const clean = (value) => String(value || '').replace(/\\s+/g, ' ').trim();
                const visible = (el) => {
                    const style = getComputedStyle(el);
                    const rect = el.getBoundingClientRect();
                    return style.display !== 'none' && style.visibility !== 'hidden' && rect.width > 0 && rect.height > 0;
                };
                const nodes = Array.from(document.querySelectorAll('body *')).filter(visible);
                const heading = nodes.find((el) => clean(el.textContent) === 'Nature of Business Activities');
                if (!heading) return '';
                let panel = heading.parentElement;
                while (panel && panel !== document.body) {
                    const text = clean(panel.textContent).replace('Nature of Business Activities', '').trim();
                    if (text) break;
                    panel = panel.parentElement;
                }
                const text = clean((panel || document.body).textContent).replace(/^Nature of Business Activities\\s*/i, '');
                const parts = text.split(/(?=\\b\\d+\\.\\s)/).map((part) => clean(part)).filter(Boolean);
                return parts.length > 1 ? parts.join('\\n') : text;
            }"""
        )
        return _activities(value)
    except Exception:
        return ""


def record_from_payload(gstin: str, data: dict[str, Any], *, note: str = "") -> SearchTpRecord:
    principal = data.get("pradr") or data.get("principalPlace") or data.get("principalPlaceOfBusiness")
    return SearchTpRecord(
        gstin=gstin,
        legal_name=_first(data, "lgnm", "legalName", "legal_name"),
        trade_name=_first(data, "tradeNam", "tradeName", "trade_name"),
        registration_date=_first(data, "rgdt", "regDate", "registrationDate"),
        constitution=_first(data, "ctb", "constitution", "constitutionOfBusiness"),
        status=_first(data, "sts", "status"),
        taxpayer_type=_first(data, "dty", "taxpayerType", "tpType"),
        centre_jurisdiction=_first(data, "ctj", "centreJurisdiction", "centerJurisdiction"),
        state_jurisdiction=_first(data, "stj", "stateJurisdiction"),
        principal_address=_address_text(principal),
        aadhaar_authenticated=_first(data, "adhrVFlag", "aadhaarAuthenticated"),
        aadhaar_auth_date=_first(data, "adhrVdt", "aadhaarAuthDate"),
        ekyc_verified=_first(data, "ekycVFlag", "ekycVerified"),
        core_business_activity=_extract_core_activity(data),
        business_activities=_extract_business_activities(data),
        note=note,
        raw=data,
    )


class SearchTpPortal:
    def __init__(
        self,
        page: Page,
        interaction: Any | None = None,
        *,
        observer: Any | None = None,
        check_filing_status: bool = True,
        filing_fy_limit: int | None = 0,
        manual_captcha_timeout_seconds: int = MANUAL_CAPTCHA_TIMEOUT_SECONDS,
    ):
        self.page = page
        self.interaction = interaction
        self.observer = observer
        self.check_filing_status = check_filing_status
        self.filing_fy_limit = filing_fy_limit
        self.manual_captcha_timeout_seconds = manual_captcha_timeout_seconds

    def search_gstin(
        self,
        gstin: str,
        *,
        max_attempts: int = 5,
        cancel_event: threading.Event | None = None,
        screenshot_dir: Path | None = None,
        screenshot_index: int | None = None,
    ) -> SearchTpRecord:
        value = str(gstin or "").strip().upper()
        _ensure_not_cancelled(cancel_event)
        self.page.goto(GSTIN_SEARCH_URL, wait_until="domcontentloaded", timeout=60_000)

        gstin_box = self.page.locator("#for_gstin").first
        gstin_box.wait_for(state="visible", timeout=DEFAULT_WAIT_MS)
        gstin_box.click()
        self.page.keyboard.press("Control+A")
        self.page.keyboard.press("Backspace")
        self.page.keyboard.type(value, delay=10)
        self._trigger_captcha(gstin_box, value)

        if self.interaction is not None and self.interaction.automatic:
            data, confidence = self.interaction.search_gstin(
                self, value, max_attempts=max_attempts, cancel_event=cancel_event,
            )
            error_code = str(data.get("errorCode") or "")
            if error_code in {"PORTAL_INVALID_GSTIN", "SWEB_9032", "SWEB_9035", "SWEB_10001"}:
                return SearchTpRecord(gstin=value, note=PORTAL_INVALID_GSTIN_NOTE, raw=data)
            return self._record_from_search(value, data, f"captcha_conf={confidence:.1f}%", screenshot_dir, screenshot_index)
        return self._search_gstin_with_manual_captcha(
            value, cancel_event=cancel_event, screenshot_dir=screenshot_dir, screenshot_index=screenshot_index,
        )

    def _record_from_search(self, value, data, note, screenshot_dir, screenshot_index):
        record = _with_dom_activity_fallbacks(record_from_payload(value, data, note=note), self.page)
        self._save_result_screenshot(record, screenshot_dir, screenshot_index)
        hsn_rows = self._extract_hsn_rows()
        filing_rows, frequency_rows = (
            extract_filing_sections(self.page, value, fy_limit=self.filing_fy_limit)
            if self.check_filing_status else ([], [])
        )
        return replace(record, hsn_rows=hsn_rows, filing_rows=filing_rows, frequency_rows=frequency_rows)

    def _manual_finished(self, attempt, outcome, **details):
        if self.observer is not None:
            self.observer.manual_finished(attempt, outcome, **details)

    def _search_gstin_with_manual_captcha(
        self,
        value: str,
        *,
        cancel_event: threading.Event | None,
        screenshot_dir: Path | None,
        screenshot_index: int | None,
    ) -> SearchTpRecord:
        captcha_image = self._wait_for_captcha_image_loaded(timeout_ms=20_000)
        manual_attempt = self.observer.manual_started(captcha_image, "search_taxpayer_gstin") if self.observer else None
        cap = self._get_captcha_input()
        if cap is None:
            self._manual_finished(manual_attempt, "not_submitted", reason="captcha_input_missing")
            raise RuntimeError("Manual captcha input not found")
        self._install_manual_captcha_submitter()
        cap.click()

        matched_responses: list[Any] = []

        def _capture_response(response: Any) -> None:
            if GSTIN_API_PATH in response.url and response.request.method.upper() == "POST":
                matched_responses.append(response)

        self.page.on("response", _capture_response)
        deadline = time.monotonic() + self.manual_captcha_timeout_seconds
        try:
            while time.monotonic() < deadline:
                _ensure_not_cancelled(cancel_event)
                if self.page.is_closed():
                    raise RuntimeError("Browser closed during manual captcha")
                if matched_responses:
                    response = matched_responses.pop(0)
                    try:
                        data = json.loads(response.text())
                    except Exception:
                        data = {"raw": response.text()}
                    error_code = str(data.get("errorCode") or "")
                    if error_code == "SWEB_9000":
                        self._manual_finished(
                            manual_attempt,
                            "invalid_captcha",
                            response=response,
                        )
                        refreshed_image = self._wait_for_captcha_image_loaded(timeout_ms=20_000)
                        manual_attempt = self.observer.manual_started(refreshed_image, "search_taxpayer_gstin") if self.observer else None
                        self._focus_manual_captcha_input()
                        continue
                    if error_code == "PORTAL_INVALID_GSTIN":
                        self._manual_finished(manual_attempt, "accepted", response=response)
                        return SearchTpRecord(gstin=value, note=PORTAL_INVALID_GSTIN_NOTE, raw=data)
                    if error_code in {"SWEB_9032", "SWEB_9035", "SWEB_10001"}:
                        self._manual_finished(manual_attempt, "accepted", response=response)
                        return SearchTpRecord(gstin=value, note=PORTAL_INVALID_GSTIN_NOTE, raw=data)
                    if error_code:
                        self._manual_finished(
                            manual_attempt,
                            "unknown_failure",
                            response=response,
                            reason=error_code,
                        )
                        raise RuntimeError(f"GSTIN search failed: {error_code}")
                    self._manual_finished(manual_attempt, "accepted", response=response)
                    return self._record_from_search(value, data, "manual_captcha", screenshot_dir, screenshot_index)
                if self._portal_invalid_gstin_visible():
                    self._manual_finished(manual_attempt, "accepted")
                    return SearchTpRecord(gstin=value, note=PORTAL_INVALID_GSTIN_NOTE)
                self.page.wait_for_timeout(150)
        except PlaywrightError as exc:
            self._manual_finished(manual_attempt, "unknown_failure", reason=type(exc).__name__)
            raise RuntimeError(f"Manual captcha search failed: {exc}") from exc
        finally:
            self.page.remove_listener("response", _capture_response)
            self._manual_finished(manual_attempt, "unknown_failure", reason="manual_flow_ended")
        self._manual_finished(manual_attempt, "unknown_failure", reason="manual_timeout")
        raise RuntimeError("Manual captcha timed out after 2 minutes")

    def _save_result_screenshot(
        self,
        record: SearchTpRecord,
        screenshot_dir: Path | None,
        screenshot_index: int | None,
    ) -> None:
        if screenshot_dir is None or screenshot_index is None:
            return
        try:
            screenshot_dir.mkdir(parents=True, exist_ok=True)
            legal = _safe_filename_part(record.legal_name)
            trade = _safe_filename_part(record.trade_name, fallback="NoTradeName")
            filename = f"{screenshot_index}. {record.gstin}_{legal}_{trade}.png"
            self.page.screenshot(path=str(_next_png_path(screenshot_dir, filename)), full_page=True)
        except Exception:
            return

    def _extract_hsn_rows(self) -> list[dict[str, str]]:
        table = self.page.locator(
            "table:has(th:text-is('Goods')):has(th:text-is('Services'))"
        ).first
        try:
            table.wait_for(state="visible", timeout=10_000)
        except Exception:
            return []

        deadline = time.time() + 8
        body_rows = table.locator("tbody tr")
        last_count = -1
        stable_checks = 0
        while time.time() < deadline:
            count = body_rows.count()
            if count > 1 and count == last_count:
                stable_checks += 1
                if stable_checks >= 3:
                    break
            else:
                stable_checks = 0
            last_count = count
            self.page.wait_for_timeout(200)

        rows: list[dict[str, str]] = []
        seen: set[tuple[str, str, str]] = set()
        for index in range(body_rows.count()):
            cells = [text.strip() for text in body_rows.nth(index).locator("td").all_inner_texts()]
            if len(cells) < 4:
                continue
            for category, code, description in (
                ("Goods", cells[0], cells[1]),
                ("Services", cells[2], cells[3]),
            ):
                if not re.fullmatch(r"\d{4,8}", code):
                    continue
                key = (category, code, description)
                if key in seen:
                    continue
                seen.add(key)
                rows.append(
                    {
                        "category": category,
                        "code": code,
                        "description": description,
                    }
                )
        return rows

    def _captcha_image(self) -> Locator:
        for selector in ["#imgCaptcha", 'img[src*="captcha"]', 'img[id*="captcha" i]']:
            loc = self.page.locator(selector).first
            try:
                if loc.count():
                    return loc
            except Exception:
                continue
        return self.page.locator("img").first

    def _has_captcha_image(self) -> bool:
        try:
            img = self._captcha_image()
            return img.count() > 0 and img.is_visible()
        except Exception:
            return False

    def _wait_for_captcha_image_loaded(self, timeout_ms: int) -> Locator:
        deadline = time.time() + (timeout_ms / 1000)
        last_error = ""
        while time.time() < deadline:
            img = self._captcha_image()
            try:
                if img.count() and img.is_visible():
                    ready = bool(
                        img.evaluate(
                            """(el) => {
                                const src = String(el.currentSrc || el.getAttribute('src') || '').toLowerCase();
                                return src.includes('captcha') && el.complete && el.naturalWidth > 0;
                            }"""
                        )
                    )
                    if ready:
                        self.page.wait_for_timeout(150)
                        return img
            except Exception as exc:
                last_error = str(exc)
            self.page.wait_for_timeout(150)
        raise PlaywrightError(f"Captcha image did not load: {last_error}")

    def _get_captcha_input(self) -> Locator | None:
        for selector in ["#fo-captcha", 'input[name="cap"]', 'input[id*="captcha" i]', 'input[name*="captcha" i]']:
            loc = self.page.locator(selector).first
            try:
                if loc.count() and loc.is_visible():
                    return loc
            except Exception:
                continue
        return None

    def _get_search_button(self) -> Locator | None:
        for selector in ["#lotsearch", 'button[type="submit"]']:
            loc = self.page.locator(selector).first
            try:
                if loc.count() and loc.is_visible():
                    return loc
            except Exception:
                continue
        loc = self.page.get_by_role("button", name=re.compile(r"^Search$", re.I)).first
        try:
            if loc.count() and loc.is_visible():
                return loc
        except Exception:
            pass
        return None

    def _install_manual_captcha_submitter(self) -> None:
        self.page.evaluate(
            """() => {
                const input = document.querySelector('#fo-captcha, input[name="cap"], input[id*="captcha" i], input[name*="captcha" i]');
                const button = document.querySelector('#lotsearch, button[type="submit"]');
                if (!input || !button || input.dataset.searchTpManualSubmit === '1') return;
                input.dataset.searchTpManualSubmit = '1';
                input.addEventListener('input', () => {
                    const digits = String(input.value || '').replace(/\\D/g, '');
                    if (digits.length === 6) button.click();
                });
            }"""
        )

    def _focus_manual_captcha_input(self) -> None:
        cap = self._get_captcha_input()
        if cap is None:
            return
        try:
            cap.click()
        except Exception:
            pass

    def _portal_invalid_gstin_visible(self) -> bool:
        try:
            message = self.page.get_by_text(re.compile(r"The GSTIN/UIN that you have entered is invalid", re.I)).first
            return message.count() > 0 and message.is_visible()
        except Exception:
            return False

    def _trigger_captcha(self, gstin_box: Locator, gstin: str) -> None:
        cap = self._get_captcha_input()
        if cap is not None:
            try:
                cap.click()
                self.page.keyboard.type("A")
                self.page.keyboard.press("Backspace")
                self.page.wait_for_timeout(100)
            except Exception:
                pass
        if self._has_captcha_image():
            return

        gstin_box.click()
        self.page.keyboard.press("Control+A")
        self.page.keyboard.press("Backspace")
        self.page.wait_for_timeout(50)
        self.page.keyboard.type(gstin, delay=10)
        self.page.wait_for_timeout(100)
        try:
            self.page.locator("#imgCaptcha, img[id*='captcha' i], img[src*='captcha' i]").first.wait_for(
                state="visible",
                timeout=5_000,
            )
            return
        except Exception:
            pass

    def _refresh_captcha(self) -> None:
        for selector in ['button[ng-click*="refreshCaptcha"]', 'a[ng-click*="refreshCaptcha"]', "#captcha_refresh", "#imgCaptcha"]:
            try:
                loc = self.page.locator(selector).first
                if loc.count() and loc.is_visible():
                    loc.click()
                    self.page.wait_for_timeout(500)
                    return
            except Exception:
                continue
        self.page.wait_for_timeout(800)

    def _post_json_via_fetch(self, payload: dict[str, Any], url: str) -> dict[str, Any]:
        data = self.page.evaluate(
            """async ({ payload, url }) => {
                const res = await fetch(url, {
                    method: 'POST',
                    headers: {'Accept': 'application/json, text/plain, */*', 'Content-Type': 'application/json;charset=UTF-8'},
                    body: JSON.stringify(payload)
                });
                const text = await res.text();
                try { return JSON.parse(text); } catch { return { raw: text }; }
            }""",
            {"payload": payload, "url": url},
        )
        return data if isinstance(data, dict) else {}

    def _post_json_via_ui(self, payload: dict[str, Any], api_path_hint: str, url: str) -> dict[str, Any]:
        cap = self._get_captcha_input()
        btn = self._get_search_button()
        if cap is None or btn is None:
            return self._post_json_via_fetch(payload, url)
        cap.click()
        cap.fill("")
        cap.type(str(payload.get("captcha") or ""))
        matched_responses: list[Any] = []

        def _capture_response(response: Any) -> None:
            if api_path_hint in response.url and response.request.method.upper() == "POST":
                matched_responses.append(response)

        self.page.on("response", _capture_response)
        try:
            btn.click()
            deadline = time.monotonic() + 30
            invalid_message = self.page.get_by_text(
                re.compile(r"The GSTIN/UIN that you have entered is invalid", re.IGNORECASE)
            ).first
            while time.monotonic() < deadline:
                if invalid_message.count() and invalid_message.is_visible():
                    return {
                        "errorCode": "PORTAL_INVALID_GSTIN",
                        "message": PORTAL_INVALID_GSTIN_TEXT,
                    }
                if matched_responses:
                    text = matched_responses[0].text()
                    try:
                        return json.loads(text)
                    except Exception:
                        return {"raw": text}
                self.page.wait_for_timeout(100)
            raise PlaywrightTimeoutError(
                f"Timed out waiting for {api_path_hint} response or portal validation message"
            )
        except Exception as exc:
            raise PlaywrightError(str(exc)) from exc
        finally:
            self.page.remove_listener("response", _capture_response)
