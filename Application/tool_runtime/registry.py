from __future__ import annotations

from collections.abc import Iterable
from threading import RLock

from Application.tool_runtime.catalog import build_tool_definitions
from Application.tool_runtime.contracts import ToolSource
from Application.tool_runtime.definitions import ToolDefinition


class ToolRegistry:
    def __init__(self, definitions: Iterable[ToolDefinition] = ()) -> None:
        self._definitions: dict[tuple[str, int], ToolDefinition] = {}
        self._aliases: dict[str, tuple[str, int]] = {}
        for definition in definitions:
            self.register(definition)

    def register(self, definition: ToolDefinition) -> None:
        key = (definition.ref.name, definition.ref.version)
        if key in self._definitions:
            raise ValueError(f"Duplicate tool definition: {definition.ref}")
        self._definitions[key] = definition
        for alias in definition.aliases:
            normalized = str(alias).strip()
            if normalized in self._aliases:
                raise ValueError(f"Duplicate tool alias: {normalized}")
            self._aliases[normalized] = key

    def resolve(self, name: str, version: int = 1) -> ToolDefinition | None:
        normalized = str(name or "").strip()
        key = self._aliases.get(normalized, (normalized, int(version)))
        return self._definitions.get(key)

    def definitions(
        self,
        *,
        source: ToolSource | None = None,
        available_modules: Iterable[str] = (),
        include_draft: bool = False,
        include_blocked: bool = False,
        include_unavailable: bool = False,
    ) -> tuple[ToolDefinition, ...]:
        modules = set(available_modules)
        result: list[ToolDefinition] = []
        for definition in self._definitions.values():
            if definition.lifecycle == "draft" and not include_draft:
                continue
            if definition.lifecycle == "blocked" and not include_blocked:
                continue
            if source and source not in definition.allowed_sources:
                continue
            if (
                not include_unavailable
                and definition.required_modules
                and not set(definition.required_modules).issubset(modules)
            ):
                continue
            result.append(definition)
        return tuple(result)

    def validate(self) -> None:
        for definition in self._definitions.values():
            if definition.is_advertised and not definition.handler_name:
                raise ValueError(f"Active tool has no handler: {definition.ref}")
            definition.input_model.model_json_schema()
            definition.result_model.model_json_schema()


_LOCK = RLock()
_REGISTRY: ToolRegistry | None = None


def get_tool_registry() -> ToolRegistry:
    global _REGISTRY
    with _LOCK:
        if _REGISTRY is None:
            registry = ToolRegistry(build_tool_definitions())
            registry.validate()
            _REGISTRY = registry
        return _REGISTRY
