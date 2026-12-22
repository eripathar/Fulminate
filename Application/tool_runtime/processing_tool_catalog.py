"""Tool projections over existing Conso and Purchase-vs-2B workflows."""
from Application.tool_runtime.definitions import ToolDefinition, ToolRef
from Application.tool_runtime.processing_tool_schemas import (
    PurchaseRecoStart, ConsoStart,
)
from Application.tool_runtime.schemas import GenericResult


def processing_tool_definitions() -> tuple[ToolDefinition, ...]:
    entries = (
        ("reconciliation", "Purchase or GSTR 8A vs GSTR-2B reconciliation", PurchaseRecoStart,
         "Start Purchase-vs-GSTR-2B for one saved client and explicit periods. "
         "Use the Fulminate register picker by default. Use register_source=attachment when supplying files through the CLI. "
         "Set kind=annual_8a_2b for annual GSTR 8A vs 2B: give periods from one financial year; saved Table 8A "
         "files are used by default, or attach the parts through the CLI. "
         "Use task_status to see questions and manage_task to respond."),
        ("consolidation", "Return consolidation", ConsoStart,
         "Consolidate saved GSTR1, GSTR2B or GSTR3B sources for one saved client. "
         "Return existing missing-input/amendment questions rather than choosing answers."),
    )
    return tuple(ToolDefinition(
        ToolRef(name), title, description, model, GenericResult,
        "write",
        allowed_sources=frozenset({"mcp"}), handler_name=name,
        approval_policy="interactive_policy", portal_type="GST",
        idempotency_policy="none", risk="medium",
    ) for name, title, model, description in entries)
