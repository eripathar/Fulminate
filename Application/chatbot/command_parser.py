from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import date
from difflib import SequenceMatcher
from typing import Iterable, Optional

from Application.chatbot.intent_parser import IntentParser
from Application.chatbot.gstr1_nil_command import is_file_gstr1_nil_return_command
from Application.chatbot.slot_parser import (
    CONSO_DEFAULT_DOWNLOADS,
    conso_type_for,
    download_key_for,
    parse_slot_command,
)


APPROVAL_MODES = {"ask", "smart", "auto"}

FORMAT_ALIASES = {
    "gstr1 zip": "GSTR1_zip",
    "gstr 1 zip": "GSTR1_zip",
    "gstr1 json": "GSTR1_zip",
    "gstr 1 json": "GSTR1_zip",
    "gstr1 pdf": "GSTR1_pdf",
    "gstr 1 pdf": "GSTR1_pdf",
    "gstr2a": "GSTR2A_json",
    "gstr 2a": "GSTR2A_json",
    "2a": "GSTR2A_json",
    "gstr2b json": "GSTR2B_json",
    "gstr 2b json": "GSTR2B_json",
    "gstr2b excel": "GSTR2B_excel",
    "gstr 2b excel": "GSTR2B_excel",
    "gstr3b json": "GSTR3B_json",
    "gstr 3b json": "GSTR3B_json",
    "gstr3b pdf": "GSTR3B_pdf",
    "gstr 3b pdf": "GSTR3B_pdf",
    "sysgen gstr3b pdf": "GSTR3B_sysgen_pdf",
    "sysgen gstr 3b pdf": "GSTR3B_sysgen_pdf",
    "gstr3b sysgen": "GSTR3B_sysgen_pdf",
    "gstr 3b sysgen": "GSTR3B_sysgen_pdf",
    "gstr3b system generated": "GSTR3B_sysgen_pdf",
    "gstr 3b system generated": "GSTR3B_sysgen_pdf",
    "ecl": "ECL",
    "ecrl": "ECRL",
    "ecrr": "ECRR",
}

CONSO_ALIASES = {
    "gstr1": "gstr1",
    "gstr 1": "gstr1",
    "gstr2b": "gstr2b",
    "gstr 2b": "gstr2b",
    "2b": "gstr2b",
    "gstr3b": "gstr3b",
    "gstr 3b": "gstr3b",
    "3b": "gstr3b",
}

CONSO_DOWNLOAD_FORMATS = {
    "gstr1": ["GSTR1_zip"],
    "gstr2b": ["GSTR2B_json"],
    "gstr3b": ["GSTR3B_json"],
}


@dataclass(frozen=True)
class ChatCommandPlan:
    action: str
    message: str
    params: dict[str, object] = field(default_factory=dict)
    approval_required: bool = False


def normalize_approval_mode(value: str) -> str:
    normalized = str(value or "").strip().lower()
    return normalized if normalized in APPROVAL_MODES else "ask"


