from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Optional

from Application.chatbot.intent_parser import IntentParser


DOWNLOAD_FORMAT_KEYS = {
    ("GSTR-1", "zip"): "GSTR1_zip",
    ("GSTR-1", "pdf"): "GSTR1_pdf",
    ("GSTR-2A", "json"): "GSTR2A_json",
    ("GSTR-2B", "json"): "GSTR2B_json",
    ("GSTR-2B", "excel"): "GSTR2B_excel",
    ("GSTR-3B", "json"): "GSTR3B_json",
    ("GSTR-3B", "pdf"): "GSTR3B_pdf",
    ("GSTR-3B", "sysgen_pdf"): "GSTR3B_sysgen_pdf",
}

DEFAULT_FORMATS = {
    "GSTR-1": "pdf",
    "GSTR-2A": "json",
    "GSTR-2B": "json",
    "GSTR-3B": "pdf",
}

CONSO_TYPES = {
    "GSTR-1": "gstr1",
    "GSTR-2B": "gstr2b",
    "GSTR-3B": "gstr3b",
}

CONSO_DEFAULT_DOWNLOADS = {
    "gstr1": ["GSTR1_zip"],
    "gstr2b": ["GSTR2B_json"],
    "gstr3b": ["GSTR3B_json"],
}


@dataclass(frozen=True)
class ParsedSlotCommand:
    intent: str
    confidence: float
    form: Optional[str] = None
    format: Optional[str] = None
    from_month: Optional[str] = None
    to_month: Optional[str] = None
    client_query: Optional[str] = None
    missing_slots: list[str] = field(default_factory=list)
    normalized_command: str = ""
    user_facing_message: str = ""
    error_type: Optional[str] = None
    reco_kind: Optional[str] = None
    download_first: bool = False
    all_data: bool = False


def parse_slot_command(text: str) -> ParsedSlotCommand:
    raw = str(text or "").strip()
    normalized = _normalize_text(raw)
    if not normalized:
        return _unknown("Type a command when you're ready.")

    blocked = _blocked_action_message(normalized)
    if blocked:
        return ParsedSlotCommand(
            "unsupported",
            0.98,
            user_facing_message=blocked,
            error_type="unsupported_intent",
        )

    period = _extract_period_range(raw)
    client_query = _extract_client_query(raw)
    form = _extract_form(normalized)
    format_name = _extract_format(normalized, form)

    if _is_login(normalized):
        return ParsedSlotCommand(
            "login",
            0.94,
            client_query=client_query,
            normalized_command="login",
            user_facing_message="Start portal login.",
        )

    reco_kind = _extract_reco_kind(normalized)
    if reco_kind:
        return ParsedSlotCommand(
            "reco",
            0.95,
            from_month=period[0] if period else None,
            to_month=period[1] if period else None,
            client_query=client_query,
            normalized_command=f"open {reco_kind} reconciliation",
            user_facing_message="Open the requested reconciliation.",
            reco_kind=reco_kind,
        )

    if _is_conso(normalized):
        if not form or form not in CONSO_TYPES:
            return ParsedSlotCommand(
                "conso",
                0.88,
                from_month=period[0] if period else None,
                to_month=period[1] if period else None,
                client_query=client_query,
                missing_slots=["form"],
                normalized_command="run conso",
                user_facing_message="Which Conso should I run: GSTR 1, GSTR 2B, or GSTR 3B?",
                download_first=_is_download(normalized),
            )
        return ParsedSlotCommand(
            "conso",
            0.96,
            form=form,
            from_month=period[0] if period else None,
            to_month=period[1] if period else None,
            client_query=client_query,
            normalized_command=f"run {form} conso",
            user_facing_message=f"Run {form} Conso.",
            download_first=_is_download(normalized),
        )

    if _is_download(normalized):
        all_data = bool(re.search(r"\ball\s+(data|returns|files)\b", normalized))
        if all_data:
            return ParsedSlotCommand(
                "download",
                0.94,
                from_month=period[0] if period else None,
                to_month=period[1] if period else None,
                client_query=client_query,
                normalized_command="download all eligible data",
                user_facing_message="Download all eligible data for the selected period.",
                all_data=True,
            )
        if not form:
            return ParsedSlotCommand(
                "download",
                0.82,
                from_month=period[0] if period else None,
                to_month=period[1] if period else None,
                client_query=client_query,
                missing_slots=["form"],
                normalized_command="download return",
                user_facing_message="Which return should I download: GSTR 1, GSTR 2A, GSTR 2B, or GSTR 3B?",
            )
        format_name = format_name or DEFAULT_FORMATS[form]
        if (form, format_name) not in DOWNLOAD_FORMAT_KEYS:
            allowed = _allowed_formats(form)
            return ParsedSlotCommand(
                "download",
                0.9,
                form=form,
                format=format_name,
                from_month=period[0] if period else None,
                to_month=period[1] if period else None,
                client_query=client_query,
                normalized_command=f"download {form} {format_name}",
                user_facing_message=f"{form} {format_name.replace('_', ' ').upper()} is not available. Choose {allowed}.",
                error_type="invalid_format",
            )
        return ParsedSlotCommand(
            "download",
            0.97,
            form=form,
            format=format_name,
            from_month=period[0] if period else None,
            to_month=period[1] if period else None,
            client_query=client_query,
            normalized_command=f"download {form} {format_name}",
            user_facing_message=f"Download {form} {format_name.replace('_', ' ').upper()}.",
        )

    return _unknown("I can help with download, Conso, reco, and login for now.")


