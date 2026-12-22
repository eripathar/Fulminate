"""GST login registration and thin tool adapter over the shared app workflow."""
from __future__ import annotations

from Application.tool_runtime.definitions import ToolDefinition, ToolRef
from Application.tool_runtime.handler_result import HandlerResult
from Application.tool_runtime.schemas import GenericResult, PortalStatusInput


def gst_login_definitions() -> tuple[ToolDefinition, ...]:
    return (ToolDefinition(
        ToolRef("gst_login"), "GST login",
        "Sign in to GST for one chosen saved client using the app's saved login. "
        "Use the same target name or opaque client ID as fetch tools. Requires configured "
        "permission or approval. Credentials stay in Fulminate; subsequent fetches reuse "
        "the matching app session. Does not download, file, or submit anything.",
        PortalStatusInput, GenericResult, "write", risk="medium",
        allowed_sources=frozenset({"ui", "chat", "mcp", "workflow", "agent"}),
        approval_policy="interactive_policy", idempotency_policy="deduplicate_running",
        handler_name="gst_login", model_visible=True, portal_type="GST",
        requires_portal_login=True, default_permission="ask",
    ),)


class GstLoginToolHandlers:
    async def gst_login(self, call, *, client_id: str, target=None, **_kwargs) -> HandlerResult:
        from Application.business_workflows.gst_login_workflow import login_saved_gst_client

        try:
            if target is None or target.client_id != client_id or target.portal_type != "GST":
                return HandlerResult("failed", "A resolved saved GST login is required.")
            client = await self.clients.by_id(client_id)
            login = next((item for item in client.logins if item.login_id == target.login_id), None)
            if (login is None or login.status != "active" or login.portal_type != "GST"
                    or not target.identifier_value or login.identifier_value != target.identifier_value):
                return HandlerResult("failed", "The saved GST login changed; prepare this request again.")
            outcome = await login_saved_gst_client(
                login_id=target.login_id, expected_client_id=client_id,
                expected_gstin=target.identifier_value,
            )
            result = {"login_status": outcome.status}
            if outcome.status == "authenticated":
                result["reused"] = outcome.reused
                return HandlerResult("succeeded", outcome.message, result)
            if outcome.status in {"busy", "user_action_required"}:
                # Finish this attempt so a deliberate retry can run after local
                # attention; do not leave an orphaned working/deduplicated Task.
                result["runtime_attention"] = True
                result["agent_next_step"] = {
                    "instruction": outcome.message, "when": "after_user_action",
                }
                return HandlerResult("completed_with_issues", outcome.message, result)
            return HandlerResult("failed", outcome.message, result, error_code="gst_login_failed")
        except Exception:
            return HandlerResult("failed", "GST login could not start. Review the saved login in Fulminate.", error_code="gst_login_failed")
