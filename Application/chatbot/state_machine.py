from __future__ import annotations

import re
import threading
from datetime import date
from typing import Any, Callable, Dict, List, Optional, Tuple

import pandas as pd

from Application.chatbot.data_access import GSTDatabase
from Application.chatbot.intent_parser import IntentParser, rf_process

# State machine
# ---------------------------------------------------------------------------


_HELP_TEXT = (
    " Here's what I can do:\n\n"
    "-  status      → Check what's currently running\n"
    "-  login       → Open GST portal login using selected credentials\n"
    "-  stop        → Stop an ongoing download\n"
    "-  refund      → Start inverted refund workflow\n"
    "-  new client  → Guided add-client mode (asks username, then password)\n"
    "-  download    → Trigger a GSTR download (needs: client, return type, period)\n"
    "-  export      → Generate an export file  (needs: client, return type, period)\n"
    "-  show gstr1  → View GSTR-1 section-wise summary (available sections only)\n"
    "-  show gstr2b → View ITC / purchase data from the database\n"
    "-  show gstr3b → View GSTR-3B liability summary from the database\n"
    "-  itc availed → View ITC availed (3B) vs ITC available (2B)\n"
    "-  reconcile   → ITC reconciliation: 2B vs 3B comparison\n\n"
    "💡 Tip: You can say it naturally, like:\n"
    "   \"Download GSTR1 for Acme Corp April 2025\"\n"
    "   \"Show GSTR1 summary Jan 2026\"\n"
    "   \"ITC availed on Jan 2026\"\n"
)


