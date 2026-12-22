from __future__ import annotations

import asyncio
from pathlib import Path
from typing import Any

from Application.tool_runtime.handler_result import HandlerResult
from Application.tool_runtime.schemas import ListNoticesResult, McpNoticeListResult


def _project_notice(summary: dict[str, Any]) -> dict[str, Any]:
    from Application.notices.notice_repository import project_notice_business
    return project_notice_business(summary)


async def list_notices(*, clients, app_root: Path, call, client_id: str) -> HandlerResult:
    from Application.notices.notice_repository import NoticeQuery
    from Application.sidecar.notice_paths import create_client_notice_repository

    from Application.business_workflows.list_saved_notices import list_saved_notices
    store = create_client_notice_repository(app_root)
    client, page = await list_saved_notices(clients=clients, repository=store,
        client_id=client_id, query=NoticeQuery(filter_name="all", sort="portal_order", direction="asc"),
        cursor=str(call.arguments.get("cursor", "")))
    scan = dict(page.get("scan_state") or {})
    checked_at = str(scan.get("last_checked_at") or "").strip() or None
    scan_status = "never_checked" if checked_at is None else (
        "partial" if scan.get("last_scan_status") == "partial" else "complete"
    )
    next_step = (
        {
            "instruction": "No stored notice scan exists. Start Basic Notice Sync.",
            "tool": "fetch_notices",
            "arguments": {"target": client.client_id},
            "when": "now",
        }
        if checked_at is None
        else {
            "instruction": "Present the stored notices and ask whether the user wants a fresh GST portal sync.",
            "tool": "fetch_notices",
            "arguments": {"target": client.client_id},
            "when": "after_user_action",
        }
    )
    result = ListNoticesResult.model_validate(
        {
            "client": client.name or "Saved client",
            "last_checked_at": checked_at,
            "scan_status": scan_status,
            "total": int(page.get("total_count", 0)),
            "notices": [_project_notice(item) for item in page.get("notices", ())],
            "next_cursor": str(page.get("next_cursor") or "").strip() or None,
            "agent_next_step": next_step,
        }
    ).model_dump(mode="json")
    return HandlerResult("succeeded", "Stored notices prepared.", result)


def compact_mcp_list_result(public) -> dict[str, Any]:
    """Project an already sanitized Task result for a direct MCP list call."""
    summary = dict(public.safe_summary)
    payload = McpNoticeListResult.model_validate(
        {
            "task_id": public.task_id,
            "status": public.status,
            "message": public.status_message,
            "client": summary.get("client") or "Saved client",
            "synced_at": summary.get("last_checked_at"),
            "scan_status": summary.get("scan_status") or "never_checked",
            "total": int(summary.get("total", 0)),
            "notices": summary.get("notices") or (),
            "next_cursor": summary.get("next_cursor"),
            "agent_next_step": public.agent_next_step.model_dump(mode="json"),
        }
    )
    return payload.model_dump(mode="json")


def sync_completion_summary(job: dict[str, Any], *, client_id: str) -> dict[str, Any]:
    summary = dict(job.get("summary") or {})
    return {
        "status": "completed",
        "checked_at": str(summary.get("checked_at") or "").strip() or None,
        "scan_status": str(summary.get("scan_status") or "").strip() or "complete",
        "total": int(summary.get("total", 0)),
        "new": int(summary.get("new_count", 0)),
        "updated": int(summary.get("updated_count", 0)),
        "unchanged": int(summary.get("unchanged_count", 0)),
        "agent_next_step": {
            "instruction": "List the stored notices for this client.",
            "tool": "list_notices",
            "arguments": {"target": client_id},
            "when": "now",
        },
    }
