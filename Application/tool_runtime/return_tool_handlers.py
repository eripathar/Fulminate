from __future__ import annotations

import inspect

from Application.tool_runtime.artifact_registry import RAW_ARTIFACT_BYTE_LIMIT
from Application.tool_runtime.handler_result import HandlerResult


class ReturnToolHandlers:
    async def fetch_returns(
        self, call, *, task_id: str, client_id: str, target=None, progress_callback=None, **_kwargs
    ) -> HandlerResult:
        kwargs = {
            "task_id": task_id,
            "client_id": client_id,
            "login_id": str(target.login_id) if target is not None else "",
            "portal_type": str(target.portal_type) if target is not None else "",
            "periods": call.periods,
            "artifacts": tuple(call.arguments.get("artifacts", ("gstr2b_json",))),
            "overwrite": str(call.arguments.get("overwrite_policy", "")) == "replace",
        }
        parameters = inspect.signature(self.downloads.run_target).parameters
        if "expected_identifier" in parameters:
            kwargs["expected_identifier"] = str(target.identifier_value) if target else ""
        if progress_callback is not None and "progress_callback" in parameters:
            kwargs["progress_callback"] = progress_callback
        if _kwargs.get("defer_browser_gstr1") and "defer_browser_gstr1" in parameters:
            kwargs["defer_browser_gstr1"] = True
        if _kwargs.get("item_completed") is not None and "item_completed" in parameters:
            kwargs["item_completed"] = _kwargs["item_completed"]
        return await self.downloads.run_target(**kwargs)

    async def list_returns(self, call, *, task_id: str, **_kwargs) -> HandlerResult:
        if self.artifact_registry is None:
            return HandlerResult("failed", "Managed artifact access is unavailable.")
        requested = tuple(call.arguments.get("artifacts", ()))
        targets: list[dict[str, object]] = []
        has_issues = False
        missing: dict[tuple[str, str], list[str]] = {}
        for target in call.targets:
            client = await self.clients.by_id(target.client_id)
            artifacts: list[dict[str, object]] = []
            issues: list[dict[str, object]] = []
            for period in call.periods:
                for artifact_type in requested:
                    try:
                        state, registrations, size = await self.artifact_registry.register_data_item(
                            task_id=task_id,
                            target=target,
                            period=period,
                            artifact_type=str(artifact_type),
                            byte_limit=RAW_ARTIFACT_BYTE_LIMIT,
                        )
                    except OSError:
                        has_issues = True
                        issues.append({
                            "code": "stored_file_unavailable", "type": str(artifact_type), "period": period,
                            "message": "The stored file could not be read. Try the lookup again.",
                        })
                        continue
                    if state == "available":
                        artifacts.extend({
                            "type": str(item["artifact_type"]),
                            "period": str(item["period"]),
                            "uri": str(item["resource_uri"]),
                        } for item in registrations)
                    elif state == "too_large":
                        has_issues = True
                        issues.append({
                            "code": "artifact_too_large", "type": str(artifact_type),
                            "period": period, "size": size, "limit": RAW_ARTIFACT_BYTE_LIMIT,
                        })
                    else:
                        has_issues = True
                        missing.setdefault((client.client_id, period), []).append(str(artifact_type))
                        issues.append({
                            "code": "artifact_missing", "type": str(artifact_type),
                            "period": period, "next_action": "fetch_returns",
                        })
            targets.append({
                "target": {"id": client.client_id, "name": client.name or "Saved client"},
                "artifacts": artifacts, "issues": issues,
            })
        result = {"status": "completed_with_issues" if has_issues else "completed", "targets": targets}
        if missing:
            next_arguments = {}
            if sum(map(len, missing.values())) == len(call.targets) * len(call.periods) * len(requested):
                next_arguments = {
                    key: call.arguments[key]
                    for key in ("target", "period", "from_period", "to_period", "periods", "artifacts")
                    if key in call.arguments and call.arguments[key] not in ("", (), [], None)
                }
            elif len(call.targets) == 1 and len({tuple(formats) for formats in missing.values()}) == 1:
                next_arguments = {
                    "target": call.arguments["target"],
                    "periods": tuple(period for _, period in missing),
                    "artifacts": tuple(next(iter(missing.values()))),
                }
            result["agent_next_step"] = {
                "instruction": "Fetch only the combinations marked artifact_missing, then look them up again. "
                               "If fetch_returns is unavailable, ask the user to download them in Fulminate.",
                "tool": "fetch_returns" if next_arguments else "",
                "arguments": next_arguments,
                "when": "now",
            }
        elif any(issue["code"] == "stored_file_unavailable" for item in targets for issue in item["issues"]):
            result["agent_next_step"] = {
                "instruction": "Look up the files marked stored_file_unavailable once more. "
                               "If they still fail, ask the user to check them in Fulminate.",
                "tool": "list_returns", "when": "now",
                "arguments": {key: value for key, value in call.arguments.items() if value not in ("", (), [], None)},
            }
        # A lookup is finished even when files are missing, so a repeat after fetching reads afresh.
        return HandlerResult(
            "completed_with_issues" if has_issues else "succeeded",
            "Return artifacts prepared with issues." if has_issues else "Return artifacts prepared.",
            result,
        )

    async def open_reconciliation_view(self, call, *, client_id: str, **_kwargs) -> HandlerResult:
        return HandlerResult(
            "succeeded",
            "Reconciliation workspace is ready.",
            {
                "navigation": "reconciliation",
                "client_id": client_id,
                "periods": list(call.periods),
                "reconciliation": call.arguments.get("reconciliation", "purchase_gstr2b"),
            },
        )
