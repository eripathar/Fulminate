from __future__ import annotations

import json
import re
import threading
import time
from typing import Any

from playwright.sync_api import Page

from Application.business_rules.gstin_validation import STATE_CODE_MAP, validate_pan

from .portal import (
    DEFAULT_WAIT_MS,
    MANUAL_CAPTCHA_TIMEOUT_SECONDS,
    SearchTpPortal,
    _ensure_not_cancelled,
)
from .recovery_models import PanRegistrationMatch

PAN_SEARCH_URL = "https://services.gst.gov.in/services/searchtpbypan"
PAN_API_PATH = "/services/api/get/gstndtls"


class PanSearchPortal(SearchTpPortal):
    def __init__(self, page: Page, interaction: Any | None = None, *, observer: Any | None = None):
        super().__init__(page, interaction, observer=observer, check_filing_status=False)

    def search(
        self,
        pan: str,
        *,
        max_attempts: int = 5,
        cancel_event: threading.Event | None = None,
    ) -> list[PanRegistrationMatch]:
        value = str(pan or "").strip().upper()
        if not validate_pan(value).is_valid:
            raise ValueError("PAN must match the structure AAAAX9999A")
        _ensure_not_cancelled(cancel_event)
        self.page.goto(PAN_SEARCH_URL, wait_until="domcontentloaded", timeout=60_000)
        pan_box = self.page.locator("#for_gstin").first
        pan_box.wait_for(state="visible", timeout=DEFAULT_WAIT_MS)
        pan_box.click()
        pan_box.press("Control+A")
        pan_box.press("Backspace")
        pan_box.type(value, delay=35)
        self.page.wait_for_timeout(250)
        self._trigger_captcha(pan_box, value)

        if self.interaction is not None and self.interaction.automatic:
            data = self.interaction.search_pan(self, value, max_attempts=max_attempts, cancel_event=cancel_event)
            if str(data.get("errorCode") or "") in {"SWEB_9032", "SWEB_9035", "SWEB_10001"}:
                return []
            return self._parse_matches(data.get("gstinResList") or [])
        return self._search_with_manual_captcha(value, cancel_event=cancel_event)

    def _search_with_manual_captcha(
        self,
        value: str,
        *,
        cancel_event: threading.Event | None,
    ) -> list[PanRegistrationMatch]:
        captcha_image = self._wait_for_captcha_image_loaded(timeout_ms=20_000)
        manual_attempt = self.observer.manual_started(captcha_image, "search_taxpayer_pan") if self.observer else None
        cap = self._get_captcha_input()
        if cap is None:
            self._manual_finished(manual_attempt, "not_submitted", reason="captcha_input_missing")
            raise RuntimeError("Manual captcha input not found")
        self._install_manual_captcha_submitter()
        cap.click()

        matched_responses: list[Any] = []

        def _capture_response(response: Any) -> None:
            if PAN_API_PATH in response.url and response.request.method.upper() == "POST":
                matched_responses.append(response)

        self.page.on("response", _capture_response)
        deadline = time.monotonic() + MANUAL_CAPTCHA_TIMEOUT_SECONDS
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
                        manual_attempt = self.observer.manual_started(refreshed_image, "search_taxpayer_pan") if self.observer else None
                        self._focus_manual_captcha_input()
                        continue
                    if error_code in {"SWEB_9032", "SWEB_9035", "SWEB_10001"}:
                        self._manual_finished(manual_attempt, "accepted", response=response)
                        return []
                    if error_code:
                        self._manual_finished(
                            manual_attempt,
                            "unknown_failure",
                            response=response,
                            reason=error_code,
                        )
                        raise RuntimeError(f"PAN search failed: {error_code}")
                    self._manual_finished(manual_attempt, "accepted", response=response)
                    return self._parse_matches(data.get("gstinResList") or [])
                self.page.wait_for_timeout(150)
        finally:
            self.page.remove_listener("response", _capture_response)
            self._manual_finished(manual_attempt, "unknown_failure", reason="manual_flow_ended")
        self._manual_finished(manual_attempt, "unknown_failure", reason="manual_timeout")
        raise RuntimeError("Manual captcha timed out after 2 minutes")

    @staticmethod
    def _parse_matches(rows: list[dict[str, Any]]) -> list[PanRegistrationMatch]:
        matches: list[PanRegistrationMatch] = []
        for row in rows:
            gstin = str(row.get("gstin") or row.get("gstinNo") or "").strip().upper()
            if not re.fullmatch(r"[0-9A-Z]{15}", gstin):
                continue
            state_code = str(row.get("stateCd") or row.get("stateCode") or gstin[:2])
            matches.append(
                PanRegistrationMatch(
                    gstin=gstin,
                    state_code=state_code,
                    state_name=STATE_CODE_MAP.get(state_code, ""),
                    legal_name=str(row.get("lgnm") or row.get("legalName") or ""),
                    trade_name=str(row.get("tradeNam") or row.get("tradeName") or ""),
                    status=str(row.get("sts") or row.get("status") or ""),
                )
            )
        return matches