def download_key_for(parsed: ParsedSlotCommand) -> Optional[str]:
    if not parsed.form or not parsed.format:
        return None
    return DOWNLOAD_FORMAT_KEYS.get((parsed.form, parsed.format))


def conso_type_for(parsed: ParsedSlotCommand) -> Optional[str]:
    if not parsed.form:
        return None
    return CONSO_TYPES.get(parsed.form)


def _normalize_text(text: str) -> str:
    value = text.lower()
    value = re.sub(r"\b(gsrt|gst\s*r|g\s*s\s*t\s*r)\b", "gstr", value)
    value = re.sub(r"\bgstr\s*[-_]?\s*(1|2a|2b|3b)\b", r"gstr\1", value)
    value = re.sub(r"\b(2|3)\s+([ab])\b", r"\1\2", value)
    value = re.sub(r"\bsys\s*gen\s*pdf\b", "sysgenpdf", value)
    value = re.sub(r"\s+", " ", value).strip()
    return value


def _is_download(text: str) -> bool:
    return bool(re.search(r"\b(download|down|dwn|get|fetch|pull)\b", text))


def _is_conso(text: str) -> bool:
    return bool(re.search(r"\b(conso|consolidat(?:e|ed|ion)?)\b", text))


def _is_login(text: str) -> bool:
    return bool(re.search(r"\b(login|log in|signin|sign in|portal login)\b", text))


def _extract_form(text: str) -> Optional[str]:
    has_action_context = bool(re.search(r"\b(gstr|download|down|dwn|get|fetch|pull|conso|reco|reconcile|compare)\b", text))
    if re.search(r"\b(gstr1|r1)\b", text) or re.search(r"\b1\b", text) and has_action_context:
        return "GSTR-1"
    if re.search(r"\b(gstr2a|2a)\b", text):
        return "GSTR-2A"
    if re.search(r"\b(gstr2b|2b)\b", text):
        return "GSTR-2B"
    if re.search(r"\b(gstr3b|3b)\b", text):
        return "GSTR-3B"
    return None


def _extract_format(text: str, form: Optional[str]) -> Optional[str]:
    if re.search(r"\b(sysgenpdf|sysgen|system generated|system pdf)\b", text):
        return "sysgen_pdf"
    if re.search(r"\b(excel|xlsx)\b", text):
        return "excel"
    if re.search(r"\b(pdf|summary)\b", text):
        return "pdf"
    if re.search(r"\b(zip)\b", text):
        return "zip"
    if re.search(r"\b(json|jsn)\b", text):
        return "json"
    if re.search(r"\b(detail|detailed)\b", text):
        if form == "GSTR-1":
            return "zip"
        if form == "GSTR-3B":
            return "json"
    return None


def _extract_reco_kind(text: str) -> Optional[str]:
    if not re.search(r"\b(reco|reconcile|compare|match|vs|versus)\b", text):
        return None
    if re.search(r"\b(2b|gstr2b)\b", text) and re.search(r"\b(books?|purchase)\b", text):
        return "purchase_vs_2b"
    if re.search(r"\b(2b|gstr2b)\b", text):
        return "purchase_vs_2b"
    if re.search(r"\b(3b|gstr3b)\b", text) and re.search(r"\b(2b|gstr2b)\b", text):
        return "gstr3b_vs_2b"
    if re.search(r"\b(1|gstr1)\b", text) and re.search(r"\b(3b|gstr3b)\b", text):
        return "gstr1_vs_3b"
    if re.search(r"\b(1|gstr1)\b", text) and re.search(r"\bbooks?\b", text):
        return "sales_vs_gstr1"
    return None


def _extract_client_query(text: str) -> Optional[str]:
    match = re.search(r"\b(?:for|of|client|login)\s+(?:client\s+)?(.+)$", text, re.IGNORECASE)
    if not match:
        return None
    candidate = match.group(1).strip(" .,")
    stop_words = (
        "download|down|dwn|get|fetch|pull|conso|reco|reconcile|compare|login|period|for|"
        "gstr|gstr1|gstr2a|gstr2b|gstr3b|2a|2b|3b|zip|json|pdf|excel|xlsx|sysgen|"
        "jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec|fy"
    )
    candidate = re.sub(rf"\b({stop_words})\b.*$", "", candidate, flags=re.IGNORECASE).strip(" .,")
    candidate = re.sub(r"\b\d{2,6}\b.*$", "", candidate).strip(" .,")
    return candidate or None


def _extract_period_range(text: str) -> Optional[tuple[str, str]]:
    parser = IntentParser()
    parsed_range = parser.extract_period_range(text)
    if parsed_range:
        return (_to_yyyy_mm(parsed_range[0]), _to_yyyy_mm(parsed_range[1]))
    period = parser.extract_period(text)
    if period:
        normalized = _to_yyyy_mm(period)
        return (normalized, normalized)
    return None


def _to_yyyy_mm(period: str) -> str:
    return f"{period[2:]}-{period[:2]}"


def _allowed_formats(form: str) -> str:
    values = [fmt.replace("_", " ").upper() for known_form, fmt in DOWNLOAD_FORMAT_KEYS if known_form == form]
    return " or ".join(values)


def _blocked_action_message(text: str) -> Optional[str]:
    if re.search(r"\b(file|submit|upload|notice|payment|pay|liability|offset|challan)\b", text):
        return "I can help with download, Conso, reco, and login for now."
    return None


def _unknown(message: str) -> ParsedSlotCommand:
    return ParsedSlotCommand("unknown", 0.0, user_facing_message=message)
