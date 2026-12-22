from __future__ import annotations

import re
from typing import Iterable, Optional

from Application.chatbot.command_parser import (
    ChatCommandPlan,
    parse_chat_command,
    suggest_client_matches,
)


_COMMAND_WORDS = re.compile(
    r"\b(download|fetch|get|conso|login|log in|sign in|period|status|progress|"
    r"stop|cancel|open|navigate|switch|select|change|client|export|merge|help|"
    r"gstr|ecl|ecrl|ecrr|reco|reconcile|compare|add|new)\b",
    re.IGNORECASE,
)


def parse_conversation_command(
    text: str,
    *,
    client_names: Iterable[str],
    selected_client: str = "",
    approval_mode: str = "smart",
    pending_action: str = "",
    pending_params: Optional[dict[str, object]] = None,
    last_action: str = "",
    last_params: Optional[dict[str, object]] = None,
) -> ChatCommandPlan:
    raw = str(text or "").strip()
    lowered = raw.lower()
    clients = [str(name).strip() for name in client_names if str(name).strip()]
    pending = dict(pending_params or {})
    previous = dict(last_params or {})

    if re.search(r"\b(add|new|create)\s+client\b", lowered):
        return ChatCommandPlan(
            "add_client",
            "Opening Add Client. Enter credentials in the secure form, not in chat.",
        )

    route_plan = _parse_existing_screen_request(lowered)
    if route_plan:
        return route_plan

    if pending_action == "prompt_format":
        plan = parse_chat_command(
            f"download {raw}",
            client_names=clients,
            selected_client=selected_client,
            approval_mode=approval_mode,
        )
        return _merge_prompt_params(plan, pending)
    if pending_action == "prompt_conso":
        prefix = "download and " if bool(pending.get("download_first")) else ""
        plan = parse_chat_command(
            f"{prefix}{raw} conso",
            client_names=clients,
            selected_client=selected_client,
            approval_mode=approval_mode,
        )
        return _merge_prompt_params(plan, pending)

    correction = _parse_pending_correction(
        raw,
        pending_action=pending_action,
        pending_params=pending,
        client_names=clients,
        selected_client=selected_client,
        approval_mode=approval_mode,
    )
    if correction:
        return correction

    follow_up = _parse_follow_up(
        raw,
        last_action=last_action,
        last_params=previous,
        client_names=clients,
        selected_client=selected_client,
        approval_mode=approval_mode,
    )
    if follow_up:
        return follow_up

    base = parse_chat_command(
        raw,
        client_names=clients,
        selected_client=selected_client,
        approval_mode=approval_mode,
    )
    if base.action != "message" or _COMMAND_WORDS.search(raw):
        if base.action == "prompt_conso" and re.search(r"\b(download|fetch|get)\b", lowered):
            return ChatCommandPlan(
                "prompt_conso",
                base.message,
                {"download_first": True},
            )
        return base

    client_only = _parse_client_only(raw, clients)
    return client_only or base


def _parse_client_only(text: str, clients: list[str]) -> Optional[ChatCommandPlan]:
    if len(text.split()) > 8:
        return None
    suggestions = suggest_client_matches(text, clients)
    if not suggestions:
        return None
    if len(suggestions) == 1:
        selected = suggestions[0]
        return ChatCommandPlan(
            "select_client",
            f"Switch to {selected} and open the dashboard.",
            {"client_name": selected},
        )
    lines = "\n".join(f"{index + 1}. {name}" for index, name in enumerate(suggestions))
    return ChatCommandPlan(
        "client_suggestions",
        f"Which client did you mean?\n{lines}",
        {"options": suggestions},
    )


def _parse_pending_correction(
    text: str,
    *,
    pending_action: str,
    pending_params: dict[str, object],
    client_names: list[str],
    selected_client: str,
    approval_mode: str,
) -> Optional[ChatCommandPlan]:
    if pending_action not in {"download", "download_and_conso", "conso", "ledger", "login"}:
        return None
    if not re.search(r"\b(instead|change|make it|use|for)\b", text, re.IGNORECASE):
        return None

    client_match = re.search(r"\bfor\s+(.+?)(?:\s+instead)?$", text, re.IGNORECASE)
    if client_match:
        suggestions = suggest_client_matches(client_match.group(1), client_names)
        if len(suggestions) == 1:
            merged = dict(pending_params)
            merged["client_name"] = suggestions[0]
            return ChatCommandPlan(
                pending_action,
                _summary(pending_action, merged),
                merged,
                True,
            )

    period_candidate = parse_chat_command(
        text,
        client_names=client_names,
        selected_client=selected_client,
        approval_mode=approval_mode,
    )
    if period_candidate.action == "set_period":
        merged = dict(pending_params)
        merged.update(period_candidate.params)
        return ChatCommandPlan(
            pending_action,
            _summary(pending_action, merged),
            merged,
            True,
        )

    candidate = parse_chat_command(
        _correction_command(text, pending_action),
        client_names=client_names,
        selected_client=selected_client,
        approval_mode=approval_mode,
    )
    if candidate.action in {"message", "prompt_format", "prompt_conso"}:
        return None
    merged = dict(pending_params)
    merged.update(candidate.params)
    action = candidate.action if candidate.action != "set_period" else pending_action
    return ChatCommandPlan(
        action,
        _summary(action, merged),
        merged,
        candidate.approval_required or pending_action in {
            "download",
            "download_and_conso",
            "conso",
            "ledger",
            "login",
        },
    )


