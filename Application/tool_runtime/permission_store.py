from __future__ import annotations

import sqlite3

from Application.tool_runtime.contracts import utc_now
from Application.tool_runtime.definitions import ToolPermission

MCP_POLICY_KEY = "policy:mcp-global"
STALE_MCP_WORK_MESSAGE = "This request came from an earlier Fulminate session. Send it again from your AI app."


class ToolPermissionStoreMixin:
    async def tool_permissions(self, principal_id: str) -> dict[str, ToolPermission]:
        def operation(conn: sqlite3.Connection) -> dict[str, ToolPermission]:
            rows = conn.execute(
                "SELECT tool_name, permission FROM tool_permissions WHERE principal_id=?",
                (principal_id,),
            ).fetchall()
            return {str(row["tool_name"]): str(row["permission"]) for row in rows}  # type: ignore[return-value]

        return await self.owner_call(operation)

    async def save_tool_permissions(
        self, principal_id: str, permissions: dict[str, ToolPermission]
    ) -> None:
        def operation(conn: sqlite3.Connection) -> None:
            conn.execute("BEGIN IMMEDIATE")
            try:
                conn.execute("DELETE FROM tool_permissions WHERE principal_id=?", (principal_id,))
                conn.executemany(
                    "INSERT INTO tool_permissions(principal_id, tool_name, permission, updated_at) "
                    "VALUES (?, ?, ?, ?)",
                    [
                        (principal_id, tool_name, permission, utc_now())
                        for tool_name, permission in sorted(permissions.items())
                    ],
                )
                conn.execute("COMMIT")
            except Exception:
                conn.execute("ROLLBACK")
                raise

        await self.owner_call(operation)
