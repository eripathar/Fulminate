from __future__ import annotations

import re
from datetime import datetime
from zoneinfo import ZoneInfo

from Application.processing.ingestion.periods import get_fy_periods
from Application.tool_runtime.artifacts import get_return_artifact
from Application.tool_runtime.period_resolution import validate_period

INDIA_TIMEZONE = ZoneInfo("Asia/Kolkata")

_MONTHS = {
    "jan": 1, "january": 1, "feb": 2, "february": 2, "mar": 3, "march": 3,
    "apr": 4, "april": 4, "may": 5, "jun": 6, "june": 6, "jul": 7, "july": 7,
    "aug": 8, "august": 8, "sep": 9, "sept": 9, "september": 9,
    "oct": 10, "october": 10, "nov": 11, "november": 11, "dec": 12, "december": 12,
}
_MONTH_PATTERN = "|".join(sorted(_MONTHS, key=len, reverse=True))

_FORM_PATTERNS = (
    ("gstr1", re.compile(r"\b(?:gstr\s*1|gstr1|r1)\b")),
    ("gstr2a", re.compile(r"\b(?:gstr\s*2a|gstr2a|2a)\b")),
    ("gstr2b", re.compile(r"\b(?:gstr\s*2b|gstr2b|2b)\b")),
    ("gstr3b", re.compile(r"\b(?:gstr\s*3b|gstr3b|3b)\b")),
)
_DEFAULT_ARTIFACT = {
    "gstr1": "gstr1_pdf",
    "gstr2a": "gstr2a_json",
    "gstr2b": "gstr2b_json",
    "gstr3b": "gstr3b_pdf",
}
_FORMAT_ARTIFACT = {
    "gstr1": {"pdf": "gstr1_pdf", "zip": "gstr1_zip"},
    "gstr2a": {"json": "gstr2a_json"},
    "gstr2b": {"json": "gstr2b_json", "excel": "gstr2b_excel"},
    "gstr3b": {
        "json": "gstr3b_json",
        "pdf": "gstr3b_pdf",
        "filed": "gstr3b_pdf",
        "sysgen": "gstr3b_sysgen_pdf",
    },
}
_LEGACY_ARTIFACTS = {
    "GSTR1_zip": "gstr1_zip",
    "GSTR1_pdf": "gstr1_pdf",
    "GSTR2A_json": "gstr2a_json",
    "GSTR2B_json": "gstr2b_json",
    "GSTR2B_excel": "gstr2b_excel",
    "GSTR3B_json": "gstr3b_json",
    "GSTR3B_pdf": "gstr3b_pdf",
    "GSTR3B_sysgen_pdf": "gstr3b_sysgen_pdf",
    "ECL": "ecl",
    "ECRL": "ecrl",
    "ECRR": "ecrr",
}


class DownloadIntentError(ValueError):
    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code


def artifacts_from_legacy(values: object) -> tuple[str, ...]:
    result = []
    for raw in values if isinstance(values, (list, tuple)) else ():
        key = _LEGACY_ARTIFACTS.get(str(raw), str(raw).lower())
        if get_return_artifact(key) and key not in result:
            result.append(key)
    return tuple(result)


def resolve_download_artifacts(text: str) -> tuple[str, ...]:
    normalized = re.sub(r"\s+", " ", str(text or "").lower()).strip()
    results: list[str] = []
    matches: list[tuple[int, str, re.Match[str]]] = []
    for form, pattern in _FORM_PATTERNS:
        matches.extend((match.start(), form, match) for match in pattern.finditer(normalized))
    matches.sort(key=lambda item: item[0])
    for index, (start, form, match) in enumerate(matches):
        end = matches[index + 1][0] if index + 1 < len(matches) else len(normalized)
        segment = normalized[match.end():end]
        formats: list[str] = []
        if re.search(r"\b(?:sys\s*gen|sysgen|system generated|system pdf)\b", segment):
            formats.append("sysgen")
        if re.search(r"\bfiled\b", segment):
            formats.append("filed")
        for token in ("excel", "json", "pdf", "zip"):
            if re.search(rf"\b{token}\b", segment):
                formats.append(token)
        if not formats:
            keys = (_DEFAULT_ARTIFACT[form],)
        else:
            keys = tuple(
                _FORMAT_ARTIFACT.get(form, {}).get(fmt, "")
                for fmt in formats
            )
            if any(not key for key in keys):
                raise DownloadIntentError(
                    "unsupported_artifact",
                    f"The requested format is not supported for {form.upper()}.",
                )
        for key in keys:
            if key and key not in results:
                results.append(key)
    for token, key in (("ecl", "ecl"), ("ecrl", "ecrl"), ("ecrr", "ecrr")):
        if re.search(rf"\b{token}\b", normalized) and key not in results:
            results.append(key)
    return tuple(results or ("gstr2b_json",))