def parse_chat_command(
    text: str,
    *,
    client_names: Iterable[str],
    selected_client: str = "",
    approval_mode: str = "smart",
) -> ChatCommandPlan:
    raw = str(text or "").strip()
    lowered = raw.lower()
    if not raw:
        return ChatCommandPlan("message", "Type a command when you're ready.")

    if re.fullmatch(r"(hi|hello|hey|good\s+(morning|afternoon|evening))[\s!.]*", lowered):
        return ChatCommandPlan(
            "message",
            "Hi. What would you like to do?",
        )
    if re.fullmatch(r"(thanks|thank you|thankyou)[\s!.]*", lowered):
        return ChatCommandPlan("message", "You're welcome.")
    if re.fullmatch(r"(bye|goodbye|see you)[\s!.]*", lowered):
        return ChatCommandPlan("message", "Okay. I'll be here when you need me.")

    if lowered in {"help", "commands", "what can you do"}:
        return ChatCommandPlan("message", "I can change client or period, login, navigate, download returns and ledgers, run Conso, prepare a nil GSTR-1, report status, or stop a download.")

    if lowered in {"yes", "confirm", "proceed", "ok", "okay"}:
        return ChatCommandPlan("confirm", "Confirmed.")
    if lowered in {"no", "cancel", "never mind", "nevermind"}:
        return ChatCommandPlan("cancel", "Cancelled.")

    if is_file_gstr1_nil_return_command(raw): return ChatCommandPlan("file_gstr1_nil", "Prepare the nil GSTR-1 for the selected client and single period, then stop before File With EVC.", approval_required=True)

    slot_plan = _parse_slot_command_plan(raw, client_names)
    if slot_plan:
        return _with_approval(slot_plan, approval_mode)

    client_plan = _parse_client_change(raw, client_names)
    if client_plan:
        return _with_approval(client_plan, approval_mode)

    period_range = _extract_period_range(raw)
    if _is_period_change(lowered) and period_range:
        from_month, to_month = period_range
        return _with_approval(
            ChatCommandPlan(
                "set_period",
                f"Change the selected period to {_period_label(from_month, to_month)}.",
                {"from_month": from_month, "to_month": to_month},
            ),
            approval_mode,
        )

    if re.search(r"\b(status|progress|what is running|what's running)\b", lowered):
        return ChatCommandPlan("status", "Checking the current activity.")

    if re.search(r"\b(stop|cancel)\b.*\b(download|job|task)\b", lowered):
        return _with_approval(ChatCommandPlan("stop", "Stop the active download."), approval_mode)

    if re.search(r"\b(login|log in|sign in)\b", lowered):
        return _with_approval(
            ChatCommandPlan("login", f"Start portal login{_client_suffix(selected_client)}."),
            approval_mode,
        )

    navigation = _parse_navigation(raw)
    if navigation:
        return _with_approval(navigation, approval_mode)

    if re.search(r"\b(download|fetch|get)\b", lowered) and re.search(r"\bconso\b", lowered):
        conso_type = _extract_conso_type(lowered)
        if not conso_type:
            return ChatCommandPlan(
                "prompt_conso",
                "Which Conso should I run: GSTR 1, GSTR 2B, or GSTR 3B?",
                _action_params(period_range),
            )
        formats = _extract_formats(lowered)
        effective_formats = formats or CONSO_DOWNLOAD_FORMATS[conso_type]
        return _with_approval(
            ChatCommandPlan(
                "download_and_conso",
                f"Download missing eligible data, then run {conso_type.upper()} Conso.",
                _action_params(period_range, formats=effective_formats, conso_type=conso_type),
            ),
            approval_mode,
        )

    if re.search(r"\bconso\b", lowered):
        conso_type = _extract_conso_type(lowered)
        if not conso_type:
            return ChatCommandPlan(
                "prompt_conso",
                "Which Conso should I run: GSTR 1, GSTR 2B, or GSTR 3B?",
                _action_params(period_range),
            )
        return _with_approval(
            ChatCommandPlan(
                "conso",
                f"Run {conso_type.upper()} Conso for the selected period.",
                _action_params(period_range, conso_type=conso_type),
            ),
            approval_mode,
        )

    if re.search(r"\b(download|fetch|get)\b", lowered):
        formats = _extract_formats(lowered)
        all_data = bool(re.search(r"\ball\s+(data|returns|files)\b", lowered))
        if not formats and not all_data:
            return ChatCommandPlan(
                "prompt_format",
                "Which formats should I download? For example: GSTR 1 ZIP, GSTR 2B JSON, GSTR 3B PDF, ECL, or all data.",
                _action_params(period_range),
            )
        return _with_approval(
            ChatCommandPlan(
                "download",
                "Download all eligible data for the selected period." if all_data else "Download the requested eligible formats.",
                _action_params(period_range, formats=formats, all_data=all_data),
            ),
            approval_mode,
        )

    ledger = _extract_ledger_export(lowered)
    if ledger:
        return _with_approval(
            ChatCommandPlan(
                "ledger",
                f"Create the {ledger} consolidated export for the selected period.",
                _action_params(period_range, ledger_kind=ledger),
            ),
            approval_mode,
        )

    return ChatCommandPlan(
        "message",
        "I didn't catch that. Try “download GSTR 2B JSON”, “GSTR 1 conso”, “switch client Acme”, or “period Apr 2025 to Jun 2025”.",
    )


