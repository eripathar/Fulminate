from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal, ROUND_HALF_UP
import re


@dataclass(frozen=True)
class GstTaxSplit:
    igst: float
    cgst: float
    sgst: float
    source_state: str
    place_state: str
    applied_rate: float
    is_derived: bool


def derive_gst_split_from_pos_and_rate(
    *,
    supplier_gstin: object,
    place_of_supply: object,
    taxable_value: object,
    rate: object,
    applicable_rate_percent: object = "",
) -> GstTaxSplit:
    source_state = state_code_from_gstin(supplier_gstin)
    place_state = state_code_from_place_of_supply(place_of_supply)
    taxable = _decimal(taxable_value)
    applied_rate = effective_gst_rate(rate, applicable_rate_percent)
    if not source_state or not place_state or taxable == 0 or applied_rate == 0:
        return GstTaxSplit(0.0, 0.0, 0.0, source_state, place_state, float(applied_rate), False)
    tax = _money(taxable * applied_rate / Decimal("100"))
    if source_state == place_state:
        half = _money(tax / Decimal("2"))
        return GstTaxSplit(0.0, float(half), float(half), source_state, place_state, float(applied_rate), True)
    return GstTaxSplit(float(tax), 0.0, 0.0, source_state, place_state, float(applied_rate), True)


def effective_gst_rate(rate: object, applicable_rate_percent: object = "") -> Decimal:
    base_rate = _decimal(rate)
    applicable_percent = _decimal(applicable_rate_percent)
    if applicable_percent > 0:
        return base_rate * applicable_percent / Decimal("100")
    return base_rate


def state_code_from_gstin(value: object) -> str:
    text = str(value or "").strip().upper()
    return text[:2] if len(text) >= 2 and text[:2].isdigit() else ""


def state_code_from_place_of_supply(value: object) -> str:
    text = str(value or "").strip()
    match = re.search(r"\b(\d{2})\b", text)
    return match.group(1) if match else ""


def _decimal(value: object) -> Decimal:
    text = str(value or "").replace(",", "").strip()
    if not text:
        return Decimal("0")
    try:
        return Decimal(text)
    except Exception:
        return Decimal("0")


def _money(value: Decimal) -> Decimal:
    return value.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


__all__ = [
    "GstTaxSplit",
    "derive_gst_split_from_pos_and_rate",
    "effective_gst_rate",
    "state_code_from_gstin",
    "state_code_from_place_of_supply",
]
