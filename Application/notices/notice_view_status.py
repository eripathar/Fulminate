from __future__ import annotations

from typing import Any, Literal


NoticeViewStatus = Literal["new", "updated", "seen"]


def get_notice_view_status(notice: dict[str, Any]) -> NoticeViewStatus:
    notice_version = max(1, int(notice.get("notice_version", 1)))
    seen_version = notice.get("seen_version")
    if seen_version is None:
        return "new"
    return "seen" if int(seen_version) >= notice_version else "updated"


def initialize_notice_view_status(notice: dict[str, Any], *, seen: bool, at: str | None = None) -> None:
    notice["notice_version"] = 1
    notice["seen_version"] = 1 if seen else None
    notice["seen_at"] = at if seen else None


def advance_notice_version(notice: dict[str, Any]) -> None:
    notice["notice_version"] = max(1, int(notice.get("notice_version", 1))) + 1


def migrate_notice_view_status(notice: dict[str, Any]) -> None:
    legacy_status = str((notice.get("discovery") or {}).get("status", "known"))
    if legacy_status == "updated":
        notice["notice_version"] = 2
        notice["seen_version"] = 1
    elif legacy_status == "new":
        initialize_notice_view_status(notice, seen=False)
    else:
        initialize_notice_view_status(notice, seen=True)
    notice["seen_at"] = (notice.get("discovery") or {}).get("acknowledged_at") or (notice.get("user") or {}).get("read_at")
    (notice.get("user") or {}).pop("read_at", None)
    notice.pop("discovery", None)