def _parse_slot_command_plan(text: str, client_names: Iterable[str]) -> Optional[ChatCommandPlan]:
    parsed = parse_slot_command(text)
    if parsed.intent == "unknown":
        return None
    if parsed.intent == "unsupported" or parsed.error_type == "invalid_format":
        return ChatCommandPlan("message", parsed.user_facing_message)

    params = _period_params(parsed.from_month, parsed.to_month)
    params.update(_client_params_from_query(parsed.client_query, client_names))

    if parsed.intent == "login":
        return ChatCommandPlan("login", "Start portal login.", params)

    if parsed.intent == "reco" and parsed.reco_kind:
        params["reco_kind"] = parsed.reco_kind
        return ChatCommandPlan("open_reco", "Open the requested reconciliation.", params)

    if parsed.intent == "conso":
        conso_type = conso_type_for(parsed)
        if not conso_type:
            if parsed.download_first:
                params["download_first"] = True
            return ChatCommandPlan("prompt_conso", parsed.user_facing_message, params)
        params["conso_type"] = conso_type
        if parsed.download_first:
            params["formats"] = CONSO_DEFAULT_DOWNLOADS[conso_type]
            return ChatCommandPlan(
                "download_and_conso",
                f"Download missing data, then run {conso_type.upper()} Conso.",
                params,
            )
        return ChatCommandPlan("conso", f"Run {conso_type.upper()} Conso.", params)

    if parsed.intent == "download":
        if parsed.all_data:
            params["all_data"] = True
            return ChatCommandPlan("download", parsed.user_facing_message, params)
        download_key = download_key_for(parsed)
        if not download_key:
            return ChatCommandPlan("prompt_format", parsed.user_facing_message, params)
        params["formats"] = [download_key]
        return ChatCommandPlan("download", parsed.user_facing_message, params)

    return None


def _period_params(from_month: Optional[str], to_month: Optional[str]) -> dict[str, object]:
    if not from_month or not to_month:
        return {}
    return {"from_month": from_month, "to_month": to_month}


def _client_params_from_query(
    client_query: Optional[str],
    client_names: Iterable[str],
) -> dict[str, object]:
    if not client_query:
        return {}
    list_match = re.fullmatch(r"(.+?)\s+(?:client\s+)?list|(.+?)\s+clients?", client_query, re.IGNORECASE)
    if list_match:
        list_name = next((item for item in list_match.groups() if item), "")
        list_slug = re.sub(r"[^a-z0-9]+", "-", list_name.strip().lower()).strip("-")
        if list_slug:
            return {"segment": list_slug}
    clients = [str(name).strip() for name in client_names if str(name).strip()]
    selected = _best_client_match(client_query, clients)
    return {"client_name": selected} if selected else {"client_query": client_query}


def _with_approval(plan: ChatCommandPlan, mode: str) -> ChatCommandPlan:
    normalized = normalize_approval_mode(mode)
    if normalized == "auto":
        required = False
    elif normalized == "ask":
        required = plan.action not in {"message", "status"}
    else:
        required = plan.action in {
            "login",
            "download",
            "download_and_conso",
            "conso",
            "ledger",
            "stop",
        }
    return ChatCommandPlan(plan.action, plan.message, plan.params, required)


