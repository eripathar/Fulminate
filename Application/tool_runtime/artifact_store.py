from __future__ import annotations

import sqlite3
from typing import Any

from Application.tool_runtime.contracts import new_id, utc_now


class ArtifactStore:
    def __init__(self, runtime_store) -> None:
        self.runtime_store = runtime_store

    async def register(self, payload: dict[str, Any]) -> str:
        return (await self.register_many((payload,)))[0]

    async def register_many(self, payloads: tuple[dict[str, Any], ...]) -> tuple[str, ...]:
        if not payloads:
            return ()

        def operation(conn: sqlite3.Connection) -> tuple[str, ...]:
            artifact_ids: list[str] = []
            conn.execute("BEGIN IMMEDIATE")
            try:
                for payload in payloads:
                    artifact_id = new_id("artifact")
                    existing = conn.execute(
                        """
                        SELECT artifact_id FROM task_artifacts
                        WHERE task_id=? AND client_id=? AND artifact_type=?
                          AND period=? AND managed_relative_path=?
                        """,
                        (
                            payload["task_id"], payload["client_id"], payload["artifact_type"],
                            payload["period"], payload["managed_relative_path"],
                        ),
                    ).fetchone()
                    if existing:
                        artifact_ids.append(str(existing["artifact_id"]))
                        continue
                    conn.execute(
                        """
                        INSERT INTO task_artifacts(
                            artifact_id, task_id, client_id, artifact_type, period,
                            display_name, mime_type, byte_size, sha256, modified_at,
                            managed_relative_path, created_at
                        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                        """,
                        (
                            artifact_id, payload["task_id"], payload["client_id"],
                            payload["artifact_type"], payload["period"], payload["display_name"],
                            payload["mime_type"], payload["byte_size"], payload["sha256"],
                            payload["modified_at"], payload["managed_relative_path"], utc_now(),
                        ),
                    )
                    artifact_ids.append(artifact_id)
                conn.execute("COMMIT")
            except Exception:
                conn.execute("ROLLBACK")
                raise
            return tuple(artifact_ids)

        return await self.runtime_store.owner_call(operation)

    async def list_for_run(self, task_id: str) -> list[dict[str, Any]]:
        return await self.runtime_store.owner_call(
            lambda conn: [
                dict(row)
                for row in conn.execute(
                    "SELECT * FROM task_artifacts WHERE task_id=? ORDER BY created_at, artifact_id",
                    (task_id,),
                ).fetchall()
            ]
        )

    async def get(self, artifact_id: str) -> dict[str, Any] | None:
        return await self.runtime_store.owner_call(
            lambda conn: (
                dict(row)
                if (row := conn.execute(
                    "SELECT * FROM task_artifacts WHERE artifact_id=?", (artifact_id,)
                ).fetchone())
                else None
            )
        )
