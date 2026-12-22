from __future__ import annotations

from Application.tool_runtime.definitions import ToolDefinition, ToolRef
from Application.tool_runtime.schemas import EmptyInput, GenericResult, ModelNameInput, NoticeSyncInput

DESKTOP_SOURCES = frozenset({"ui"})

_DRAFT_READ_TOOLS = (
    "get_available_periods", "get_download_matrix", "get_portal_session_status",
    "get_module_status", "get_reconciliation_result", "get_notice", "get_notice_history",
)
_DRAFT_WRITE_TOOLS = (
    "set_active_period", "create_client", "update_client", "mark_notifications_read",
    "clear_notifications", "start_gst_login", "continue_gst_login", "close_gst_session",
    "navigate_gst_portal", "focus_gst_portal", "set_browser_mode", "ingest_return_files",
    "sync_download_index", "connect_download_root", "save_manual_download",
    "dismiss_manual_download", "open_download_location", "inspect_register_file",
    "resolve_missing_return_files", "merge_return_pdfs",
    "copy_gstr2b_hsn", "export_gst_ledger", "build_refund_workbook",
    "create_reconciliation_template", "run_purchase_reconciliation",
    "run_sales_reconciliation", "run_random_reconciliation", "run_outward_reconciliation",
    "search_taxpayer", "cancel_taxpayer_search", "review_taxpayer_search",
    "recover_taxpayer_search", "update_notice_fields", "analyze_notice",
    "cancel_notice_analysis", "install_browser_runtime", "update_global_settings",
)


def draft_tool_definitions() -> tuple[ToolDefinition, ...]:
    definitions = [
        ToolDefinition(ToolRef(name), name.replace("_", " ").title(), f"Cataloged future adapter for {name}.", EmptyInput, GenericResult, "read", lifecycle="draft")
        for name in _DRAFT_READ_TOOLS
    ]
    definitions.extend(
        ToolDefinition(ToolRef(name), name.replace("_", " ").title(), f"Cataloged future adapter for {name}.", ModelNameInput if name == "analyze_notice" else EmptyInput, GenericResult, "write", lifecycle="draft", approval_policy="interactive_policy")
        for name in _DRAFT_WRITE_TOOLS
    )
    definitions.extend((
        ToolDefinition(ToolRef("sync_notices_detailed"), "Detailed notice sync", "Reserved adapter for capturing recognized notice pages and documents for one client.", NoticeSyncInput, GenericResult, "write", lifecycle="draft", required_modules=("notices-detailed",), approval_policy="interactive_policy"),
        ToolDefinition(ToolRef("pull_local_model"), "Pull local model", "Pull a validated model into a local provider.", ModelNameInput, GenericResult, "write", lifecycle="draft", allowed_sources=DESKTOP_SOURCES, approval_policy="always"),
        ToolDefinition(ToolRef("remove_local_model"), "Remove local model", "Remove a local provider model.", ModelNameInput, GenericResult, "write", lifecycle="draft", risk="high", allowed_sources=DESKTOP_SOURCES, approval_policy="always"),
    ))
    for name in ("file_gst_return", "make_payment", "submit_notice_response", "change_registration"):
        definitions.append(ToolDefinition(ToolRef(name), name.replace("_", " ").title(), "Blocked compliance operation.", EmptyInput, GenericResult, "write", risk="restricted", lifecycle="blocked", allowed_sources=frozenset(), approval_policy="blocked"))
    return tuple(definitions)
