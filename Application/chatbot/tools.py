"""Legacy chatbot projection of the model-neutral Tool Registry."""
from __future__ import annotations

from copy import deepcopy
from typing import Any

from Application.tool_runtime.registry import get_tool_registry

_COMPATIBILITY_TOOLS: tuple[tuple[str, str, str, dict[str, Any]], ...] = (
    (
        "find_clients",
        "search_clients",
        "Find matching clients before selecting or downloading for a client.",
        {"type": "object", "properties": {"query": {"type": "string"}}, "required": ["query"]},
    ),
    (
        "download_gstr2b",
        "fetch_returns",
        "Download GSTR-2B JSON for a validated client and GST period range.",
        {
            "type": "object",
            "properties": {
                "client_name": {"type": "string"},
                "from_month": {"type": "string"},
                "to_month": {"type": "string"},
            },
            "required": ["client_name", "from_month", "to_month"],
        },
    ),
    (
        "inspect_register_file",
        "inspect_register_file",
        "Inspect an uploaded register and identify whether it resembles Tally or a purchase register.",
        {
            "type": "object",
            "properties": {"attachment_id": {"type": "string"}},
            "required": ["attachment_id"],
        },
    ),
    (
        "task_purchase_reco",
        "run_purchase_reconciliation",
        "Run validated Purchase Register or Tally data against GSTR-2B.",
        {
            "type": "object",
            "properties": {
                "client_name": {"type": "string"},
                "attachment_id": {"type": "string"},
                "periods": {"type": "array", "items": {"type": "string"}},
            },
            "required": ["client_name", "attachment_id", "periods"],
        },
    ),
    (
        "show_reco_result",
        "open_reconciliation_view",
        "Show a completed reconciliation result in the existing result dialog.",
        {
            "type": "object",
            "properties": {"task_id": {"type": "string"}},
            "required": ["task_id"],
        },
    ),
)


def _project_compatibility_tools() -> tuple[dict[str, Any], ...]:
    registry = get_tool_registry()
    projected: list[dict[str, Any]] = []
    for public_name, registry_name, description, input_schema in _COMPATIBILITY_TOOLS:
        if registry.resolve(registry_name) is None:
            raise RuntimeError(f"Chat compatibility tool has no registry definition: {registry_name}")
        projected.append(
            {
                "name": public_name,
                "description": description,
                "input_schema": input_schema,
            }
        )
    return tuple(projected)


TOOL_SPECS = _project_compatibility_tools()


def public_tool_specs() -> list[dict[str, Any]]:
    return [deepcopy(spec) for spec in TOOL_SPECS]
