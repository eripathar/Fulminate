from __future__ import annotations

import re
from dataclasses import dataclass

GSTIN_CHARS = "0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZ"

STATE_CODE_MAP: dict[str, str] = {
    "01": "Jammu and Kashmir", "02": "Himachal Pradesh", "03": "Punjab", "04": "Chandigarh",
    "05": "Uttarakhand", "06": "Haryana", "07": "Delhi", "08": "Rajasthan",
    "09": "Uttar Pradesh", "10": "Bihar", "11": "Sikkim", "12": "Arunachal Pradesh",
    "13": "Nagaland", "14": "Manipur", "15": "Mizoram", "16": "Tripura",
    "17": "Meghalaya", "18": "Assam", "19": "West Bengal", "20": "Jharkhand",
    "21": "Odisha", "22": "Chhattisgarh", "23": "Madhya Pradesh", "24": "Gujarat",
    "25": "Daman and Diu (legacy)", "26": "Dadra and Nagar Haveli and Daman and Diu",
    "27": "Maharashtra", "28": "Andhra Pradesh (legacy)", "29": "Karnataka", "30": "Goa",
    "31": "Lakshadweep", "32": "Kerala", "33": "Tamil Nadu", "34": "Puducherry",
    "35": "Andaman and Nicobar Islands", "36": "Telangana", "37": "Andhra Pradesh",
    "38": "Ladakh", "97": "Other Territory", "99": "Centre Jurisdiction",
}
VALID_STATE_CODES = frozenset(STATE_CODE_MAP)

PAN_ENTITY_CODES: dict[str, str] = {
    "P": "Individual", "C": "Company", "H": "Hindu Undivided Family (HUF)",
    "F": "Firm / LLP", "A": "Association of Persons (AOP)", "T": "Trust",
    "B": "Body of Individuals (BOI)", "L": "Local Authority",
    "J": "Artificial Juridical Person", "G": "Government",
}
VALID_PAN_ENTITY_CODES = frozenset(PAN_ENTITY_CODES)
GSTIN_PATTERN = re.compile(r"^[0-9]{2}[A-Z]{5}[0-9]{4}[A-Z][1-9A-Z]Z[A-Z0-9]$")
PAN_PATTERN = re.compile(r"^[A-Z]{3}[PCHFATBLJG][A-Z][0-9]{4}[A-Z]$")
# GST return schemas include serial-based registrations and PAN/TAN variants.
# https://docs.enriched-api.vayana.com/components/schema/#patterns-and-formats
_SUPPLIER_SERIAL_GSTIN_PATTERN = re.compile(
    r"[0-9]{4}[A-Z]{3}[0-9]{5}(?:UN|ON|NR)[A-Z0-9]|99[0-9]{2}[A-Z]{3}[0-9]{5}OS[A-Z0-9]"
)
_SUPPLIER_TDS_GSTIN_PATTERN = re.compile(r"[0-9]{2}[A-Z]{4}[A-Z0-9][0-9]{4}[A-Z][1-9A-Z]D[A-Z0-9]")
_SUPPLIER_PAN_VARIANT_MARKERS = frozenset("123456789ABCDEFGHIJS")


@dataclass(frozen=True)
class ValidationIssue:
    code: str
    position: int | None
    message: str


@dataclass(frozen=True)
class PanValidationResult:
    raw: str
    pan: str
    is_valid: bool
    message: str
    issues: tuple[ValidationIssue, ...]
    entity_code: str | None = None
    entity_type: str | None = None
    surname_initial: str | None = None


@dataclass(frozen=True)
class GstinValidationResult:
    raw: str
    gstin: str
    is_valid: bool
    message: str
    issues: tuple[ValidationIssue, ...] = ()
    state_code: str | None = None
    state_name: str | None = None
    pan: str | None = None
    pan_entity_code: str | None = None
    pan_entity_type: str | None = None
    registration_code: str | None = None
    registration_number: int | None = None
    checksum_expected: str | None = None


def normalize_text(value: object) -> str:
    return re.sub(r"\s+", " ", str(value or "")).strip().upper()


def normalize_gstin(value: object) -> str:
    return re.sub(r"\s+", "", str(value or "")).upper()


def normalize_pan(value: object) -> str:
    return re.sub(r"\s+", "", str(value or "")).upper()


def get_state_name(code: str | None) -> str | None:
    return STATE_CODE_MAP.get(str(code or "").zfill(2))


def is_valid_state_code(code: object) -> bool:
    return str(code or "").zfill(2) in VALID_STATE_CODES


