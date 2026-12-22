"""Project validated session artifacts through the authenticated MCP bridge."""
from Application.tool_runtime.artifact_registry import ArtifactAccessError
from Application.tool_runtime.definitions import effective_mcp_permission
from Application.tool_runtime.permission_store import MCP_POLICY_KEY
from Application.tool_runtime.public_contracts import TaskPublicResultV1, mcp_safe_artifacts, mcp_safe_review


async def _mcp_task_payload(runtime, record) -> dict[str, object]:
    """Keep resource-link metadata on the authenticated bridge only."""
    payload = (await _mcp_public_result(runtime, record, include_workbook=True)).model_dump(mode="json")
    await _attach_workbook(runtime, record, payload)
    managed = payload["safe_summary"].get("managed_task")
    if isinstance(managed, dict) and (managed.get("safe_summary") or {}).get("workbook"):
        original = await runtime.store.get_task(managed["task_id"])
        await _attach_workbook(runtime, original, managed, principal_id=record.principal_id)
        payload["result"].pop("managed_task", None)
    if str(getattr(record, "tool_ref", "")).startswith("list_returns@"):
        links = list(await runtime.artifacts.resource_links(record.task_id))
        try:
            exported_paths = await runtime.artifacts.export_mcp_paths(record.task_id)
        except ArtifactAccessError:
            exported_paths = {}
        for target in list((payload.get("safe_summary") or {}).get("targets") or ()):
            for artifact in list(target.get("artifacts") or ()):
                artifact_id = str(artifact.get("uri", "")).rsplit("/", 1)[-1]
                if artifact_id in exported_paths:
                    artifact["path"] = exported_paths[artifact_id]
        for link in links:
            artifact_id = str(link.get("uri", "")).rsplit("/", 1)[-1]
            if artifact_id in exported_paths:
                link["path"] = exported_paths[artifact_id]
        payload["_artifact_delivery"] = {
            "kind": "list_returns_v1",
            "resources": links,
        }
    return payload


async def _attach_workbook(runtime, record, payload, *, principal_id=None):
    summary = payload["safe_summary"]
    workbook = summary.get("workbook")
    if not isinstance(workbook, dict):
        return
    payload["artifacts"] = []
    payload["result"].pop("workbook", None)
    if not workbook.get("uri"):
        return
    uri = workbook["uri"]
    artifact_id = uri.rsplit("/", 1)[-1]
    reference = {"type": workbook["type"], "delivery_error": "The workbook was saved in Fulminate. Its MCP copy is unavailable."}
    if record is not None and record.source == "mcp":
        caller = record.principal_id if principal_id is None else principal_id
        try:
            await runtime.artifacts.authorize_mcp_artifact(artifact_id, caller)
            paths = await runtime.artifacts.export_mcp_paths(record.task_id)
            links = await runtime.artifacts.resource_links(record.task_id)
            await runtime.artifacts.authorize_mcp_artifact(artifact_id, caller)
            link = next(item for item in links if item["uri"] == uri)
            reference = {**workbook, **link, "path": paths[artifact_id]}
        except (ArtifactAccessError, OSError, KeyError, StopIteration):
            pass
    summary["workbook"] = reference


async def _mcp_public_result(runtime, record, *, include_workbook=False) -> TaskPublicResultV1:
    public = await runtime.public_result(record)
    artifacts = public.artifacts
    summary, result = dict(public.safe_summary), dict(public.result)
    if "workbook" in summary:
        artifacts = ()
        if not include_workbook:
            summary.pop("workbook", None)
            result.pop("workbook", None)
    next_step = public.agent_next_step
    if next_step.tool:
        permissions = await runtime.store.tool_permissions(MCP_POLICY_KEY)
        if effective_mcp_permission(next_step.tool, permissions.get(next_step.tool)) == "off":
            # Never point the agent at a tool this connector would refuse; its text keeps the user fallback.
            next_step = next_step.model_copy(update={"tool": "", "arguments": {}, "when": "after_user_action"})
            for copy in (summary, result):
                if "agent_next_step" in copy:
                    copy["agent_next_step"] = next_step.model_dump(mode="json")
    return public.model_copy(
        update={
            "agent_next_step": next_step,
            "review": mcp_safe_review(public.review),
            "artifacts": mcp_safe_artifacts(artifacts),
            "safe_summary": summary,
            "result": result,
        }
    )
