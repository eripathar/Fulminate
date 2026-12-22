"""Reads the public `rss.json` notice file. The feed may inform Fulminate but never controls it.

The file is plain data: a version number and short text notices(for _stuff_). Nothing in it is
executed, opened, downloaded or used as a link. Any problem means "nothing to show". 🤷
"""
from __future__ import annotations

import asyncio
import json
import re
import unicodedata
from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone
from typing import Any, Awaitable, Callable

# Maintainer switch: set to False to stop all update and announcement checks.
APP_UPDATE_FEED_ENABLED = True

FEED_URL = "https://raw.githubusercontent.com/eripathar/Fulminate/main/rss.json"
UPCOMING_FEED_URL = "https://raw.githubusercontent.com/eripathar/Fulminate/main/upcoming.json"
FEED_TIMEOUT_SECONDS = 10.0
FEED_MAX_BYTES = 64 * 1024
MAX_ANNOUNCEMENTS = 20
MAX_ID_LENGTH = 64
MAX_TITLE_LENGTH = 100
MAX_MESSAGE_LENGTH = 500
MAX_ANNOUNCEMENT_DISPLAY_LENGTH = 101
MAX_VERSION_LENGTH = 32
IST = timezone(timedelta(hours=5, minutes=30), "IST")

_TOP_LEVEL_FIELDS = frozenset({"latest_version", "announcements"})
_ANNOUNCEMENT_FIELDS = frozenset({"id", "title", "message", "expires"})
_REQUIRED_ANNOUNCEMENT_FIELDS = frozenset({"id", "title", "message"})
_UNSAFE_CHARACTER_CATEGORIES = frozenset({"Cc", "Cf", "Cs", "Co", "Cn", "Zl", "Zp"})
_ID_PATTERN = re.compile(r"[a-z0-9](?:[a-z0-9-]*[a-z0-9])?")
_DATE_PATTERN = re.compile(r"\d{4}-\d{2}-\d{2}")
# PEP 440 public versions in normalized form only: 1.2.3, 1.2.3a0, 1.2.3rc1, 1.2.3.post1, 1.2.3.dev1.
_VERSION_PATTERN = re.compile(
    r"(?P<release>\d+(?:\.\d+)*)(?:(?P<pre_kind>a|b|rc)(?P<pre_number>\d+))?"
    r"(?:\.post(?P<post>\d+))?(?:\.dev(?P<dev>\d+))?"
)
_PRE_RELEASE_RANK = {"a": 0, "b": 1, "rc": 2}
_REJECTED_TEXT_PATTERNS = (
    re.compile(r"[<>]|&(?:#\d+|#x[0-9a-f]+|[a-z][a-z0-9]*);", re.IGNORECASE),  # HTML
    re.compile(r"[a-z][a-z0-9+.-]*://|\bwww\.|\b(?:javascript|data|mailto|tel|file|vbscript):", re.IGNORECASE),  # URLs
    re.compile(
        r"\b[a-z0-9-]+(?:\.[a-z0-9-]+)*\.(?:com|in|org|net|gov|nic|io|co|info|biz|app|dev|me|xyz|ly|gl|site|online|link|to|us|uk|ai)\b",
        re.IGNORECASE,
    ),  # bare domains
    re.compile(r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+"),  # email addresses
)


class FeedRejected(ValueError):
    """The feed could not be used. The message is a fixed reason code, never remote content."""


@dataclass(frozen=True)
class Announcement:
    id: str
    title: str
    message: str
    expires: date | None


@dataclass(frozen=True)
class FeedContent:
    latest_version: str
    announcements: tuple[Announcement, ...]


def version_key(text: object) -> tuple:
    """Return a PEP 440 sort key for a normalized public version, or raise FeedRejected."""
    if not isinstance(text, str) or len(text) > MAX_VERSION_LENGTH:
        raise FeedRejected("version")
    match = _VERSION_PATTERN.fullmatch(text)
    if match is None:
        raise FeedRejected("version")
    release = tuple(int(part) for part in match["release"].split("."))
    while len(release) > 1 and release[-1] == 0:
        release = release[:-1]
    pre, post, dev = match["pre_kind"], match["post"], match["dev"]
    # Same ordering as PEP 440: X.devN < XaN < XbN < XrcN < X < X.postN.
    if pre is None and post is None and dev is not None:
        pre_key = (-1, 0)
    elif pre is None:
        pre_key = (3, 0)
    else:
        pre_key = (_PRE_RELEASE_RANK[pre], int(match["pre_number"]))
    post_key = -1 if post is None else int(post)
    dev_key = (1, 0) if dev is None else (0, int(dev))
    return release, pre_key, post_key, dev_key


def is_newer_version(latest: str, current: str) -> bool:
    try:
        return version_key(latest) > version_key(current)
    except FeedRejected:
        return False


def _reject_duplicate_keys(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    result: dict[str, Any] = {}
    for key, value in pairs:
        if key in result:
            raise FeedRejected("duplicate_key")
        result[key] = value
    return result


def _reject_constant(_: str) -> None:
    raise FeedRejected("invalid_number")


def _plain_text(value: object, limit: int) -> str:
    if not isinstance(value, str):
        raise FeedRejected("text_type")
    text = value.strip()
    if not text or len(text) > limit:
        raise FeedRejected("text_length")
    if any(unicodedata.category(character) in _UNSAFE_CHARACTER_CATEGORIES for character in text):
        raise FeedRejected("text_characters")
    if any(pattern.search(text) for pattern in _REJECTED_TEXT_PATTERNS):
        raise FeedRejected("text_content")
    return text


def _expiry_date(value: object) -> date:
    if not isinstance(value, str) or not _DATE_PATTERN.fullmatch(value):
        raise FeedRejected("expires")
    try:
        return date.fromisoformat(value)
    except ValueError as exc:
        raise FeedRejected("expires") from exc


def _announcement(item: object) -> Announcement:
    if not isinstance(item, dict):
        raise FeedRejected("announcement_type")
    fields = set(item)
    if not fields <= _ANNOUNCEMENT_FIELDS or not _REQUIRED_ANNOUNCEMENT_FIELDS <= fields:
        raise FeedRejected("announcement_fields")
    identifier = item["id"]
    if not isinstance(identifier, str) or len(identifier) > MAX_ID_LENGTH or not _ID_PATTERN.fullmatch(identifier):
        raise FeedRejected("announcement_id")
    title = _plain_text(item["title"], MAX_TITLE_LENGTH)
    message = _plain_text(item["message"], MAX_MESSAGE_LENGTH)
    if len(title) + len(" - ") + len(message) > MAX_ANNOUNCEMENT_DISPLAY_LENGTH:
        raise FeedRejected("text_length")
    return Announcement(
        id=identifier,
        title=title,
        message=message,
        expires=_expiry_date(item["expires"]) if "expires" in item else None,
    )


def parse_feed(raw: bytes) -> FeedContent:
    """Validate the whole feed strictly. Any unexpected field, type or text rejects it."""
    if len(raw) > FEED_MAX_BYTES:
        raise FeedRejected("too_large")
    try:
        text = raw.decode("utf-8")
        document = json.loads(text, object_pairs_hook=_reject_duplicate_keys, parse_constant=_reject_constant)
    except FeedRejected:
        raise
    except (UnicodeDecodeError, ValueError, RecursionError) as exc:
        raise FeedRejected("invalid_json") from exc
    if not isinstance(document, dict) or set(document) != _TOP_LEVEL_FIELDS:
        raise FeedRejected("top_level_fields")
    latest_version = document["latest_version"]
    version_key(latest_version)
    items = document["announcements"]
    if not isinstance(items, list) or len(items) > MAX_ANNOUNCEMENTS:
        raise FeedRejected("announcements")
    announcements = tuple(_announcement(item) for item in items)
    if len({item.id for item in announcements}) != len(announcements):
        raise FeedRejected("duplicate_id")
    return FeedContent(latest_version=latest_version, announcements=announcements)


async def download_feed() -> bytes:
    """GET the fixed URL over verified HTTPS with no redirects, cookies, credentials or proxies."""
    return await download_public_feed(FEED_URL)


async def download_public_feed(url: str) -> bytes:
    if url not in (FEED_URL, UPCOMING_FEED_URL):
        raise FeedRejected("feed_url")
    import httpx

    async with httpx.AsyncClient(
        timeout=FEED_TIMEOUT_SECONDS, follow_redirects=False, verify=True, trust_env=False,
    ) as client:
        async with client.stream("GET", url, headers={"Accept": "application/json"}) as response:
            if response.status_code != 200:
                raise FeedRejected("http_status")
            declared = response.headers.get("content-length", "")
            if declared.isdigit() and int(declared) > FEED_MAX_BYTES:
                raise FeedRejected("too_large")
            chunks: list[bytes] = []
            received = 0
            async for chunk in response.aiter_bytes():
                received += len(chunk)
                if received > FEED_MAX_BYTES:
                    raise FeedRejected("too_large")
                chunks.append(chunk)
            return b"".join(chunks)


def today_in_india() -> date:
    return datetime.now(IST).date()


class AppUpdateFeed:
    """Fetches the feed at most once per process and shares that result with every caller."""

    def __init__(
        self,
        download: Callable[[], Awaitable[bytes]] = download_feed,
        today: Callable[[], date] = today_in_india,
    ) -> None:
        self._download = download
        self._today = today
        self._lock = asyncio.Lock()
        self._loaded = False
        self._content: FeedContent | None = None

    async def _content_once(self) -> FeedContent | None:
        async with self._lock:
            if not self._loaded:
                self._content = await self._fetch()
                self._loaded = True
            return self._content

    async def _fetch(self) -> FeedContent | None:
        try:
            raw = await asyncio.wait_for(self._download(), timeout=FEED_TIMEOUT_SECONDS)
            return parse_feed(raw)
        except FeedRejected as exc:
            reason = str(exc)
        except asyncio.TimeoutError:
            reason = "timeout"
        except Exception:  # Network and TLS failures must not affect the application.
            reason = "network"
        from loguru import logger

        logger.info("Fulminate notice feed skipped ({})", reason)
        return None

    async def status(self, app_version: str) -> dict[str, object]:
        if not APP_UPDATE_FEED_ENABLED:
            return {"update_available": False, "announcements": []}
        content = await self._content_once()
        if content is None:
            return {"update_available": False, "announcements": []}
        today = self._today()
        return {
            "update_available": is_newer_version(content.latest_version, app_version),
            "announcements": [
                {"id": item.id, "title": item.title, "message": item.message}
                for item in content.announcements
                if item.expires is None or item.expires >= today
            ],
        }


_FEED = AppUpdateFeed()


def get_app_update_feed() -> AppUpdateFeed:
    return _FEED
