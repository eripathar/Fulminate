from __future__ import annotations

import json
import sqlite3
from datetime import datetime, timedelta, timezone
from typing import Any

from Application.tool_runtime.contracts import new_id, utc_now


class ApprovalStoreMixin:
    """Approval persistence and lazy expiry for ToolRuntimeStore."""

    async def create_approval(
        self,
        *,
        task_id: str,
        fingerprint: str,
        payload: dict[str, Any],
        ttl_seconds: int = 600,
        expires_at: str = "",
    ) -> str:
        return await self._run(
            self._create_approval_sync,
            task_id,
            fingerprint,
            payload,
            ttl_seconds,
            expires_at,
        )

    def _create_approval_sync(
        self,
        task_id: str,
        fingerprint: str,
        payload: dict[str, Any],
        ttl_seconds: int,
        requested_expiry: str,
    ) -> str:
        approval_id = new_id("approval")
        now = datetime.now(timezone.utc)
        expires_at = (
            datetime.fromisoformat(requested_expiry)
            if requested_expiry
            else now + timedelta(seconds=max(30, int(ttl_seconds)))
        )
        self._connection().execute(
            """
            INSERT INTO approvals(
                approval_id, task_id, fingerprint, status, expires_at,
                payload_json, created_at, updated_at
            ) VALUES (?, ?, ?, 'pending', ?, ?, ?, ?)
            """,
            (
                approval_id,
                task_id,
                fingerprint,
                expires_at.isoformat(timespec="seconds"),
                json.dumps(payload, separators=(",", ":"), sort_keys=True),
                now.isoformat(timespec="seconds"),
                now.isoformat(timespec="seconds"),
            ),
        )
        return approval_id

    async def get_pending_approval(self, task_id: str) -> dict[str, Any] | None:
        await self.expire_stale_tasks(task_id)
        return await self._run(self._get_pending_approval_sync, task_id)

    def _get_pending_approval_sync(self, task_id: str) -> dict[str, Any] | None:
        row = self._connection().execute(
            """
            SELECT * FROM approvals
            WHERE task_id=? AND status='pending'
            ORDER BY created_at DESC LIMIT 1
            """,
            (task_id,),
        ).fetchone()
        return {**dict(row), "payload": json.loads(row["payload_json"])} if row else None

    async def get_latest_approval(self, task_id: str) -> dict[str, Any] | None:
        await self.expire_stale_tasks(task_id)

        def operation(conn: sqlite3.Connection) -> dict[str, Any] | None:
            row = conn.execute(
                "SELECT * FROM approvals WHERE task_id=? ORDER BY created_at DESC LIMIT 1",
                (task_id,),
            ).fetchone()
            return {**dict(row), "payload": json.loads(row["payload_json"])} if row else None

        return await self.owner_call(operation)

    async def resolve_approval(self, approval_id: str, status: str) -> None:
        await self._run(self._resolve_approval_sync, approval_id, status)

    def _resolve_approval_sync(self, approval_id: str, status: str) -> None:
        self._connection().execute(
            "UPDATE approvals SET status=?, updated_at=? WHERE approval_id=? AND status='pending'",
            (status, utc_now(), approval_id),
        )

    async def expire_stale_tasks(self, task_id: str = "") -> None:
        await self._run(self._expire_stale_tasks_sync, task_id)

    def _expire_stale_tasks_sync(self, task_id: str) -> None:
        now = utc_now()
        conn = self._connection()
        task_filter = " AND task_id=?" if task_id else ""
        parameters: tuple[object, ...] = (now, task_id) if task_id else (now,)
        conn.execute("BEGIN IMMEDIATE")
        try:
            pending = conn.execute(
                "SELECT approval_id, task_id FROM approvals "
                "WHERE status='pending' AND expires_at<=?" + task_filter,
                parameters,
            ).fetchall()
            if pending:
                conn.executemany(
                    "UPDATE approvals SET status='expired', updated_at=? "
                    "WHERE approval_id=? AND status='pending'",
                    [(now, str(row["approval_id"])) for row in pending],
                )
                conn.executemany(
                    "UPDATE tasks SET status='cancelled', status_message='Approval expired.', "
                    "approval_status='rejected', last_updated_at=? "
                    "WHERE task_id=? AND status='working' AND approval_status='pending'",
                    [(now, str(row["task_id"])) for row in pending],
                )
            deadline_filter = " AND task_id=?" if task_id else ""
            conn.execute(
                "UPDATE tasks SET status='failed', "
                "status_message='The approved execution window expired; prepare this request again.', "
                "error_json='{\"code\":\"execution_window_expired\"}', last_updated_at=? "
                "WHERE status='working' AND approval_status='approved' "
                "AND execution_deadline<>'' AND execution_deadline<=?" + deadline_filter,
                ((now, now, task_id) if task_id else (now, now)),
            )
            conn.execute("COMMIT")
        except Exception:
            conn.execute("ROLLBACK")
            raise

    async def create_mcp_access_grant(
        self,
        *,
        client_ids: tuple[str, ...],
        access_level: str,
        session_id: str,
        expires_at: str,
    ) -> None:
        await self._run(
            self._create_mcp_access_grant_sync,
            client_ids,
            access_level,
            session_id,
            expires_at,
        )

    def _create_mcp_access_grant_sync(
        self,
        client_ids: tuple[str, ...],
        access_level: str,
        session_id: str,
        expires_at: str,
    ) -> None:
        now = utc_now()
        self._connection().execute(
            """
            INSERT INTO mcp_access_grants(
                grant_id, client_ids_json, access_level, session_id, expires_at, created_at
            ) VALUES (?, ?, ?, ?, ?, ?)
            """,
            (
                new_id("mcpgrant"),
                json.dumps(sorted(set(client_ids)), separators=(",", ":")),
                access_level,
                session_id,
                expires_at,
                now,
            ),
        )

    async def has_mcp_access_grant(
        self,
        *,
        client_ids: tuple[str, ...],
        session_id: str,
        needs_download: bool = False,
        required_access_level: str = "",
    ) -> bool:
        return await self._run(
            self._has_mcp_access_grant_sync,
            client_ids,
            session_id,
            needs_download,
            required_access_level,
        )

    def _has_mcp_access_grant_sync(
        self,
        client_ids: tuple[str, ...],
        session_id: str,
        needs_download: bool,
        required_access_level: str,
    ) -> bool:
        now = utc_now()
        rows = self._connection().execute(
            """
            SELECT client_ids_json, access_level FROM mcp_access_grants
            WHERE session_id=? AND (expires_at='' OR expires_at>?)
            ORDER BY created_at DESC
            """,
            (session_id, now),
        ).fetchall()
        requested = set(client_ids)
        for row in rows:
            level = str(row["access_level"])
            allowed_levels = {
                "read_notices": {"read_notices", "read_sync_notices"},
            }.get(required_access_level, {required_access_level})
            if required_access_level and level not in allowed_levels:
                continue
            if needs_download and level != "read_download":
                continue
            try:
                allowed = set(json.loads(row["client_ids_json"]))
            except (TypeError, json.JSONDecodeError):
                continue
            if requested.issubset(allowed):
                return True
        return False
