"""Deterministic parser for the E-Way Bill portal's `TO GSTIN Info` field."""

from __future__ import annotations

from dataclasses import dataclass, asdict
import re


GSTIN_RE = re.compile(r"^\s*([0-9A-Z]{15})\b", re.IGNORECASE)
PINCODE_RE = re.compile(r"\b(?:[A-Za-z][A-Za-z .'-]*-)?[1-9][0-9]{5}\b")

ADDRESS_KEYWORDS = (
    "Industrial Estate", "Industrial Area", "Ground Floor", "Second Floor",
    "First Floor", "Third Floor", "Delivery Address", "Door No", "House No",
    "Survey No", "Plot No", "Shop No", "Ward No", "Bldg", "Building",
    "Apartment", "Compound", "Village", "Sector", "Colony", "Layout",
    "Market", "Bazaar", "Bazar", "Circle", "Behind", "Phase", "Block",
    "Flat", "Unit", "Plot", "Near", "Opp.", "Opp", "Road", "Street",
    "Lane", "Gali", "Cross", "Marg", "Nagar", "Apt", "S No", "No.",
    "No", "Rd", "St",
)

BUSINESS_ENDINGS = (
    "Limited", "Ltd", "Private", "Pvt", "Pvt.", "LLP", "Traders", "Trading",
    "Retail", "Exports", "Impex", "Company", "Co.", "Industries", "Foods",
    "Mills", "Sons", "Enterprises", "Agency", "Agencies", "Store", "Stores",
    "Bros", "Brothers",
)


@dataclass(frozen=True)
class EwaybillPartyInfo:
    gstin: str
    customer_name: str
    customer_address: str
    address_start_method: str
    address_start_token: str = ""

    def to_dict(self) -> dict[str, str]:
        return asdict(self)


def parse_to_gstin_info(value: object) -> dict[str, str]:
    """Extract GSTIN, customer name, address, and the split diagnostic."""
    original = _cleanup(value)
    if not original:
        return EwaybillPartyInfo("", "", "", "empty").to_dict()

    gstin = ""
    remaining = original
    match = GSTIN_RE.match(original)
    if match:
        gstin = match.group(1).upper()
        remaining = _cleanup(original[match.end() :])

    if not remaining:
        return EwaybillPartyInfo(gstin, gstin or original, "", "gstin_only").to_dict()

    keyword_match = _earliest_keyword(remaining)
    if keyword_match is not None:
        start, token = keyword_match
        suffix_end = _last_business_ending_end(remaining[:start])
        if suffix_end is not None and _cleanup(remaining[suffix_end:start]):
            start = suffix_end
            token = f"after business suffix before {token}"
        name, address = remaining[:start], remaining[start:]
        return _result(gstin, name, address, "keyword", token)

    pincode_match = PINCODE_RE.search(remaining)
    if pincode_match is not None:
        start = _previous_word_start(remaining, pincode_match.start())
        suffix_end = _last_business_ending_end(remaining[:pincode_match.start()])
        if suffix_end is not None and _cleanup(remaining[suffix_end:pincode_match.start()]):
            start = suffix_end
        name, address = remaining[:start], remaining[start:]
        if _cleanup(name):
            return _result(gstin, name, address, "pincode", pincode_match.group(0))

    suffix_end = _last_business_ending_end(remaining)
    if suffix_end is not None and _cleanup(remaining[suffix_end:]):
        return _result(
            gstin,
            remaining[:suffix_end],
            remaining[suffix_end:],
            "company_suffix",
            _cleanup(remaining[:suffix_end]).split()[-1],
        )

    words = list(re.finditer(r"\S+", remaining))
    if len(words) <= 2:
        return _result(gstin, remaining, "", "short_text")
    split_at = words[2].start()
    return _result(gstin, remaining[:split_at], remaining[split_at:], "fallback_first_two_words")


def _earliest_keyword(text: str) -> tuple[int, str] | None:
    best: tuple[int, int, str] | None = None
    for keyword in ADDRESS_KEYWORDS:
        pattern = re.compile(
            rf"(?<![A-Za-z0-9]){re.escape(keyword)}(?=$|[\s,./#&()-]|\d)",
            re.IGNORECASE,
        )
        match = pattern.search(text)
        if match is None:
            continue
        candidate = (match.start(), -len(keyword), match.group(0))
        if best is None or candidate < best:
            best = candidate
    return None if best is None else (best[0], best[2])


def _previous_word_start(text: str, before: int) -> int:
    prefix = text[:before].rstrip(" ,")
    matches = list(re.finditer(r"\S+", prefix))
    return matches[-1].start() if matches else 0


def _last_business_ending_end(text: str) -> int | None:
    best_end: int | None = None
    for ending in BUSINESS_ENDINGS:
        pattern = re.compile(
            rf"(?<![A-Za-z0-9]){re.escape(ending)}(?=$|[\s,./#&()-])",
            re.IGNORECASE,
        )
        for match in pattern.finditer(text):
            if best_end is None or match.end() > best_end:
                best_end = match.end()
    return best_end


def _result(gstin: str, name: object, address: object, method: str, token: str = "") -> dict[str, str]:
    clean_name = _remove_gstin(_cleanup(name), gstin)
    clean_address = _remove_gstin(_cleanup(address), gstin)
    if not clean_name and clean_address:
        first, separator, rest = clean_address.partition(" ")
        clean_name = first
        clean_address = rest if separator else ""
    return EwaybillPartyInfo(
        gstin=gstin,
        customer_name=clean_name or gstin,
        customer_address=clean_address,
        address_start_method=method,
        address_start_token=_cleanup(token),
    ).to_dict()


def _remove_gstin(text: str, gstin: str) -> str:
    return _cleanup(re.sub(re.escape(gstin), "", text, flags=re.IGNORECASE)) if gstin else text


def _cleanup(value: object) -> str:
    text = "" if value is None else str(value)
    text = re.sub(r",{2,}", ",", text)
    return re.sub(r"\s+", " ", text).strip(" ,")


__all__ = ["EwaybillPartyInfo", "parse_to_gstin_info"]
