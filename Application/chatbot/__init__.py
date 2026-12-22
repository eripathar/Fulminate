"""Lazy chatbot components."""

from __future__ import annotations

from importlib import import_module

_EXPORT_MODULES = {
    "ChatbotStateMachine": "state_machine",
    "GSTDBConfig": "data_access",
    "GSTDatabase": "data_access",
    "IntentParser": "intent_parser",
    "ParsedSlotCommand": "slot_parser",
    "parse_slot_command": "slot_parser",
}

__all__ = list(_EXPORT_MODULES)


def __getattr__(name: str):
    module_name = _EXPORT_MODULES.get(name)
    if module_name is None:
        raise AttributeError(name)
    value = getattr(import_module(f"{__name__}.{module_name}"), name)
    globals()[name] = value
    return value


def __dir__() -> list[str]:
    return sorted((*globals(), *__all__))