def _parse_client_change(text: str, client_names: Iterable[str]) -> Optional[ChatCommandPlan]:
    match = re.search(r"\b(?:select|switch|change|open|use)\s+(?:to\s+)?client\s+(.+)$", text, re.IGNORECASE)
    if not match:
        match = re.search(r"\bclient\s+(.+)$", text, re.IGNORECASE)
    if not match:
        return None
    query = match.group(1).strip(" .")
    clients = [str(name).strip() for name in client_names if str(name).strip()]
    suggestions = suggest_client_matches(query, clients)
    if len(suggestions) > 1:
        lines = "\n".join(f"{index + 1}. {name}" for index, name in enumerate(suggestions))
        return ChatCommandPlan(
            "client_suggestions",
            f"Which client did you mean?\n{lines}",
            {"options": suggestions},
        )
    selected = _best_client_match(query, clients)
    if not selected:
        return ChatCommandPlan("message", f"I couldn't find a client matching “{query}”.")
    return ChatCommandPlan(
        "select_client",
        f"Switch to {selected} and open the dashboard.",
        {"client_name": selected},
    )


def _best_client_match(query: str, clients: list[str]) -> Optional[str]:
    normalized = query.lower()
    exact = next((client for client in clients if client.lower() == normalized), None)
    if exact:
        return exact
    contained = [client for client in clients if normalized in client.lower()]
    if len(contained) == 1:
        return contained[0]
    scored = sorted(
        ((SequenceMatcher(None, normalized, client.lower()).ratio(), client) for client in clients),
        reverse=True,
    )
    return scored[0][1] if scored and scored[0][0] >= 0.5 else None


def suggest_client_matches(query: str, clients: Iterable[str], limit: int = 3) -> list[str]:
    normalized = str(query or "").strip().lower()
    values = [str(client).strip() for client in clients if str(client).strip()]
    if not normalized or not values:
        return []
    exact = [client for client in values if client.lower() == normalized]
    if exact:
        return exact[:limit]
    contained = [client for client in values if normalized in client.lower()]
    if contained:
        return sorted(contained)[:limit]
    scored = sorted(
        (
            (SequenceMatcher(None, normalized, client.lower()).ratio(), client)
            for client in values
        ),
        reverse=True,
    )
    return [client for score, client in scored if score >= 0.35][:limit]


def _extract_formats(text: str) -> list[str]:
    found: list[str] = []
    for alias, key in sorted(FORMAT_ALIASES.items(), key=lambda item: len(item[0]), reverse=True):
        if re.search(rf"\b{re.escape(alias)}\b", text) and key not in found:
            found.append(key)
    return found


def _extract_conso_type(text: str) -> Optional[str]:
    for alias, key in sorted(CONSO_ALIASES.items(), key=lambda item: len(item[0]), reverse=True):
        if re.search(rf"\b{re.escape(alias)}\b", text):
            return key
    return None


def _extract_ledger_export(text: str) -> Optional[str]:
    if not re.search(r"\b(conso|consolidat|export|merge)\b", text):
        return None
    for kind in ("ECRL", "ECRR", "ECL"):
        if re.search(rf"\b{kind.lower()}\b", text):
            return kind
    return None


def _parse_navigation(text: str) -> Optional[ChatCommandPlan]:
    if not re.search(r"\b(go to|navigate|open|show page)\b", text, re.IGNORECASE):
        return None
    parser = IntentParser()
    page_id = parser.extract_page_name(text)
    if not page_id:
        return ChatCommandPlan("message", "I couldn't identify that portal page.")
    return ChatCommandPlan("navigate", "Open the requested portal page.", {"page_id": page_id})


def _is_period_change(text: str) -> bool:
    return bool(re.search(r"\b(period|tax period|date range|from)\b", text))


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


def _period_label(from_month: str, to_month: str) -> str:
    if from_month == to_month:
        return from_month
    return f"{from_month} to {to_month}"


def _client_suffix(selected_client: str) -> str:
    return f" for {selected_client}" if selected_client else ""


def _action_params(
    period_range: Optional[tuple[str, str]],
    *,
    formats: Optional[list[str]] = None,
    conso_type: Optional[str] = None,
    ledger_kind: Optional[str] = None,
    all_data: bool = False,
) -> dict[str, object]:
    params: dict[str, object] = {}
    if period_range:
        params["from_month"], params["to_month"] = period_range
    if formats:
        params["formats"] = formats
    if conso_type:
        params["conso_type"] = conso_type
    if ledger_kind:
        params["ledger_kind"] = ledger_kind
    if all_data:
        params["all_data"] = True
    return params
