from __future__ import annotations

from Application.tool_runtime.business_tool_catalog import business_tool_definitions
from Application.tool_runtime.definitions import ToolDefinition
from Application.tool_runtime.draft_tool_catalog import draft_tool_definitions
from Application.tool_runtime.schedule_tool_catalog import schedule_tool_definitions
from Application.tool_runtime.gst_login_tool import gst_login_definitions
from Application.tool_runtime.processing_tool_catalog import processing_tool_definitions


def build_tool_definitions() -> tuple[ToolDefinition, ...]:
    return business_tool_definitions() + gst_login_definitions() + schedule_tool_definitions() + processing_tool_definitions() + draft_tool_definitions()
