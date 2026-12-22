from __future__ import annotations

from typing import Dict, List

CASE_TYPE_REGISTRY: Dict[str, Dict[str, object]] = {
    "Determination Of Tax": {
        "expected_tabs": ["INTIMATIONS", "NOTICES", "REPLIES", "ORDERS"],
        "docket_type": "full",
    },
    "Determination Of Tax MFY": {
        "expected_tabs": ["INTIMATIONS", "NOTICES", "REPLIES", "ORDERS"],
        "docket_type": "full",
    },
    "Voluntary Payment": {
        "expected_tabs": ["APPLICATIONS", "ACK./INTIMATION"],
        "docket_type": "full",
    },
    "Appeal": {
        "expected_tabs": [
            "APPLICATIONS",
            "NOTICES",
            "REPLIES",
            "ORDERS",
            "RECTIFICATION",
            "ADDITIONAL DOCUMENT",
            "WITHDRAWAL APPLICATION",
            "REMAND DETAILS",
            "UPLOAD OFFLINE APL-04 ORDERS",
        ],
        "docket_type": "full",
    },
    "Notice": {
        "expected_tabs": [],
        "docket_type": "file_only",
    },
    "Enforcement Case": {
        "expected_tabs": [
            "NOTICES",
            "REPLIES",
            "PROCEEDINGS",
            "ORDERS",
            "RECTIFICATION",
            "APPLICATION FOR RESTORATION",
        ],
        "docket_type": "full",
    },
    "Scrutiny Of Returns": {
        "expected_tabs": ["NOTICES", "REPLIES", "ORDERS"],
        "docket_type": "full",
    },
    "Rectification Of Orders": {
        "expected_tabs": ["APPLICATIONS", "NOTICES", "REPLIES", "ORDERS"],
        "docket_type": "full",
    },
    "UNKNOWN": {
        "expected_tabs": [],
        "docket_type": "unknown",
    },
}


def get_fallback_tabs(notice_type: str) -> List[str]:
    row = CASE_TYPE_REGISTRY.get((notice_type or "").strip(), {})
    tabs = row.get("expected_tabs") if isinstance(row, dict) else []
    return list(tabs or [])


def is_docket_less(notice_type: str) -> bool:
    row = CASE_TYPE_REGISTRY.get((notice_type or "").strip(), {})
    if not isinstance(row, dict):
        return False
    return str(row.get("docket_type") or "").lower() == "file_only"
