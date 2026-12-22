"""Auditable Tamil Nadu E-Way Bill threshold and HSN exemption rules."""

from __future__ import annotations

from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
import re

import pandas as pd


TN_STATE_CODE = "33"
TN_INTRASTATE_THRESHOLD = 100_000
INTERSTATE_THRESHOLD = 50_000
TN_NOTIFICATION_EFFECTIVE_FROM = "2018-06-02"

REFERENCE_DIR = Path(__file__).with_name("reference_data") / "tamil_nadu"
HSN_MASTER_PATH = REFERENCE_DIR / "TN_EWaybill_Exemption_HSN_Master.xlsx"


@dataclass(frozen=True)
class TnEwbDecision:
    status: str
    display: str
    threshold: int
    is_interstate: bool
    hsn: str
    notification_reference: str
    exemption_item: str
    match_type: str
    notes: str


def classify_tn_ewb_requirement(
    *,
    supplier_gstin: object,
    place_of_supply: object,
    invoice_value: object,
    hsn: object = "",
    ewb_exists: bool,
) -> TnEwbDecision:
    """Classify one supply using only the supplied Tamil Nadu source files."""
    supplier_state = _state_code(supplier_gstin)
    pos_state = _state_code(place_of_supply)
    is_interstate = bool(supplier_state and pos_state and supplier_state != pos_state)
    value = _number(invoice_value)
    clean_hsn = _clean_hsn(hsn)

    exemption = find_tn_hsn_exemption(clean_hsn, is_interstate=is_interstate)
    if exemption is not None:
        return TnEwbDecision(
            status="voluntary_exempt_hsn" if ewb_exists else "exempt_hsn",
            display="Voluntary EWB - exempt HSN" if ewb_exists else "EWB Not Required - exempt HSN",
            threshold=0,
            is_interstate=is_interstate,
            hsn=clean_hsn,
            notification_reference=exemption["notification_reference"],
            exemption_item=exemption["exemption_item"],
            match_type=exemption["match_type"],
            notes=exemption["notes"],
        )

    threshold = INTERSTATE_THRESHOLD if is_interstate else TN_INTRASTATE_THRESHOLD
    threshold_reference = (
        "Rule 138 threshold - ₹50,000 interstate"
        if is_interstate
        else "Tamil Nadu Notification No. 09/2018 dated 31-May-2018 - ₹1,00,000 intrastate"
    )
    if value <= threshold:
        return TnEwbDecision(
            status="voluntary_below_threshold" if ewb_exists else "below_threshold",
            display="Voluntary EWB - below threshold" if ewb_exists else "EWB Not Required - below threshold",
            threshold=threshold,
            is_interstate=is_interstate,
            hsn=clean_hsn,
            notification_reference=threshold_reference,
            exemption_item="",
            match_type="value_threshold",
            notes=f"Invoice value ₹{value:,.2f} does not exceed ₹{threshold:,.2f}",
        )
    return TnEwbDecision(
        status="ewb_present" if ewb_exists else "ewb_missing",
        display="EWB Present" if ewb_exists else "EWB Missing (above threshold)",
        threshold=threshold,
        is_interstate=is_interstate,
        hsn=clean_hsn,
        notification_reference=threshold_reference,
        exemption_item="",
        match_type="value_threshold",
        notes=f"Invoice value ₹{value:,.2f} exceeds ₹{threshold:,.2f}",
    )


def find_tn_hsn_exemption(hsn: object, *, is_interstate: bool) -> dict[str, str] | None:
    """Return an exact expanded-HSN match from the supplied master."""
    clean_hsn = _clean_hsn(hsn)
    if not clean_hsn:
        return None
    matches = _load_hsn_master().get(clean_hsn, ())
    applicable = [
        row for row in matches
        if not is_interstate or row["applies_interstate"]
    ]
    if not applicable:
        return None
    references = sorted({row["notification_reference"] for row in applicable})
    items = sorted({row["exemption_item"] for row in applicable if row["exemption_item"]})
    match_types = sorted({row["match_type"] for row in applicable if row["match_type"]})
    return {
        "notification_reference": " | ".join(references),
        "exemption_item": " | ".join(items),
        "match_type": " | ".join(match_types),
        "notes": f"Exact expanded HSN {clean_hsn} found in the stored Tamil Nadu exemption master",
    }


@lru_cache(maxsize=1)
def _load_hsn_master() -> dict[str, tuple[dict[str, object], ...]]:
    if not HSN_MASTER_PATH.exists():
        raise FileNotFoundError(f"Tamil Nadu EWB exemption master not found: {HSN_MASTER_PATH}")
    frame = pd.read_excel(
        HSN_MASTER_PATH,
        sheet_name="TN EWaybill Exemptions",
        dtype=str,
    ).fillna("")
    grouped: dict[str, list[dict[str, object]]] = {}
    for row in frame.to_dict("records"):
        hsn = _clean_hsn(row.get("HSN Code"))
        if not hsn:
            continue
        applicability = str(row.get("Applicability") or "").strip()
        reference = " ".join(
            part for part in (
                str(row.get("Notification No.") or "").strip(),
                str(row.get("Notification Date") or "").strip(),
            )
            if part
        )
        grouped.setdefault(hsn, []).append({
            "notification_reference": reference,
            "exemption_item": str(row.get("Exemption Line Item (as per Notification)") or "").strip(),
            "match_type": str(row.get("Match Type") or "").strip(),
            "applies_interstate": applicability.casefold().startswith("both"),
        })
    return {key: tuple(value) for key, value in grouped.items()}


def _clean_hsn(value: object) -> str:
    return re.sub(r"\D", "", str(value or ""))


def _state_code(value: object) -> str:
    text = str(value or "").strip()
    return text[:2] if len(text) >= 2 and text[:2].isdigit() else ""


def _number(value: object) -> float:
    try:
        return round(float(value or 0), 2)
    except Exception:
        return 0.0


__all__ = [
    "HSN_MASTER_PATH",
    "INTERSTATE_THRESHOLD",
    "TN_INTRASTATE_THRESHOLD",
    "TnEwbDecision",
    "classify_tn_ewb_requirement",
    "find_tn_hsn_exemption",
]