class ChatbotStateMachine:
    STATES = [
        "idle",
        "waiting_client",
        "waiting_period",
        "waiting_return_type",
        "waiting_new_client_username",
        "waiting_new_client_password",
        "waiting_confirm",
        "processing",
    ]

    def __init__(
        self,
        *,
        client_list: List[str],
        gstin_map: Dict[str, str],
        db: GSTDatabase,
        on_action_callback: Callable[[str, Dict[str, Any]], None],
    ):
        self.client_list = list(client_list or [])
        self.gstin_map = dict(gstin_map or {})
        self.db = db
        self.on_action_callback = on_action_callback

        self.state = "idle"
        self.slots: Dict[str, Any] = {}
        self.parser = IntentParser()
        self._reset_slots()

        self._memory: Dict[str, Any] = {"client": None, "gstin": None, "period": None}
        self._default_context: Dict[str, Any] = {"client": None, "gstin": None}
        self._last_user_text: str = ""

        self._lock = threading.RLock()

    def _reset_slots(self):
        self.slots = {
            "intent": None,
            "client": None,
            "gstin": None,
            "period": None,
            "period_from": None,
            "period_to": None,
            "return_type": None,
            "client_suggestions": None,
            "return_type_suggestions": None,
            "new_client_username": None,
            "new_client_password": None,
        }

    @staticmethod
    def _parse_two_line_credentials(text: str) -> Tuple[Optional[str], Optional[str]]:
        lines = [ln.strip() for ln in (text or "").replace("\r\n", "\n").split("\n") if ln.strip()]
        if len(lines) >= 2:
            return (lines[0], lines[1])
        return (None, None)

    def set_default_context(self, *, client: Optional[str], gstin: Optional[str]) -> None:
        with self._lock:
            normalized_client = (client or "").strip() or None
            normalized_gstin = (gstin or "").strip() or None
            self._default_context = {"client": normalized_client, "gstin": normalized_gstin}

            if normalized_client and (self.state == "idle" or not self._memory.get("client")):
                self._memory["client"] = normalized_client
                self._memory["gstin"] = normalized_gstin

    def _pretty_period(self, mmYYYY: str) -> str:
        try:
            mm = str(mmYYYY)[:2]
            yyyy = str(mmYYYY)[2:]
            month = {
                "01": "Jan",
                "02": "Feb",
                "03": "Mar",
                "04": "Apr",
                "05": "May",
                "06": "Jun",
                "07": "Jul",
                "08": "Aug",
                "09": "Sep",
                "10": "Oct",
                "11": "Nov",
                "12": "Dec",
            }.get(mm, mm)
            return f"{month} {yyyy}"
        except Exception:
            return str(mmYYYY)

    def _period_hint(self, text: str) -> Optional[str]:
        t = (text or "").lower().strip()
        if not t:
            return None
        if re.search(r"\b(jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)\b", t) and not re.search(r"\b\d{2,4}\b", t):
            return "I saw a month, but no year. Try 'Mar 25' or 'March 2025' or '032025'."
        if re.search(r"\b\d{4}\b", t) and not re.search(r"\b(0[1-9]|1[0-2])\b", t) and not re.search(r"\b(jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)\b", t):
            return "I saw a year, but no month. Try 'Apr 2025' or '042025'."
        if re.search(r"\b(fy)\b", t) and not re.search(r"\b\d{2}[-/]\d{2}\b", t) and not re.search(r"\b(current|previous|prev|last)\b", t):
            return "Try 'FY 24-25' or 'current FY' or 'previous FY'."
        return None

    @staticmethod
    def _parse_confirmation_choice(text: str) -> Optional[str]:
        t = (text or "").lower().strip()
        if not t:
            return None
        if re.search(r"\b(yes|y|ok|okay|confirm|haan|ha|proceed|go|enter)\b", t):
            return "yes"
        if re.search(r"\b(no|n|cancel|stop|nahi|nahin)\b", t):
            return "no"
        return None

    def _login_client_prompt(self) -> str:
        sugg = self.slots.get("client_suggestions") or []
        if sugg:
            opts = "\n".join([f"{i+1}) {name}" for i, name in enumerate(sugg)])
            return f"Please type the full client name for login (reply 1/2/3 or type full name)\n{opts}"
        return "Please type the full client name for login."

    def _suggest_clients(self, text: str, limit: int = 3) -> List[str]:
        if not self.client_list:
            return []
        # Token containment scoring (works better than fuzzy on full sentences)
        cleaned = self.parser._clean_for_client(text)
        t = cleaned or (text or "").lower()
        tokens = [w for w in re.split(r"\W+", t) if len(w) >= 3]
        scored: List[Tuple[int, str]] = []
        for c in self.client_list:
            cl = (c or "").lower()
            score = 0
            for tok in tokens:
                if tok in cl:
                    score += 1
            if score:
                scored.append((score, c))
        scored.sort(key=lambda x: (-x[0], x[1]))
        if scored:
            return [c for _s, c in scored[: max(0, int(limit))]]

        # Fallback to rapidfuzz if available
        if rf_process is None:
            return []
        try:
            res = rf_process.extract(cleaned or text, self.client_list, limit=limit)
            out = []
            for match, score, _idx in res or []:
                if float(score) >= 45:
                    out.append(str(match))
            return out
        except Exception:
            return []

    @staticmethod
    def _extract_gstin_like(text: str) -> Optional[str]:
        t = (text or "").strip().upper()
        # Accept GSTIN alone or prefix of folder name like GSTIN_Name
        m = re.search(r"\b(\d{2}[A-Z]{5}\d{4}[A-Z][0-9A-Z]Z[0-9A-Z])\b", t)
        return m.group(1) if m else None

    def process_message(self, user_text: str) -> str:
        with self._lock:
            text = (user_text or "").strip()
            self._last_user_text = text
            if not text:
                return "Please type a message."

            t = text.lower()

            if self.state == "waiting_new_client_username":
                user_from_two, pwd_from_two = self._parse_two_line_credentials(text)
                if user_from_two and pwd_from_two:
                    self.slots["new_client_username"] = user_from_two
                    self.slots["new_client_password"] = pwd_from_two
                    self.state = "waiting_confirm"
                    return (
                        "Got both credentials from two lines. Confirm?\n"
                        f"- Action: add new client mode\n"
                        f"- Username: {user_from_two}\n"
                        "- Password: ••••••\n"
                        "Reply: yes / no / enter"
                    )

                username = text.strip()
                if not username:
                    return "Please type the username."
                self.slots["new_client_username"] = username
                self.state = "waiting_new_client_password"
                return "Now send the password."

            if self.state == "waiting_new_client_password":
                _, pwd_from_two = self._parse_two_line_credentials(text)
                password = (pwd_from_two or text or "").strip()
                if not password:
                    return "Please type the password."
                self.slots["new_client_password"] = password
                self.state = "waiting_confirm"
                return (
                    "Confirm?\n"
                    "- Action: add new client mode\n"
                    f"- Username: {self.slots.get('new_client_username') or ''}\n"
                    "- Password: ••••••\n"
                    "Reply: yes / no / enter"
                )

            if self.state == "processing":
                return "Already processing a task. Please wait... ⏳"

            if self.state == "idle":
                intent = self.parser.detect_intent(text)
                if intent == "reset":
                    self.state = "idle"
                    self._reset_slots()
                    self._memory = {"client": None, "gstin": None, "period": None}
                    return "Okay — cleared. Start with a client/period, or type 'help'."
                if intent == "help":
                    return _HELP_TEXT
                if intent == "status":
                    self.on_action_callback("get_status", {})
                    return "Checking current status..."

                if intent == "stop_download":
                    self.on_action_callback("stop_download", {})
                    self._reset_slots()
                    self.state = "idle"
                    return "Stopping current download..."

                if intent == "new_client":
                    self._reset_slots()
                    self.slots["intent"] = "new_client"
                    self.state = "waiting_new_client_username"
                    return "New client mode. Send username first. You can also paste username and password on two lines."

                if intent == "unknown":
                    return "I didn't understand. Type 'help' to see commands."

                self.slots["intent"] = intent
                self._fill_slots(text)

                # If user is doing a follow-up like "now 3b", reuse memory for missing slots.
                if not self.slots.get("client") and self._memory.get("client"):
                    self.slots["client"] = self._memory.get("client")
                    self.slots["gstin"] = self._memory.get("gstin")
                if not self.slots.get("period") and self._memory.get("period"):
                    self.slots["period"] = self._memory.get("period")
                return self._advance_state()

            if self.state in {"waiting_client", "waiting_period", "waiting_return_type"}:
                current_intent = str(self.slots.get("intent") or "")
                maybe_new_intent = self.parser.detect_intent(text)
                if maybe_new_intent not in {"unknown", current_intent}:
                    # User issued a new command while filling slots for a previous one.
                    self.state = "idle"
                    self._reset_slots()
                    return self.process_message(text)

                # Allow quick numeric selection for suggestions
                if self.state == "waiting_client" and re.fullmatch(r"[1-3]", text):
                    sugg = self.slots.get("client_suggestions") or []
                    idx = int(text) - 1
                    if 0 <= idx < len(sugg):
                        self.slots["client"] = sugg[idx]
                        self.slots["gstin"] = self.gstin_map.get(sugg[idx])
                        return self._advance_state()
                if self.state == "waiting_return_type" and re.fullmatch(r"[1-3]", text):
                    sugg = self.slots.get("return_type_suggestions") or []
                    idx = int(text) - 1
                    if 0 <= idx < len(sugg):
                        self.slots["return_type"] = sugg[idx]
                        return self._advance_state()
                self._fill_slots(text)
                return self._advance_state()

            if self.state == "waiting_confirm":
                maybe_new_intent = self.parser.detect_intent(text)
                current_intent = str(self.slots.get("intent") or "")
                choice = self._parse_confirmation_choice(t)
                if maybe_new_intent not in {"unknown", current_intent} and choice is None:
                    self.state = "idle"
                    self._reset_slots()
                    return self.process_message(text)

                if choice == "yes":
                    self.state = "processing"
                    try:
                        return self._execute_intent()
                    finally:
                        self.state = "idle"
                if choice == "no":
                    self.state = "idle"
                    self._reset_slots()
                    return "Okay, cancelled."

                # Same-intent re-entry is treated as correction text.
                if maybe_new_intent == current_intent and current_intent:
                    # Clear editable slots so correction text can replace prior picks.
                    self.slots["client"] = None
                    self.slots["gstin"] = None
                    self.slots["client_suggestions"] = None
                    self.slots["period"] = None
                    self.slots["period_from"] = None
                    self.slots["period_to"] = None
                    self.slots["return_type"] = None
                    self.slots["return_type_suggestions"] = None
                    self._fill_slots(text)
                    return self._advance_state()

                return "Please reply 'yes', 'no', or 'enter'."

            # Fallback
            self.state = "idle"
            self._reset_slots()
            return "Let's start over. Type 'help' for options."

    def _fill_slots(self, text: str):
        explicit_client_text = self.parser.extract_explicit_client_phrase(text)

        # Client via GSTIN (if user pastes GSTIN or folder name)
        if not self.slots.get("client"):
            gstin_in_text = self._extract_gstin_like(text)
            if gstin_in_text:
                # Find client by GSTIN map
                for c, g in (self.gstin_map or {}).items():
                    if (g or "").strip().upper() == gstin_in_text:
                        self.slots["client"] = c
                        self.slots["gstin"] = g
                        break

        # Explicit client override (example: "for client XXX")
        if not self.slots.get("client") and explicit_client_text:
            client, score = self.parser.extract_client(explicit_client_text, self.client_list)
            if client and score >= 55:
                self.slots["client"] = client
                self.slots["gstin"] = self.gstin_map.get(client)
            else:
                sugg = self._suggest_clients(explicit_client_text, limit=3)
                self.slots["client_suggestions"] = sugg or None

        # Default to current GUI-selected client unless user explicitly changes client.
        if not self.slots.get("client") and self.state != "waiting_client" and self.slots.get("intent") != "login":
            mem_client = self._memory.get("client") or self._default_context.get("client")
            if mem_client:
                self.slots["client"] = mem_client
                self.slots["gstin"] = self._memory.get("gstin") or self._default_context.get("gstin")

        if not self.slots.get("client"):
            lowered_text = (text or "").lower()
            exact_client = next((c for c in self.client_list if (c or "").lower() in lowered_text), None)
            if exact_client:
                self.slots["client"] = exact_client
                self.slots["gstin"] = self.gstin_map.get(exact_client)
            else:
                client, score = self.parser.extract_client(text, self.client_list)
                if client and score >= 65:
                    self.slots["client"] = client
                    self.slots["gstin"] = self.gstin_map.get(client)
                else:
                    sugg = self._suggest_clients(text, limit=3)
                    self.slots["client_suggestions"] = sugg or None

        # Period: prefer single MMYYYY; else accept FY range
        if not self.slots.get("period") and not (self.slots.get("period_from") and self.slots.get("period_to")):
            p = self.parser.extract_period(text)
            if p:
                self.slots["period"] = p
            else:
                pr = self.parser.extract_period_range(text)
                if pr:
                    self.slots["period_from"], self.slots["period_to"] = pr

        if not self.slots.get("return_type"):
            rt = self.parser.extract_return_type(text)
            if rt:
                self.slots["return_type"] = rt
            else:
                # Common choices
                self.slots["return_type_suggestions"] = ["GSTR1", "GSTR2B", "GSTR3B"]

        # Extract page_id for navigation intent
        if self.slots.get("intent") == "navigate" and not self.slots.get("page_id"):
            page_id = self.parser.extract_page_name(text)
            if page_id:
                self.slots["page_id"] = page_id

    def _needs_single_period(self) -> bool:
        return self.slots.get("period") is not None

    def _advance_state(self) -> str:
        intent = self.slots.get("intent")
        if not intent:
            self.state = "idle"
            return "Type 'help' to see what I can do."

        needs_client = intent in {"download", "export", "query_gstr1", "query_gstr2b", "query_gstr3b", "query_itc_compare", "reconcile", "login"}
        needs_period = intent in {"download", "export", "query_gstr1", "query_gstr2b", "query_gstr3b", "query_itc_compare", "reconcile"}
        needs_return_type = intent in {"download", "export"}

        if intent in {"login", "refund", "navigate"}:
            self.state = "waiting_confirm"

            if intent == "login":
                client = self.slots.get("client")
                if not client:
                    self.state = "waiting_client"
                    return self._login_client_prompt()
                gstin = self.slots.get("gstin")
                if gstin:
                    return (
                        "Confirm?\n"
                        "- Action: login\n"
                        f"- Client: {client} ({gstin})\n"
                        "Reply: yes / no / enter"
                    )
                return (
                    "Confirm?\n"
                    "- Action: login\n"
                    f"- Client: {client}\n"
                    "Reply: yes / no / enter"
                )
            
            # For navigate intent, show the page name if available
            if intent == "navigate":
                page_id = self.slots.get("page_id")
                if not page_id:
                    suggestions = self.parser.suggest_page_names(self._last_user_text or "", limit=5)
                    self._reset_slots()
                    self.state = "idle"
                    if suggestions:
                        opts = ", ".join(suggestions[:5])
                        return (
                            "⚠️ Could not identify which page to navigate to. "
                            f"Try one of: {opts}."
                        )
                    return "⚠️ Could not identify which page to navigate to. Try: 'go to returns dashboard' or 'open ecl'."
                
                # Get page display name
                try:
                    from Application.navigation_registry import get_page_definition
                    page_def = get_page_definition(page_id)
                    if page_def:
                        page_name = page_def.display_name
                        if not page_def.implemented:
                            self._reset_slots()
                            self.state = "idle"
                            return f"⚠️ Navigation to '{page_name}' is not yet implemented. Please use a guided MCP session to discover it."
                    else:
                        page_name = page_id
                except Exception:
                    page_name = page_id
                
                return f"Confirm navigation to {page_name}? (yes/no/enter)"
            
            return f"Confirm {intent}? (yes/no/enter)"

        if needs_client and not self.slots.get("client"):
            self.state = "waiting_client"
            sugg = self.slots.get("client_suggestions") or []
            if sugg:
                opts = "\n".join([f"{i+1}) {name}" for i, name in enumerate(sugg)])
                return f"Which client? (reply 1/2/3 or type the name)\n{opts}"
            return "Which client? (Type a client name or GSTIN)"

        if needs_period and not (self.slots.get("period") or (self.slots.get("period_from") and self.slots.get("period_to"))):
            self.state = "waiting_period"
            hint = self._period_hint(self._last_user_text)
            if hint:
                return f"Which period? (e.g. 042025, April 2025, Mar 25)\n{hint}"
            return "Which period? (e.g. 042025, April 2025, or Mar 25)"

        # For DB queries, require a single month; FY range is too broad for table display
        if intent in {"query_gstr1", "query_gstr2b", "query_gstr3b", "query_itc_compare", "reconcile"}:
            if not self.slots.get("period"):
                self.state = "waiting_period"
                return "Please specify a single month period (MMYYYY), e.g. 042025."

        if needs_return_type and not self.slots.get("return_type"):
            self.state = "waiting_return_type"
            return "Which return type? (reply 1=GSTR1, 2=GSTR2B, 3=GSTR3B)"

        self.state = "waiting_confirm"
        client = self.slots.get("client")
        gstin = self.slots.get("gstin")
        rt = self.slots.get("return_type")

        period_desc = self.slots.get("period")
        if not period_desc and self.slots.get("period_from") and self.slots.get("period_to"):
            period_desc = f"{self.slots['period_from']} → {self.slots['period_to']}"

        # Pretty formatting
        if self.slots.get("period"):
            period_desc = self._pretty_period(str(self.slots.get("period")))
        elif self.slots.get("period_from") and self.slots.get("period_to"):
            period_desc = f"{self._pretty_period(str(self.slots['period_from']))} → {self._pretty_period(str(self.slots['period_to']))}"

        if intent in {"download", "export"}:
            return (
                f"Confirm?\n"
                f"- Action: {intent}\n"
                f"- Client: {client} ({gstin})\n"
                f"- Return: {rt}\n"
                f"- Period: {period_desc}\n"
                f"Reply: yes / no / enter"
            )

        if intent.startswith("query_"):
            return (
                f"Confirm?\n"
                f"- Action: show {intent.replace('query_', '').upper()}\n"
                f"- Client: {client} ({gstin})\n"
                f"- Period: {period_desc}\n"
                f"Reply: yes / no / enter"
            )

        if intent == "reconcile":
            return (
                f"Confirm?\n"
                f"- Action: ITC reconciliation (2B vs 3B)\n"
                f"- Client: {client} ({gstin})\n"
                f"- Period: {period_desc}\n"
                f"Reply: yes / no / enter"
            )

        if intent == "query_itc_compare":
            return (
                f"Confirm?\n"
                f"- Action: ITC availed (3B) vs ITC available (2B)\n"
                f"- Client: {client} ({gstin})\n"
                f"- Period: {period_desc}\n"
                f"Reply: yes / no / enter"
            )

        return f"Confirm {intent}? (yes/no/enter)"

    def _execute_intent(self) -> str:
        intent = self.slots.get("intent")
        client = self.slots.get("client")
        gstin = self.slots.get("gstin")
        period = self.slots.get("period")
        rt = self.slots.get("return_type")

        if intent == "new_client":
            username = (self.slots.get("new_client_username") or "").strip()
            password = (self.slots.get("new_client_password") or "").strip()
            if not username or not password:
                self._reset_slots()
                return "Missing username/password. Please start again with 'new client'."
            self.on_action_callback(
                "new_client_prepare",
                {
                    "username": username,
                    "password": password,
                },
            )
            self._reset_slots()
            return "✅ New client mode prepared. Username/password are filled. Continue with download to detect GSTIN and save client."

        if intent == "login":
            self.on_action_callback("login", dict(self.slots))
            self._reset_slots()
            return "✅ Login started. Complete captcha in browser if prompted."

        if intent == "navigate":
            page_id = self.slots.get("page_id")
            if not page_id:
                self._reset_slots()
                return "⚠️ Could not identify which page to navigate to. Try: 'go to returns dashboard' or 'open ecl'."
            
            # Get page display name for user message
            try:
                from Application.navigation_registry import get_page_definition
                page_def = get_page_definition(page_id)
                page_name = page_def.display_name if page_def else page_id
            except Exception:
                page_name = page_id
            
            self.on_action_callback("navigate", dict(self.slots))
            self._reset_slots()
            return f"🧭 Navigating to {page_name}... (Auto-login will trigger if needed)"

        if intent == "refund":
            self.on_action_callback("refund", dict(self.slots))
            self._reset_slots()
            return "✅ Inverted refund workflow started."

        if intent in {"download", "export"}:
            payload = dict(self.slots)
            self.on_action_callback(intent, payload)
            self._memory["client"] = client
            self._memory["gstin"] = gstin
            if period:
                self._memory["period"] = period
            self._reset_slots()
            return f"✅ Task started for {client}! Watch the status bar."

        if not gstin or not period:
            self._reset_slots()
            return "Missing GSTIN or period. Please try again."

        # Auto-ingest any matching downloaded files before querying
        # (best-effort; safe if DB is locked or files missing)
        try:
            if intent == "query_gstr1":
                self.db.auto_ingest_download(gstin, "GSTR1", period)
            elif intent == "query_gstr2b":
                self.db.auto_ingest_download(gstin, "GSTR2B", period)
            elif intent == "query_gstr3b":
                self.db.auto_ingest_download(gstin, "GSTR3B", period)
            elif intent == "query_itc_compare":
                self.db.auto_ingest_download(gstin, "GSTR2B", period)
                self.db.auto_ingest_download(gstin, "GSTR3B", period)
            elif intent == "reconcile":
                self.db.auto_ingest_download(gstin, "GSTR2B", period)
                self.db.auto_ingest_download(gstin, "GSTR3B", period)
        except Exception:
            pass

        def _no_data_msg(rt_name: str) -> str:
            periods_avail = []
            try:
                periods_avail = self.db.get_periods_available(gstin)
            except Exception:
                periods_avail = []
            if periods_avail:
                sample = ", ".join(periods_avail[:6])
                return f"⚠️ No {rt_name} data found for {self._pretty_period(period)}. Available periods: {sample}"
            return f"⚠️ No {rt_name} data found for {self._pretty_period(period)}. Try downloading/ingesting first."

        def _summary_from_df(df: pd.DataFrame, kind: str) -> str:
            try:
                if df is None or df.empty:
                    return ""
                if kind == "GSTR3B":
                    r = df.iloc[0].to_dict()
                    return (
                        f"Summary: outward_taxable={float(r.get('outward_taxable', 0) or 0):,.2f}, "
                        f"itc_claimed={float(r.get('itc_claimed', 0) or 0):,.2f}, "
                        f"tax_paid(IGST+CGST+SGST)={(float(r.get('tax_paid_igst',0) or 0)+float(r.get('tax_paid_cgst',0) or 0)+float(r.get('tax_paid_sgst',0) or 0)):,.2f}"
                    )
                if kind == "GSTR2B":
                    tot = 0.0
                    for col in ("itc_igst", "itc_cgst", "itc_sgst", "itc_available", "itc_claimed"):
                        if col in df.columns:
                            try:
                                tot = float(df[col].sum(numeric_only=True))
                                break
                            except Exception:
                                continue
                    return f"Summary: rows={len(df)}, total≈{tot:,.2f}"
                if kind == "GSTR1":
                    if "section" in df.columns and not df.empty:
                        total_row = df[df["section"].astype(str).str.upper() == "TOTAL"]
                        if not total_row.empty:
                            total = total_row.iloc[0]
                            return (
                                f"Summary: sections={max(len(df)-1, 0)}, rows={int(total.get('rows', 0) or 0)}, "
                                f"taxable_total={float(total.get('taxable_value', 0) or 0):,.2f}, "
                                f"tax_total={float(total.get('total_tax', 0) or 0):,.2f}"
                            )
                    return f"Summary: sections={len(df)}"
                if kind == "RECO":
                    return f"Summary: suppliers={len(df)}"
            except Exception:
                return ""
            return ""

        if intent == "query_gstr1":
            if not self.db.is_available() and not self.db.download_root.exists():
                self._reset_slots()
                return "⚠️ Database/files not found. Please sync data first."
            df = self.db.get_gstr1_summary(gstin, period)
            if df is None or df.empty:
                self._reset_slots()
                return _no_data_msg("GSTR-1")
            self.on_action_callback("show_table", {"title": "GSTR-1 Section Summary", "df": df})
            self._memory["client"] = client
            self._memory["gstin"] = gstin
            self._memory["period"] = period
            self._reset_slots()

            lines: List[str] = []
            try:
                body = df[df["section"].astype(str).str.upper() != "TOTAL"] if "section" in df.columns else df
                for _, row in body.iterrows():
                    sec = str(row.get("section", "")).strip()
                    if not sec:
                        continue
                    taxable = float(row.get("taxable_value", 0) or 0)
                    tax_total = float(row.get("total_tax", 0) or 0)
                    lines.append(f"- {sec}: Taxable={taxable:,.2f}, Tax={tax_total:,.2f}")
            except Exception:
                lines = []

            summary = _summary_from_df(df, "GSTR1")
            detail = "\n".join(lines)
            return (
                f"📊 GSTR-1 section summary for {self._pretty_period(period)}\n"
                f"{detail}\n"
                f"{summary}"
            ).strip()

        if intent == "query_gstr2b":
            if not self.db.is_available() and not self.db.download_root.exists():
                self._reset_slots()
                return "⚠️ Database/files not found. Please sync data first."
            df = self.db.get_gstr2b_itc(gstin, period)
            if df is None or df.empty:
                self._reset_slots()
                return _no_data_msg("GSTR-2B")
            self.on_action_callback("show_table", {"title": "GSTR-2B ITC", "df": df})
            self._memory["client"] = client
            self._memory["gstin"] = gstin
            self._memory["period"] = period
            self._reset_slots()
            s = _summary_from_df(df, "GSTR2B")
            return f"📊 GSTR-2B loaded for {self._pretty_period(period)}.\n{s}".strip()

        if intent == "query_gstr3b":
            if not self.db.is_available() and not self.db.download_root.exists():
                self._reset_slots()
                return "⚠️ Database/files not found. Please sync data first."
            df = self.db.get_gstr3b_summary(gstin, period)
            if df is None or df.empty:
                self._reset_slots()
                return _no_data_msg("GSTR-3B")
            self.on_action_callback("show_table", {"title": "GSTR-3B Summary", "df": df})
            self._memory["client"] = client
            self._memory["gstin"] = gstin
            self._memory["period"] = period
            self._reset_slots()
            s = _summary_from_df(df, "GSTR3B")
            return f"📊 GSTR-3B loaded for {self._pretty_period(period)}.\n{s}".strip()

        if intent == "reconcile":
            if not self.db.is_available() and not self.db.download_root.exists():
                self._reset_slots()
                return "⚠️ Database/files not found. Please sync data first."
            df = self.db.get_itc_reconciliation(gstin, period)
            if df is None or df.empty:
                self._reset_slots()
                return _no_data_msg("reconciliation")
            self.on_action_callback("show_table", {"title": "ITC Reconciliation", "df": df})
            self._memory["client"] = client
            self._memory["gstin"] = gstin
            self._memory["period"] = period
            self._reset_slots()
            s = _summary_from_df(df, "RECO")
            return f"📊 Reconciliation loaded for {self._pretty_period(period)}.\n{s}".strip()

        if intent == "query_itc_compare":
            if not self.db.is_available() and not self.db.download_root.exists():
                self._reset_slots()
                return "⚠️ Database/files not found. Please sync data first."

            df = self.db.get_itc_availed_vs_available(gstin, period)
            if df is None or df.empty:
                self._reset_slots()
                return _no_data_msg("ITC comparison")

            self.on_action_callback("show_table", {"title": "ITC Availed vs Available", "df": df})
            self._memory["client"] = client
            self._memory["gstin"] = gstin
            self._memory["period"] = period
            self._reset_slots()

            r = df.iloc[0]
            availed = float(r.get("itc_availed_3b", 0) or 0)
            available = float(r.get("itc_available_2b", 0) or 0)
            diff = float(r.get("difference", 0) or 0)
            direction = "higher" if diff > 0 else "lower" if diff < 0 else "equal"
            return (
                f"📊 ITC for {self._pretty_period(period)}\n"
                f"3B availed: {availed:,.2f}\n"
                f"2B available: {available:,.2f}\n"
                f"Difference (3B-2B): {diff:,.2f} ({direction})"
            )

        self._reset_slots()
        return "Done."