def compute_mod36_checksum(body14: str) -> str:
    if len(body14) != 14 or any(char not in GSTIN_CHARS for char in body14):
        raise ValueError("GSTIN checksum requires 14 uppercase alphanumeric characters")
    total = 0
    for index, char in enumerate(body14):
        value = GSTIN_CHARS.index(char)
        product = value * (1 if index % 2 == 0 else 2)
        total += (product // 36) + (product % 36)
    return GSTIN_CHARS[(36 - total % 36) % 36]


def _dedupe_issues(issues: list[ValidationIssue]) -> tuple[ValidationIssue, ...]:
    return tuple(dict.fromkeys(issues))


def validate_pan(value: object) -> PanValidationResult:
    raw = str(value or "")
    pan = normalize_pan(raw)
    issues: list[ValidationIssue] = []
    if len(pan) != 10:
        issue = ValidationIssue("INVALID_LENGTH", None, f"PAN must be exactly 10 characters (got {len(pan)})")
        return PanValidationResult(raw, pan, False, issue.message, (issue,))
    if not pan[:3].isalpha():
        issues.append(ValidationIssue("INVALID_PREFIX", 0, "PAN characters 1-3 must be alphabetic"))
    entity_code = pan[3]
    if entity_code not in VALID_PAN_ENTITY_CODES:
        issues.append(ValidationIssue("INVALID_ENTITY_CODE", 3, f"PAN 4th character '{entity_code}' is invalid"))
    if not pan[4].isalpha():
        issues.append(ValidationIssue("INVALID_NAME_INITIAL", 4, "PAN 5th character must be alphabetic"))
    if not pan[5:9].isdigit():
        issues.append(ValidationIssue("INVALID_SERIAL_DIGITS", 5, "PAN characters 6-9 must be numeric"))
    if not pan[9].isalpha():
        issues.append(ValidationIssue("INVALID_CHECK_CHAR", 9, "PAN 10th character must be alphabetic"))
    if not PAN_PATTERN.fullmatch(pan):
        issues.append(ValidationIssue("INVALID_FORMAT", None, "PAN does not match expected structure AAAAX9999A"))
    deduped = _dedupe_issues(issues)
    return PanValidationResult(
        raw, pan, not deduped, "Valid PAN" if not deduped else deduped[0].message, deduped,
        entity_code if entity_code in VALID_PAN_ENTITY_CODES else None,
        PAN_ENTITY_CODES.get(entity_code),
        pan[4] if pan[4].isalpha() else None,
    )


def validate_gstin(value: object) -> GstinValidationResult:
    raw = str(value or "")
    gstin = normalize_gstin(raw)
    if len(gstin) != 15:
        issue = ValidationIssue("INVALID_LENGTH", None, f"GSTIN must be exactly 15 characters (got {len(gstin)})")
        return GstinValidationResult(raw, gstin, False, issue.message, (issue,))

    issues: list[ValidationIssue] = []
    state_code = gstin[:2]
    if not state_code.isdigit():
        issues.append(ValidationIssue("INVALID_STATE_CODE_FORMAT", 0, "First two characters must be digits"))
    elif not is_valid_state_code(state_code):
        issues.append(ValidationIssue("INVALID_STATE_CODE", 0, f"State code '{state_code}' is invalid"))

    pan = gstin[2:12]
    pan_result = validate_pan(pan)
    for issue in pan_result.issues:
        issues.append(ValidationIssue(f"PAN_{issue.code}", None if issue.position is None else issue.position + 2, issue.message))

    registration_code = gstin[12]
    registration_number = None
    if not re.fullmatch(r"[1-9A-Z]", registration_code):
        issues.append(ValidationIssue("INVALID_REGISTRATION_CODE", 12, "13th character must be 1-9 or A-Z"))
    else:
        registration_number = int(registration_code) if registration_code.isdigit() else 10 + ord(registration_code) - ord("A")
    if gstin[13] != "Z":
        issues.append(ValidationIssue("INVALID_14TH_CHAR", 13, "Character 14 must be Z"))
    if not GSTIN_PATTERN.fullmatch(gstin):
        issues.append(ValidationIssue("INVALID_FORMAT", None, "GSTIN does not match the expected structure"))

    checksum_expected = None
    try:
        checksum_expected = compute_mod36_checksum(gstin[:14])
        if checksum_expected != gstin[14]:
            issues.append(ValidationIssue("CHECKSUM_MISMATCH", 14, f"Checksum mismatch: expected '{checksum_expected}'"))
    except ValueError:
        issues.append(ValidationIssue("UNRECOGNIZED_CHARACTERS", None, "GSTIN contains unsupported characters"))

    deduped = _dedupe_issues(issues)
    return GstinValidationResult(
        raw, gstin, not deduped, "Valid GSTIN" if not deduped else deduped[0].message, deduped,
        state_code if is_valid_state_code(state_code) else None, get_state_name(state_code), pan,
        pan_result.entity_code, pan_result.entity_type,
        registration_code if re.fullmatch(r"[1-9A-Z]", registration_code) else None,
        registration_number, checksum_expected,
    )


def validate_supplier_gstin(value: object) -> GstinValidationResult:
    """Check GST return supplier identities, including registrations outside the regular PAN format."""
    regular = validate_gstin(value)
    if regular.is_valid or not regular.state_code:
        return regular

    gstin = regular.gstin
    pan_variant = (
        gstin[13] in _SUPPLIER_PAN_VARIANT_MARKERS
        and gstin[-1] in GSTIN_CHARS
        and regular.registration_code is not None
        and PAN_PATTERN.fullmatch(gstin[2:12]) is not None
    )
    if not (pan_variant or _SUPPLIER_SERIAL_GSTIN_PATTERN.fullmatch(gstin) or _SUPPLIER_TDS_GSTIN_PATTERN.fullmatch(gstin)):
        return regular

    expected = regular.checksum_expected
    if gstin[-1] != expected:
        issue = ValidationIssue("CHECKSUM_MISMATCH", 14, f"Checksum mismatch: expected '{expected}'")
        return GstinValidationResult(regular.raw, gstin, False, issue.message, (issue,),
                                    regular.state_code, regular.state_name, checksum_expected=expected)
    return GstinValidationResult(regular.raw, gstin, True, "Valid GSTIN format", state_code=regular.state_code,
                                state_name=regular.state_name, checksum_expected=expected)