def _correction_command(text: str, pending_action: str) -> str:
    if pending_action in {"download", "download_and_conso"}:
        return f"download {text}"
    if pending_action == "conso":
        return f"{text} conso"
    if pending_action == "ledger":
        return f"{text} export"
    return text


def _parse_follow_up(
    text: str,
    *,
    last_action: str,
    last_params: dict[str, object],
    client_names: list[str],
    selected_client: str,
    approval_mode: str,
) -> Optional[ChatCommandPlan]:
    if not last_action or not re.match(r"^(now|same|also|then|make it|for)\b", text, re.IGNORECASE):
        return None

    if re.search(r"\bsame period\b", text, re.IGNORECASE):
        return ChatCommandPlan("message", "The current topbar period is already in use.")

    command = text
    if last_action == "conso":
        command = f"{text} conso"
    elif last_action in {"download", "download_and_conso"}:
        command = f"download {text}"
    elif last_action == "ledger":
        command = f"{text} export"

    candidate = parse_chat_command(
        command,
        client_names=client_names,
        selected_client=selected_client,
        approval_mode=approval_mode,
    )
    if candidate.action in {"message", "prompt_format", "prompt_conso"}:
        return None
    merged = dict(last_params)
    merged.update(candidate.params)
    action = candidate.action
    return ChatCommandPlan(action, _summary(action, merged), merged, candidate.approval_required)


def _parse_existing_screen_request(text: str) -> Optional[ChatCommandPlan]:
    if re.search(r"\b(gstr\s*3b|3b)\s*(vs|versus)\s*(gstr\s*2b|2b)\b", text):
        return ChatCommandPlan(
            "open_reco",
            "Open GSTR 3B vs 2B reconciliation.",
            {"reco_kind": "gstr3b_vs_2b"},
        )
    if re.search(r"\b(gstr\s*2b|2b)\s*(vs|versus)\s*books\b", text):
        return ChatCommandPlan(
            "open_reco",
            "Open GSTR 2B vs Books reconciliation.",
            {"reco_kind": "purchase_vs_2b"},
        )
    if re.search(r"\b(gstr\s*1|gstr1)\s*(vs|versus)\s*books\b", text):
        return ChatCommandPlan(
            "open_reco",
            "Open GSTR 1 vs Books reconciliation.",
            {"reco_kind": "sales_vs_gstr1"},
        )
    if re.search(r"\b(gstr\s*1|gstr1)\s*(vs|versus)\s*(gstr\s*3b|3b)\b", text):
        return ChatCommandPlan(
            "open_reco",
            "Open GSTR 1 vs 3B reconciliation.",
            {"reco_kind": "gstr1_vs_3b"},
        )
    if re.search(r"\b(show|view|open)\s+(downloads?|returns?|files?)\b", text):
        return ChatCommandPlan("open_route", "Open Downloads.", {"route": "downloads"})
    if re.search(r"\b(show|view|open)\s+(gstr\s*1|gstr1|gstr\s*2b|gstr2b|gstr\s*3b|gstr3b)\b", text):
        return ChatCommandPlan(
            "open_route",
            "Open Downloads for the selected client and period.",
            {"route": "downloads"},
        )
    if re.search(r"\b(show|view|open)\s+(dashboard|overview)\b", text):
        return ChatCommandPlan("open_route", "Open Dashboard.", {"route": "dashboard"})
    return None


def _summary(action: str, params: dict[str, object]) -> str:
    if action == "download":
        formats = ", ".join(str(item) for item in params.get("formats", []) or [])
        return f"Download {formats or 'the selected data'}."
    if action == "download_and_conso":
        return f"Download missing data, then run {str(params.get('conso_type') or '').upper()} Conso."
    if action == "conso":
        return f"Run {str(params.get('conso_type') or '').upper()} Conso."
    if action == "ledger":
        return f"Create the {str(params.get('ledger_kind') or '').upper()} consolidated export."
    return "Use the updated request."


def _merge_prompt_params(
    plan: ChatCommandPlan,
    pending_params: dict[str, object],
) -> ChatCommandPlan:
    merged = {
        key: value
        for key, value in pending_params.items()
        if key != "download_first"
    }
    merged.update(plan.params)
    return ChatCommandPlan(plan.action, plan.message, merged, plan.approval_required)
