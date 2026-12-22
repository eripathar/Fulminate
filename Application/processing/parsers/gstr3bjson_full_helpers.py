"""
gstr3bjson_full_helpers.py
---------------------------
Low-level utilities and constants shared across the GSTR-3B full parser modules.
"""

from __future__ import annotations

import re
from decimal import Decimal, ROUND_HALF_UP
from typing import Any


# ---------------------------------------------------------------------------
# Constants
# ---------------------------------------------------------------------------

_MONTH_MAP = {
    "01": "Jan", "02": "Feb", "03": "Mar", "04": "Apr",
    "05": "May", "06": "Jun", "07": "Jul", "08": "Aug",
    "09": "Sep", "10": "Oct", "11": "Nov", "12": "Dec",
}

_ITC_AVL_TYPES = {
    "IMPG": "t4a1",
    "IMPS": "t4a2",
    "ISRC": "t4a3",
    "ISD":  "t4a4",
    "OTH":  "t4a5",
}
_ITC_REV_TYPES   = {"RUL": "t4b1", "OTH": "t4b2"}
_ITC_INELG_TYPES = {"RUL": "t4d1", "OTH": "t4d2"}

_TRANCD_OSUP = 30002
_TRANCD_RCM  = 30003


# ---------------------------------------------------------------------------
# Value helpers
# ---------------------------------------------------------------------------

def _f(val: Any) -> float:
    if val is None or val == "" or str(val).strip() == "-":
        return 0.0
    if isinstance(val, (int, float)):
        return float(val)
    try:
        return float(str(val).replace(",", "").strip())
    except ValueError:
        return 0.0


def _r(val: float) -> float:
    try:
        return float(Decimal(str(val)).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP))
    except Exception:
        return val


def _bytype(lst: Any, ty: str, fk: str) -> float:
    if not isinstance(lst, list):
        return 0.0
    for item in lst:
        if isinstance(item, dict) and str(item.get("ty", "")).upper() == ty.upper():
            return _f(item.get(fk, 0.0))
    return 0.0


def _sumlist(lst: Any, fk: str) -> float:
    if not isinstance(lst, list):
        return 0.0
    return sum(_f(i.get(fk, 0.0)) for i in lst if isinstance(i, dict))


def _period_label(code: str) -> str:
    s = str(code).strip().zfill(6)
    return f"{_MONTH_MAP.get(s[:2], s[:2])}-{s[2:]}"


def _parse_period(raw: str) -> str:
    s = str(raw or "").strip()
    if re.match(r"^(0[1-9]|1[0-2])(20\d{2})$", s):
        return s
    m = re.match(r"^(20\d{2})-(0[1-9]|1[0-2])$", s)
    if m:
        return m.group(2) + m.group(1)
    digits = re.sub(r"\D", "", s)
    if len(digits) == 6:
        return digits
    return s


def _unwrap(raw: dict) -> tuple[dict, dict]:
    """
    Unwrap any known portal JSON envelope.
    Returns (summary_data_dict, tax_payable_data_dict).
    Five envelope variants handled.
    """
    sdata: dict = {}
    for path in [
        lambda d: d["summary"]["data"],
        lambda d: d["gstr3b"],
        lambda d: d["data"],
        lambda d: d["return_data"],
        lambda d: d,
    ]:
        try:
            candidate = path(raw)
            if isinstance(candidate, dict) and "sup_details" in candidate:
                sdata = candidate
                break
        except (KeyError, TypeError):
            continue

    tdata: dict = {}
    for path in [
        lambda d: d["tax_payable"]["data"],
        lambda d: d["tax_pay_data"],
        lambda d: d,
    ]:
        try:
            candidate = path(raw)
            if isinstance(candidate, dict) and "returnsDbCdredList" in candidate:
                tdata = candidate
                break
        except (KeyError, TypeError):
            continue

    return sdata, tdata
