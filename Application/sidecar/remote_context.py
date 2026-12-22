"""Trusted operation identity and the existing application's single workspace."""
from __future__ import annotations

from dataclasses import dataclass
import json
from pathlib import Path
from threading import Lock
from typing import Literal
from uuid import UUID, uuid4

from Application.business_workflows.settings_workflow import load_settings, save_settings

_WORKSPACE_LOCK = Lock()


@dataclass(frozen=True)
class OperationContext:
    """Trusted operation identity; client_id is the business customer ID, never a device."""
    request_id: str
    principal_id: str
    workspace_id: str
    client_id: str | None = None
    source: Literal["ui", "api", "mcp"] = "ui"
    operation_group: Literal["portal", "processing"] = "processing"

    is_admin: bool = False

    def owns(self, binding: tuple | None) -> bool:
        return bool(binding and (binding == self.binding or
                    (self.is_admin and binding[1:] == self.binding[1:])))

    def __post_init__(self) -> None:
        if not self.request_id or not self.principal_id or not self.workspace_id:
            raise ValueError("A trusted operation identity is required.")
        if self.source not in {"ui", "api", "mcp"}:
            raise ValueError("Invalid operation source.")
        if self.operation_group not in {"portal", "processing"}:
            raise ValueError("Invalid operation group.")

    @property
    def binding(self) -> tuple[str, str, str | None]:
        return self.principal_id, self.workspace_id, self.client_id


@dataclass(frozen=True)
class ExecutionLocations:
    """Independent user choices; current execution remains server-only."""

    portal: Literal["server", "client"] = "server"
    processing: Literal["server", "client"] = "server"


class DefaultWorkspaceResolver:
    def __init__(self, settings_file: Path, legacy_settings_file: Path) -> None:
        self.settings_file = settings_file
        self.legacy_settings_file = legacy_settings_file
        self._workspace_id: str | None = None

    def resolve(self) -> str:
        with _WORKSPACE_LOCK:
            if self._workspace_id:
                return self._workspace_id
            source = self.settings_file if self.settings_file.exists() else self.legacy_settings_file
            if source.exists():
                try:
                    raw = source.read_text(encoding="utf-8-sig").strip()
                    if raw and not isinstance(json.loads(raw), dict):
                        raise ValueError()
                except (ValueError, OSError) as exc:
                    raise ValueError("Settings could not be read safely. Repair them before enabling remote access.") from exc
            values = dict(load_settings(self.settings_file, self.legacy_settings_file).values)
            saved = values.get("workspace_id") or values.get("workspace id")
            if saved:
                try:
                    workspace_id = str(UUID(str(saved)))
                except ValueError as exc:
                    raise ValueError("The configured workspace identity is invalid.") from exc
            else:
                workspace_id = str(uuid4())
                values["workspace_id"] = workspace_id
                save_settings(self.settings_file, values, baseline={key: value for key, value in values.items() if key != "workspace_id"})
            self._workspace_id = workspace_id
            return workspace_id