def resolve_download_periods(
    original_text: str,
    topbar_periods: tuple[str, ...],
    *,
    now: datetime | None = None,
) -> tuple[str, ...]:
    text = str(original_text or "").lower()
    if re.search(r"\bqrmp\b|\bquarterly\b", text):
        raise DownloadIntentError(
            "qrmp_not_supported",
            "QRMP period expansion is not supported yet. Choose concrete monthly periods.",
        )
    clock = (now or datetime.now(INDIA_TIMEZONE)).astimezone(INDIA_TIMEZONE)
    if re.search(r"\bprevious\s+month\b|\blast\s+month\b", text):
        year, month = (clock.year - 1, 12) if clock.month == 1 else (clock.year, clock.month - 1)
        return (f"{month:02d}{year}",)
    if re.search(r"\bcurrent\s+month\b|\bthis\s+month\b", text):
        return (f"{clock.month:02d}{clock.year}",)
    fy_match = re.search(r"\bfy\s*(20\d{2})\s*[-/]\s*(\d{2,4})\b", text)
    if fy_match:
        return tuple(get_fy_periods(f"{fy_match.group(1)}-{fy_match.group(2)[-2:]}"))
    numeric = []
    for match in re.finditer(r"(?<!\d)(0[1-9]|1[0-2])((?:20)?\d{2})(?!\d)", text):
        year = _normalize_year(match.group(2))
        numeric.append(validate_period(f"{match.group(1)}{year}"))
    if numeric:
        return tuple(dict.fromkeys(numeric))
    tokens = [
        (match.start(), _MONTHS[match.group(1)], _normalize_year(match.group(2)))
        for match in re.finditer(rf"\b({_MONTH_PATTERN})(?:\s+((?:20)?\d{{2}}))?\b", text)
    ]
    if not tokens:
        if not topbar_periods:
            raise DownloadIntentError(
                "period_required",
                "Choose a period in the topbar, then send the command again.",
            )
        return tuple(validate_period(period) for period in topbar_periods)
    fy_start = _topbar_fy_start(topbar_periods)
    concrete = [
        (position, month, year or _year_for_fy_month(fy_start, month))
        for position, month, year in tokens
    ]
    if len(concrete) >= 2 and _has_range_connector(text, concrete[0][0], concrete[1][0]):
        _, start_month, start_year = concrete[0]
        _, end_month, end_year = concrete[1]
        if tokens[0][2] is None and tokens[1][2] is None and start_month > end_month:
            raise DownloadIntentError(
                "period_required",
                "Specify the year or financial year for a range crossing March and April.",
            )
        return _month_range(start_month, start_year, end_month, end_year)
    return tuple(
        dict.fromkeys(f"{month:02d}{year}" for _, month, year in concrete)
    )


def artifact_labels(keys: tuple[str, ...]) -> str:
    labels = [
        artifact.display_name
        for key in keys
        if (artifact := get_return_artifact(key)) is not None
    ]
    return ", ".join(labels)


def _normalize_year(value: str | None) -> int | None:
    if not value:
        return None
    number = int(value)
    return 2000 + number if number < 100 else number


def _topbar_fy_start(periods: tuple[str, ...]) -> int:
    if not periods:
        raise DownloadIntentError(
            "period_required",
            "Choose a period in the topbar so yearless months can be resolved.",
        )
    period = validate_period(periods[0])
    month, year = int(period[:2]), int(period[2:])
    return year if month >= 4 else year - 1


def _year_for_fy_month(fy_start: int, month: int) -> int:
    return fy_start if month >= 4 else fy_start + 1


def _has_range_connector(text: str, first: int, second: int) -> bool:
    return bool(re.search(r"\b(?:to|through|until)\b|[-–]", text[first:second]))


def _month_range(start_month: int, start_year: int, end_month: int, end_year: int) -> tuple[str, ...]:
    start = start_year * 12 + start_month - 1
    end = end_year * 12 + end_month - 1
    if end < start or end - start > 23:
        raise DownloadIntentError("invalid_period", "The requested period range is invalid.")
    return tuple(f"{value % 12 + 1:02d}{value // 12}" for value in range(start, end + 1))
