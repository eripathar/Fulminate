"""Validated public calendar with an offline fallbuck."""
from __future__ import annotations

import asyncio
import json
import os
import tempfile
from pathlib import Path
from time import monotonic
from typing import Awaitable, Callable

from Application.business_workflows.app_update_feed import (
    FEED_MAX_BYTES,
    FEED_TIMEOUT_SECONDS,
    MAX_ID_LENGTH,
    MAX_MESSAGE_LENGTH,
    MAX_TITLE_LENGTH,
    UPCOMING_FEED_URL,
    FeedRejected,
    _ID_PATTERN,
    _expiry_date,
    _plain_text,
    _reject_constant,
    _reject_duplicate_keys,
    download_public_feed,
)

MAX_EVENTS = 256
STARTUP_DELAY_SECONDS = 63.0
_EVENT_FIELDS = {"id", "title", "date", "message"}


def parse_upcoming(raw: bytes) -> list[dict[str, str]]:
    if len(raw) > FEED_MAX_BYTES:
        raise FeedRejected("too_large")
    try:
        doc = json.loads(
            raw.decode("utf-8"),
            object_pairs_hook=_reject_duplicate_keys,
            parse_constant=_reject_constant,
        )
    except FeedRejected:
        raise
    except (ValueError, RecursionError) as exc:
        raise FeedRejected("invalid_json") from exc
    if not isinstance(doc, dict) or set(doc) != {"events"}:
        raise FeedRejected("top_level_fields")
    items = doc["events"]
    if not isinstance(items, list) or len(items) > MAX_EVENTS:
        raise FeedRejected("events")

    result: list[dict[str, str]] = []
    seen: set[str] = set()
    for item in items:
        if not isinstance(item, dict) or set(item) != _EVENT_FIELDS:
            raise FeedRejected("event_fields")
        identifier = item["id"]
        if not isinstance(identifier, str) or len(identifier) > MAX_ID_LENGTH or not _ID_PATTERN.fullmatch(identifier):
            raise FeedRejected("event_id")
        if identifier in seen:
            raise FeedRejected("duplicate_id")
        seen.add(identifier)
        result.append({
            "id": f"public:{identifier}",
            "title": _plain_text(item["title"], MAX_TITLE_LENGTH),
            "date": _expiry_date(item["date"]).isoformat(),
            "message": _plain_text(item["message"], MAX_MESSAGE_LENGTH),
            "kind": "public",
        })
    return result


def _read_local(path: Path) -> list[dict[str, str]] | None:
    try:
        with path.open("rb") as stream:
            return parse_upcoming(stream.read(FEED_MAX_BYTES + 1))
    except (OSError, FeedRejected):
        return None


def _modified_at(path: Path) -> float | None:
    try:
        return path.stat().st_mtime
    except OSError:
        return None


def _write_cache(path: Path, raw: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, temporary = tempfile.mkstemp(prefix=".upcoming-", suffix=".tmp", dir=path.parent)
    try:
        with os.fdopen(fd, "wb") as stream:
            stream.write(raw)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temporary, path)
    finally:
        Path(temporary).unlink(missing_ok=True)


async def _download_upcoming() -> bytes:
    return await download_public_feed(UPCOMING_FEED_URL)


class UpcomingFeed:
    def __init__(
        self,
        bundled: Path,
        cache: Callable[[], Path],
        *,
        download: Callable[[], Awaitable[bytes]] = _download_upcoming,
        clock: Callable[[], float] = monotonic,
        delay: float = STARTUP_DELAY_SECONDS,
        sleep: Callable[[float], Awaitable[object]] = asyncio.sleep,
    ):
        self._bundled = bundled
        self._cache = cache
        self._download = download
        self._clock = clock
        self._sleep = sleep
        self._ready_at = clock() + delay
        self._lock = asyncio.Lock()
        self._attempted = False
        self._remote: list[dict[str, str]] | None = None

    def _local(self) -> list[dict[str, str]]:
        if self._remote is not None:
            return [dict(event) for event in self._remote]
        try:
            cache_path = self._cache()
            cached = _read_local(cache_path)
        except (OSError, ValueError, RuntimeError):
            cache_path, cached = None, None
        # A calendar bundled with a newer app build replaces a cache downloaded earlier.
        bundled_at = _modified_at(self._bundled)
        cached_at = _modified_at(cache_path) if cache_path is not None else None
        if cached is not None and (bundled_at is None or (cached_at is not None and cached_at >= bundled_at)):
            return cached
        bundled = _read_local(self._bundled)
        if bundled is not None:
            return bundled
        return cached or []

    async def events(self, *, refresh: bool = False) -> list[dict[str, str]]:
        if refresh:
            # An early request waits for the startup delay instead of being dropped.
            remaining = self._ready_at - self._clock()
            if remaining > 0:
                await self._sleep(remaining)
            async with self._lock:
                if not self._attempted:
                    self._attempted = True
                    await self._refresh()
        return await asyncio.to_thread(self._local)

    async def _refresh(self) -> None:
        from loguru import logger

        try:
            raw = await asyncio.wait_for(self._download(), timeout=FEED_TIMEOUT_SECONDS)
            self._remote = parse_upcoming(raw)
        except Exception:
            logger.info("Fulminate upcoming feed skipped (invalid or unavailable)")
            return
        try:
            await asyncio.to_thread(_write_cache, self._cache(), raw)
        except (OSError, ValueError, RuntimeError):
            logger.warning("Fulminate upcoming feed cache unavailable")
