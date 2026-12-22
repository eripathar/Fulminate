from __future__ import annotations

from collections.abc import Collection
from typing import Any, Mapping

from Application.tool_runtime.contracts import ToolSource
from Application.tool_runtime.definitions import ToolDefinition, effective_mcp_permission
from Application.tool_runtime.registry import ToolRegistry
from Application.tool_runtime.public_contracts import (
    TaskListPublicResultV1,
    TaskPublicResultV1,
)


def _input_schema(definition: ToolDefinition, *, model_facing: bool = False) -> dict[str, Any]:
    schema = (definition.model_input_model if model_facing and definition.model_input_model else definition.input_model).model_json_schema()
    schema.pop("title", None)
    return schema


def _model_input_schema(definition: ToolDefinition) -> dict[str, Any]:
    schema = (definition.model_input_model or definition.input_model).model_json_schema()
    schema.pop("title", None)
    return schema


class ToolSchemaProjector:
    def __init__(self, registry: ToolRegistry) -> None:
        self._registry = registry

    def public_tools(
        self,
        *,
        source: ToolSource,
        available_modules: tuple[str, ...] = (),
        permissions: Mapping[str, str] | None = None,
    ) -> list[dict[str, Any]]:
        return [
            {
                "name": definition.public_name,
                "version": definition.ref.version,
                "description": definition.description,
                "input_schema": _input_schema(definition, model_facing=source in {"mcp", "chat", "agent"}),
                "annotations": {
                    "readOnlyHint": definition.effect == "read",
                    "destructiveHint": definition.risk in {"high", "restricted"},
                    "idempotentHint": definition.idempotency_policy != "none",
                },
            }
            for definition in self._registry.definitions(
                source=source,
                available_modules=available_modules,
            )
            if (
                effective_mcp_permission(definition.ref.name, (permissions or {}).get(definition.ref.name))
                if source == "mcp"
                else (permissions or {}).get(definition.ref.name, definition.default_permission)
            ) != "off"
        ]

    def openai_tools(
        self,
        *,
        available_modules: tuple[str, ...] = (),
        allowlist: Collection[str] | None = None,
    ) -> list[dict[str, Any]]:
        return self.model_tools(source="agent", available_modules=available_modules, allowlist=allowlist)

    def model_tools(
        self,
        *,
        source: ToolSource = "chat",
        available_modules: tuple[str, ...] = (),
        allowlist: Collection[str] | None = None,
    ) -> list[dict[str, Any]]:
        definitions = self._registry.definitions(
            source=source,
            available_modules=available_modules,
        )
        return [
            {
                "type": "function",
                "function": {
                    "name": definition.public_name,
                    "description": definition.description,
                    "parameters": _model_input_schema(definition),
                },
            }
            for definition in definitions
            if definition.model_visible and definition.is_advertised
            and definition.default_permission != "off" and definition.approval_policy != "blocked"
            and (allowlist is None or definition.public_name in allowlist)
            # Agent proposals carry an unversioned name and dispatch the default version.
            and (source != "agent" or definition is self._registry.resolve(definition.public_name))
        ]
