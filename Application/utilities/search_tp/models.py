from __future__ import annotations

from dataclasses import dataclass
from typing import Any

GSTIN_SEARCH_URL = "https://services.gst.gov.in/services/searchtp"
GSTIN_API_PATH = "/services/api/search/taxpayerDetails"
DEFAULT_WAIT_MS = 30_000
MANUAL_CAPTCHA_TIMEOUT_SECONDS = 120
PORTAL_INVALID_GSTIN_NOTE = "portal_invalid_gstin"
PORTAL_INVALID_GSTIN_TEXT = (
    "The GSTIN/UIN that you have entered is invalid. Please enter a valid GSTIN/UIN."
)


@dataclass(frozen=True)
class SearchTpRecord:
    gstin: str
    legal_name: str = ""
    trade_name: str = ""
    registration_date: str = ""
    constitution: str = ""
    status: str = ""
    taxpayer_type: str = ""
    centre_jurisdiction: str = ""
    state_jurisdiction: str = ""
    principal_address: str = ""
    aadhaar_authenticated: str = ""
    aadhaar_auth_date: str = ""
    ekyc_verified: str = ""
    core_business_activity: str = ""
    business_activities: str = ""
    note: str = ""
    hsn_rows: list[dict[str, str]] | None = None
    filing_rows: list[dict[str, str]] | None = None
    frequency_rows: list[dict[str, str]] | None = None
    raw: dict[str, Any] | None = None
