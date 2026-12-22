from __future__ import annotations

import re
from datetime import date
from typing import List, Optional, Tuple

try:
    from rapidfuzz import process as rf_process  # type: ignore
except Exception:  # pragma: no cover
    rf_process = None

# Intent parsing (no LLMs, fully offline)
# ---------------------------------------------------------------------------


class IntentParser:
    INTENTS = {
        "download": ["download", "fetch", "get", "pull"],
        "export": ["export", "generate", "create", "produce", "make"],
        "login": ["login", "log in", "sign in", "portal login"],
        "navigate": ["go to", "open", "navigate to", "navigate", "show me", "take me to", "view", "ecl", "ecrl", "notices"],
        "refund": ["refund", "inverted refund", "inv refund"],
        "new_client": ["new client", "add client", "create client", "register client"],
        "stop_download": ["stop download", "cancel download", "abort download", "stop"],
        "status": ["status", "progress", "running", "what is happening", "check", "pending", "done"],
        "query_gstr1": ["gstr1", "gstr-1", "outward", "sales", "b2b", "invoice"],
        "query_gstr2b": ["gstr2b", "gstr-2b", "2b", "itc", "input tax credit", "purchase"],
        "query_gstr3b": ["gstr3b", "gstr-3b", "3b", "summary", "liability"],
        "query_itc_compare": ["itc availed", "itc available", "itc compare", "itc comparison", "itc status"],
        "reconcile": ["reconcil", "match", "mismatch", "itc match", "2a vs 3b", "2b vs 3b"],
        "help": ["help", "what can you", "commands", "options"],
    }

    RETURN_TYPE_MAP = {
        "GSTR1": ["gstr1", "gstr-1", "gst r1", "r1", "outward"],
        "GSTR2B": ["gstr2b", "gstr-2b", "gstr 2b", "2b", "itc"],
        "GSTR3B": ["gstr3b", "gstr-3b", "gstr 3b", "3b", "liability"],
        "GSTR9": ["gstr9", "gstr-9", "9", "annual"],
    }

    PERIOD_PATTERNS = [
        r"\b(0[1-9]|1[0-2])(\d{4})\b",  # 042025
        r"\b(jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)[a-z]*\s*(\d{4})\b",  # April 2025
        r"\b(jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)[a-z]*[\s\-/]*(\d{2})\b",  # Apr 25 / April-25
        r"\b(\d{4})[-/](0[1-9]|1[0-2])\b",  # 2025-04
        r"\b(0[1-9]|1[0-2])[-/](\d{2})\b",  # 04/25
        r"\bfy\s*(\d{2}[-/]\d{2})\b",  # FY 24-25
    ]

    MONTH_MAP = {
        "jan": "01",
        "feb": "02",
        "mar": "03",
        "apr": "04",
        "may": "05",
        "jun": "06",
        "jul": "07",
        "aug": "08",
        "sep": "09",
        "oct": "10",
        "nov": "11",
        "dec": "12",
    }

    def detect_intent(self, text: str) -> str:
        t = (text or "").lower().strip()
        if re.search(r"\b(reset|clear|start over|restart)\b", t):
            return "reset"

        if "itc" in t and ("availed" in t or "claimed" in t or "available" in t):
            return "query_itc_compare"

        for intent, keywords in self.INTENTS.items():
            for kw in keywords:
                if kw in t:
                    return intent

        # Treat direct page names as navigate commands (e.g. "ecl", "ecrl", "notices").
        if self.extract_page_name(t):
            return "navigate"
        return "unknown"

    def extract_explicit_client_phrase(self, text: str) -> Optional[str]:
        t = (text or "").strip()
        if not t:
            return None

        patterns = [
            r"\bfor\s+client\s+(.+?)(?=\b(for|period|gstr|itc|download|export|show|reconcile|status)\b|$)",
            r"\bclient\s+(.+?)(?=\b(for|period|gstr|itc|download|export|show|reconcile|status)\b|$)",
            r"\bfor\s+(.+?)(?=\b(period|gstr|itc|download|export|show|reconcile|status)\b|$)",
        ]

        for pat in patterns:
            m = re.search(pat, t, flags=re.IGNORECASE)
            if m:
                candidate = (m.group(1) or "").strip(" :-,.")
                if candidate:
                    return candidate
        return None

    @staticmethod
    def _clean_for_client(text: str) -> str:
        """Remove non-client words (intent/return/period noise) to improve matching."""
        t = (text or "").lower()
        # Remove periods and year numbers
        t = re.sub(r"\b(0[1-9]|1[0-2])\d{2,4}\b", " ", t)
        t = re.sub(r"\b\d{4}\b", " ", t)
        t = re.sub(r"\b\d{2}\b", " ", t)

        # Remove common commands/keywords
        noise = [
            "download",
            "export",
            "show",
            "status",
            "help",
            "reconcile",
            "for",
            "of",
            "client",
            "period",
            "fy",
            "current",
            "previous",
            "this",
            "last",
            "month",
            "gstr1",
            "gstr2b",
            "gstr3b",
            "gstr-1",
            "gstr-2b",
            "gstr-3b",
            "2b",
            "3b",
        ]
        for w in noise:
            t = re.sub(rf"\b{re.escape(w)}\b", " ", t)

        # Remove month names
        t = re.sub(r"\b(jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)[a-z]*\b", " ", t)
        t = re.sub(r"\s+", " ", t).strip()
        return t

    def extract_return_type(self, text: str) -> Optional[str]:
        t = (text or "").lower()
        # Normalize patterns like "gstr 2b" / "gstr-2b"
        t = re.sub(r"\bgstr\s*[-_]?\s*(\d)\s*([ab]?)\b", r"gstr\1\2", t)
        for rtn, kws in self.RETURN_TYPE_MAP.items():
            for kw in kws:
                if kw in t:
                    return rtn
        # Extra common shorthand
        if re.search(r"\b2b\b", t):
            return "GSTR2B"
        if re.search(r"\b3b\b", t):
            return "GSTR3B"
        if re.search(r"\b1\b", t) and "gstr" in t:
            return "GSTR1"
        return None

    @staticmethod
    def _normalize_year(year_text: str) -> Optional[str]:
        """Normalize year input to YYYY.

        Supports:
        - YYYY (e.g., 2025)
        - YY   (e.g., 25 -> 2025)

        Assumption: GST data is modern (>=2017), so YY always maps to 20YY.
        """
        y = (year_text or "").strip()
        if not y:
            return None
        if re.fullmatch(r"\d{4}", y):
            return y
        if re.fullmatch(r"\d{2}", y):
            return f"20{y}"
        return None

    def extract_period(self, text: str) -> Optional[str]:
        """Return normalized MMYYYY if a single month period is found."""
        t = (text or "").lower()

        # Relative periods
        today = date.today()
        if re.search(r"\b(this|current)\s+month\b", t):
            return f"{today.month:02d}{today.year}"
        if re.search(r"\blast\s+month\b", t):
            y = today.year
            mth = today.month - 1
            if mth <= 0:
                mth = 12
                y -= 1
            return f"{mth:02d}{y}"

        # 1) MMYYYY
        m = re.search(self.PERIOD_PATTERNS[0], t)
        if m:
            return f"{m.group(1)}{m.group(2)}"

        # 2) Month name + year
        m = re.search(self.PERIOD_PATTERNS[1], t)
        if m:
            mon = self.MONTH_MAP.get(m.group(1)[:3].lower())
            if mon:
                return f"{mon}{m.group(2)}"

        # 3) Month name + 2-digit year
        m = re.search(self.PERIOD_PATTERNS[2], t)
        if m:
            mon = self.MONTH_MAP.get(m.group(1)[:3].lower())
            yr = self._normalize_year(m.group(2))
            if mon and yr:
                return f"{mon}{yr}"

        # 4) YYYY-MM
        m = re.search(self.PERIOD_PATTERNS[3], t)
        if m:
            return f"{m.group(2)}{m.group(1)}"

        # 5) MM/YY
        m = re.search(self.PERIOD_PATTERNS[4], t)
        if m:
            yr = self._normalize_year(m.group(2))
            if yr:
                return f"{m.group(1)}{yr}"

        # FY handled via extract_period_range
        return None

    def extract_period_range(self, text: str) -> Optional[Tuple[str, str]]:
        """If FY 24-25 is found, return (from_MMYYYY, to_MMYYYY)."""
        t = (text or "").lower()

        # Relative FY shortcuts
        if re.search(r"\b(current|this)\s*fy\b", t) or re.search(r"\bfy\s*current\b", t):
            today = date.today()
            # FY is Apr->Mar
            if today.month >= 4:
                start_year = today.year
                end_year = today.year + 1
            else:
                start_year = today.year - 1
                end_year = today.year
            return (f"04{start_year}", f"03{end_year}")

        if re.search(r"\b(previous|prev|last)\s*fy\b", t):
            today = date.today()
            if today.month >= 4:
                start_year = today.year - 1
                end_year = today.year
            else:
                start_year = today.year - 2
                end_year = today.year - 1
            return (f"04{start_year}", f"03{end_year}")

        # Explicit ranges like "Apr 25 to Dec 25" or "042025-122025"
        m = re.search(r"\b(?P<a>\d{6})\s*(to|\-|–|—)\s*(?P<b>\d{6})\b", t)
        if m:
            a = m.group("a")
            b = m.group("b")
            if re.fullmatch(r"(0[1-9]|1[0-2])\d{4}", a) and re.fullmatch(r"(0[1-9]|1[0-2])\d{4}", b):
                return (a, b)

        # Month-name ranges
        m = re.search(
            r"\b(?P<m1>jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)[a-z]*\s*(?P<y1>\d{2,4})\s*(to|\-|–|—)\s*(?P<m2>jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)[a-z]*\s*(?P<y2>\d{2,4})\b",
            t,
        )
        if m:
            mon1 = self.MONTH_MAP.get(m.group("m1")[:3].lower())
            mon2 = self.MONTH_MAP.get(m.group("m2")[:3].lower())
            y1 = self._normalize_year(m.group("y1"))
            y2 = self._normalize_year(m.group("y2"))
            if mon1 and mon2 and y1 and y2:
                return (f"{mon1}{y1}", f"{mon2}{y2}")

        m = re.search(self.PERIOD_PATTERNS[5], t)
        if not m:
            return None

        fy = m.group(1).replace("/", "-")
        try:
            start_yy, end_yy = fy.split("-")
            start_year = 2000 + int(start_yy)
            end_year = 2000 + int(end_yy)
        except Exception:
            return None

        # FY is Apr(start) -> Mar(end)
        return (f"04{start_year}", f"03{end_year}")

    def extract_client(self, text: str, client_list: List[str]) -> Tuple[Optional[str], float]:
        if not client_list:
            return (None, 0.0)

        if rf_process is None:
            # Fallback: substring match
            t = self._clean_for_client(text) or (text or "").lower()
            for c in client_list:
                if c.lower() in t:
                    return (c, 100.0)
            return (None, 0.0)

        try:
            q = self._clean_for_client(text) or (text or "")
            res = rf_process.extractOne(q, client_list, score_cutoff=55)
            if not res:
                return (None, 0.0)
            match, score, _idx = res
            return (match, float(score))
        except Exception:
            return (None, 0.0)

    def extract_page_name(self, text: str) -> Optional[str]:
        """Extract page name for navigation from user text.
        Returns page_id if found, None otherwise.
        """
        try:
            from Application.navigation_registry import find_page_by_name
            
            # Remove common navigation keywords to isolate page name
            t = (text or "").lower()
            for prefix in ["go to", "open", "navigate to", "navigate", "show me", "take me to", "view"]:
                if t.startswith(prefix):
                    t = t[len(prefix):].strip()
                    break
            
            page_def = find_page_by_name(t)
            if page_def:
                return page_def.page_id
            return None
        except Exception:
            return None

    def suggest_page_names(self, text: str, limit: int = 5) -> List[str]:
        """Return likely page names when navigate query is ambiguous."""
        try:
            from Application.navigation_registry import get_page_name_suggestions

            t = (text or "").lower()
            for prefix in ["go to", "open", "navigate to", "navigate", "show me", "take me to", "view"]:
                if t.startswith(prefix):
                    t = t[len(prefix):].strip()
                    break
            return get_page_name_suggestions(t, limit=limit)
        except Exception:
            return []


