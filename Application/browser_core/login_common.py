from __future__ import annotations

import re
from datetime import datetime
from typing import Optional

from playwright.async_api import Page


class GSTScheduledDowntimeError(RuntimeError):
    pass


class WrongPasswordError(RuntimeError):
    pass


class GSTAutomationRejectedError(RuntimeError):
    def __init__(self, message: str, *, portal_rejected: bool = False):
        super().__init__(message)
        self.portal_rejected = portal_rejected


def _normalize_ws(text: str) -> str:
    return re.sub(r"\s+", " ", (text or "")).strip()


def _try_parse_downtime_datetime(raw: str) -> Optional[datetime]:
    if not raw:
        return None

    t = str(raw)
    t = t.replace("\u2019", "'").replace("\u2018", "'")
    t = t.replace("\u2013", "-").replace("\u2014", "-")
    t = re.sub(r"(\d{1,2})(st|nd|rd|th)", r"\1", t, flags=re.IGNORECASE)
    t = re.sub(r"([A-Za-z]+)\s*[']\s*(\d{2,4})", r"\1 \2", t)
    t = t.replace(",", " ")
    t = _normalize_ws(t)

    formats = [
        "%d %B %y %I:%M %p",
        "%d %b %y %I:%M %p",
        "%d %B %Y %I:%M %p",
        "%d %b %Y %I:%M %p",
        "%d %B %I:%M %p",
        "%d %b %I:%M %p",
    ]

    for fmt in formats:
        try:
            dt = datetime.strptime(t, fmt)
            if "%y" not in fmt and "%Y" not in fmt:
                dt = dt.replace(year=datetime.now().year)
            return dt
        except Exception:
            continue

    return None


async def scheduled_downtime_message_from_current_page(page: Optional[Page]) -> Optional[str]:
    if not page:
        return None

    try:
        body = await page.text_content("body")
    except Exception:
        body = None

    if not body:
        return None

    body_norm = _normalize_ws(body)
    body_lower = body_norm.lower()
    if "scheduled downtime" not in body_lower:
        return None

    end_raw = None
    match = re.search(r"\bfrom\s+(?P<start>.+?)\s+to\s+(?P<end>.+?)(?:\.|$)", body_norm, flags=re.IGNORECASE)
    if match:
        end_raw = _normalize_ws(match.group("end"))

    end_dt = _try_parse_downtime_datetime(end_raw or "")
    if end_dt:
        now = datetime.now()
        time_part = end_dt.strftime("%I:%M %p").lstrip("0")
        if end_dt.date() == now.date():
            return f"GST portal is under Scheduled Downtime. Try after {time_part}."
        date_part = f"{end_dt.day} {end_dt.strftime('%b %Y')}"
        return f"GST portal is under Scheduled Downtime. Try after {time_part} on {date_part}."

    time_src = end_raw or body_norm
    tm = re.search(r"\b(\d{1,2}:\d{2})\s*(AM|PM)\b", time_src, flags=re.IGNORECASE)
    if tm:
        return f"GST portal is under Scheduled Downtime. Try after {tm.group(1)} {tm.group(2).upper()}."

    return "GST portal is under Scheduled Downtime. Please try again later."
