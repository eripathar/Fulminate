"""Shared opaque pagination for client-scoped stored GST records."""
from __future__ import annotations

import base64
import json
from collections.abc import Callable, Sequence
from typing import TypeVar


DEFAULT_STORED_RECORD_PAGE_SIZE = 20
_Item = TypeVar("_Item")


def paginate_stored_records(
    records: Sequence[_Item],
    *,
    cursor: str,
    client_id: str,
    record_type: str,
    revision: int,
    query: Sequence[str],
    invalid_cursor_message: str,
    revision_error: Callable[[], Exception],
    page_size: int = DEFAULT_STORED_RECORD_PAGE_SIZE,
) -> tuple[list[_Item], str]:
    """Return a stable page bound to its client, record type, revision, and query."""
    offset = 0
    if cursor:
        payload = _decode_cursor(cursor, invalid_cursor_message)
        if payload.get("c") != client_id:
            raise ValueError(f"{record_type.title()} list cursor belongs to a different client.")
        if payload.get("k") != record_type:
            raise ValueError(invalid_cursor_message)
        if int(payload.get("r", -1)) != revision:
            raise revision_error()
        if payload.get("q") != list(query):
            raise ValueError(f"{record_type.title()} list cursor does not match the active view.")
        try:
            offset = int(payload.get("o", 0))
        except (TypeError, ValueError) as exc:
            raise ValueError(invalid_cursor_message) from exc
        if offset < 0:
            raise ValueError(invalid_cursor_message)

    page = list(records[offset:offset + page_size])
    next_offset = offset + len(page)
    next_cursor = (
        _encode_cursor(client_id, record_type, revision, next_offset, query)
        if next_offset < len(records)
        else ""
    )
    return page, next_cursor


def _encode_cursor(
    client_id: str, record_type: str, revision: int, offset: int, query: Sequence[str]
) -> str:
    raw = json.dumps(
        {"c": client_id, "k": record_type, "r": revision, "o": offset, "q": list(query)},
        separators=(",", ":"),
    )
    return base64.urlsafe_b64encode(raw.encode("utf-8")).decode("ascii").rstrip("=")


def _decode_cursor(cursor: str, invalid_cursor_message: str) -> dict[str, object]:
    try:
        value = json.loads(base64.urlsafe_b64decode(cursor + "=" * (-len(cursor) % 4)))
    except Exception as exc:
        raise ValueError(invalid_cursor_message) from exc
    if not isinstance(value, dict):
        raise ValueError(invalid_cursor_message)
    return value
