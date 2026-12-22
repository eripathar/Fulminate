from __future__ import annotations

import hashlib
from typing import Any

from pydantic import ValidationError

from Application.business_rules.gstin_validation import normalize_gstin
from Application.processing.clients import is_valid_gstin
from Application.tool_runtime.artifacts import (
    GST_RETURN_ARTIFACT_KEYS,
    RETURN_ARTIFACT_KEYS,
    canonical_return_artifact_keys,
    get_return_artifact,
    suggest_return_artifact,
)
from Application.tool_runtime.client_directory import ClientDirectory, ClientResolutionError, normalize_client_match
from Application.tool_runtime.contracts import (
    ResolvedToolCall,
    ResolvedToolTarget,
    ToolCallProposal,
    canonical_json,
    new_id,
    thaw,
)
from Application.tool_runtime.period_resolution import PeriodResolutionError, resolve_periods
from Application.tool_runtime.registry import ToolRegistry
from Application.tool_runtime.schemas import (
    ClientTarget,
    ListNoticesInput,
    ListReturnsInput,
    NoticeListInput,
    PeriodSelection,
    PortalStatusInput,
    ReturnArtifactsInput,
)

MAX_DOWNLOAD_CLIENTS = 50
MAX_DOWNLOAD_ITEMS = 500
MAX_GET_DATA_ITEMS = 50
VALIDATION_MESSAGE_LIMIT = 300
ARTIFACT_ECHO_LIMIT = 40
class ToolResolutionError(ValueError):
    def __init__(self, message: str, *, code: str = "invalid_request", candidates: tuple[object, ...] = (), target_query: str = "", audit_reason: str = "") -> None:
        super().__init__(message)
        self.code = code
        self.candidates = candidates
        self.target_query = target_query
        self.audit_reason = audit_reason


class ToolCallResolver:
    def __init__(
        self,
        registry: ToolRegistry,
        clients: ClientDirectory,
        *,
        available_modules: tuple[str, ...] = (),
    ) -> None:
        self.registry = registry
        self.clients = clients
        self.available_modules = frozenset(available_modules)

    async def _resolve_target(
        self,
        target: ClientTarget,
        proposal: ToolCallProposal,
    ) -> tuple[str, ...]:
        try:
            if target.kind == "selection":
                resolved: list[str] = []
                for client_id in target.client_ids:
                    try:
                        resolved.append((await self.clients.by_id(client_id)).client_id)
                    except ClientResolutionError:
                        continue
                for segment_id in target.segment_ids:
                    try:
                        resolved.extend(
                            item.client_id for item in await self.clients.segment_members_by_id(segment_id)
                        )
                    except ClientResolutionError:
                        continue
                unique = tuple(dict.fromkeys(resolved))
                if not unique:
                    raise ToolResolutionError(
                        "No available clients remain in this schedule selection.",
                        code="empty_target",
                    )
                return unique
            if target.kind == "segment":
                return tuple(item.client_id for item in await self.clients.segment_members(target.value))
            if target.kind == "target":
                target_key = normalize_client_match(target.value)
                segments = await self.clients.segment_summaries()
                clients = await self.clients.all()
                prefix, separator, prefixed_value = target.value.partition(":")
                requested_kind = prefix.strip().casefold() if separator else ""
                if requested_kind in {"client", "segment"}:
                    target_key = normalize_client_match(prefixed_value)
                    if not target_key:
                        raise ToolResolutionError("A client or segment name is required.", code="clarification_required")
                matching_segments = [
                    item for item in segments
                    if normalize_client_match(item.get("segment") or item.get("display_name") or item.get("name")) == target_key
                ]
                matching_clients = [
                    client for client in clients
                    if target_key in {
                        normalize_client_match(client.client_id),
                        normalize_client_match(client.name),
                        normalize_client_match(client.username),
                        normalize_client_match(f"{client.name} {client.username}"),
                    }
                ]
                if requested_kind == "client":
                    matching_segments = []
                elif requested_kind == "segment":
                    matching_clients = []
                if matching_segments and matching_clients:
                    raise ToolResolutionError(
                        "That name matches both a saved client and segment. Use client: or segment: to choose.",
                        code="clarification_required",
                        candidates=tuple(
                            [{"display_name": f"client:{item.name or item.username}"} for item in matching_clients]
                            + [{"display_name": f"segment:{item.get('segment') or item.get('display_name') or item.get('name')}"} for item in matching_segments]
                        ),
                        target_query=target.value,
                    )
                if len(matching_clients) > 1:
                    raise ToolResolutionError(
                        "More than one saved client has that exact name.",
                        code="clarification_required",
                        candidates=tuple({"display_name": item.name or item.username} for item in matching_clients),
                        target_query=target.value,
                    )
                if matching_clients:
                    return (matching_clients[0].client_id,)
                if matching_segments:
                    matching_segment = matching_segments[0]
                    segment_id = str(matching_segment.get("segment_id", ""))
                    members = await self.clients.segment_members_by_id(segment_id)
                    if not members:
                        raise ToolResolutionError(
                            "The saved segment has no active members.",
                            code="clarification_required",
                            target_query=target.value,
                        )
                    return tuple(item.client_id for item in members)
                candidates = await self.clients.search(target.value)
                raise ToolResolutionError(
                    "No exact saved client or segment match was found.",
                    code="clarification_required",
                    candidates=tuple({"display_name": str(item.get("display_name", ""))} for item in candidates),
                    target_query=target.value,
                )
            if target.kind == "current_client":
                if proposal.source not in {"ui", "chat"}:
                    raise ToolResolutionError("Only interactive calls can use the current client.")
                client_id = proposal.context.selected_client_id if proposal.context else ""
                if not client_id:
                    raise ToolResolutionError("Select a client before running this tool.", code="clarification_required")
                return ((await self.clients.by_id(client_id)).client_id,)
            return ((await self.clients.resolve_exact(target.value)).client_id,)
        except ClientResolutionError as exc:
            raise ToolResolutionError(
                str(exc),
                code="clarification_required",
                candidates=tuple({"display_name": item.display_name} for item in exc.candidates),
                target_query=target.value,
            ) from exc

    async def resolve(self, proposal: ToolCallProposal) -> ResolvedToolCall:
        definition = self.registry.resolve(proposal.tool_name, proposal.tool_version)
        if definition is None or not definition.is_advertised:
            raise ToolResolutionError("Unknown or unavailable tool.", code="unknown_tool")
        if proposal.source not in definition.allowed_sources:
            raise ToolResolutionError("This tool is not available from the requested source.", code="source_forbidden")
        if not set(definition.required_modules).issubset(self.available_modules):
            raise ToolResolutionError("A required optional module is unavailable.", code="module_unavailable")
        # Pydantic retains frozen mappings in unconstrained fields unless they are thawed.
        raw_arguments = dict(thaw(proposal.arguments))
        if definition.ref.name == "fetch_returns" and _uses_flat_return_arguments(raw_arguments):
            try:
                flat = ReturnArtifactsInput.model_validate(raw_arguments)
            except ValidationError as exc:
                detail = exc.errors(include_input=False)[0]["msg"]
                raise ToolResolutionError(detail, code="schema_validation") from exc
            raw_arguments = {
                "target": {"kind": "target", "value": flat.target},
                "period": {"policy": "explicit", "periods": list(_flat_return_periods(flat))},
                "artifacts": list(flat.artifacts),
                "overwrite_policy": flat.overwrite_policy,
            }
        elif definition.ref.name in {"fetch_notices", "fetch_refunds"} and "target" in raw_arguments:
            flat = _validate_flat(PortalStatusInput, raw_arguments)
            raw_arguments = {"target": {"kind": "target", "value": flat.target}}
        elif (
            definition.ref.name in {"fetch_appeals", "fetch_drc03s"}
            and isinstance(raw_arguments.get("target"), str)
        ):
            # Expand only the one-line target; the strict schema rejects stray fields
            # and supplies the previous-month default when period is omitted.
            raw_arguments = {**raw_arguments, "target": {"kind": "target", "value": raw_arguments["target"]}}
        elif definition.ref.name in {"list_notices", "list_appeals", "list_drc03s", "list_refunds"} and "target" in raw_arguments:
            flat = _validate_flat(ListNoticesInput, raw_arguments)
            raw_arguments = {
                "target": {"kind": "target", "value": flat.target},
                "cursor": flat.cursor,
            }
        try:
            validated = definition.input_model.model_validate(raw_arguments)
        except ValidationError as exc:
            raise ToolResolutionError(_validation_message(definition.input_model, exc), code="schema_validation") from exc

        arguments: dict[str, Any] = validated.model_dump(mode="json", exclude_none=False)
        client_ids: tuple[str, ...] = ()
        target_value = getattr(validated, "target", None)
        if isinstance(validated, (ReturnArtifactsInput, ListReturnsInput)):
            target_value = ClientTarget(kind="target", value=validated.target)
        elif isinstance(validated, PortalStatusInput):
            target_value = ClientTarget(kind="target", value=validated.target)
        elif isinstance(validated, NoticeListInput):
            target_value = validated.target
        if isinstance(target_value, ClientTarget):
            if (
                proposal.source == "mcp"
                and definition.ref.name in {
                    "list_notices", "list_appeals", "list_drc03s", "list_refunds",
                    "fetch_notices", "fetch_appeals", "fetch_drc03s", "fetch_refunds",
                }
                and is_valid_gstin(normalize_gstin(target_value.value))
            ):
                raise ToolResolutionError(
                    "No exact saved client or segment match was found.",
                    code="clarification_required",
                    audit_reason="forbidden_identifier_shape",
                )
            client_ids = await self._resolve_target(target_value, proposal)
        elif "client_id" in arguments:
            try:
                client_ids = ((await self.clients.by_id(str(arguments["client_id"]))).client_id,)
            except ClientResolutionError as exc:
                raise ToolResolutionError(str(exc), code="clarification_required") from exc
        if len(client_ids) > 1 and not definition.supports_batch:
            raise ToolResolutionError(
                "This tool currently supports one client at a time.",
                code="batch_not_supported",
                target_query=str(getattr(target_value, "value", "")),
            )

        period_value = getattr(validated, "period", None)
        try:
            periods = (
                _flat_return_periods(validated)
                if isinstance(validated, (ReturnArtifactsInput, ListReturnsInput))
                else resolve_periods(period_value if isinstance(period_value, PeriodSelection) else None, proposal)
                if hasattr(validated, "period")
                else ()
            )
        except PeriodResolutionError as exc:
            code = "period_context_missing" if proposal.source == "mcp" and period_value is None else "invalid_period"
            raise ToolResolutionError(str(exc), code=code) from exc
        targets: tuple[ResolvedToolTarget, ...] = ()
        if client_ids:
            resolved_clients = tuple(
                [await self.clients.by_id(client_id) for client_id in client_ids]
            )
            resolved_targets: list[ResolvedToolTarget] = []
            for client in resolved_clients:
                login = next(
                    (
                        item for item in client.logins
                        if item.portal_type == definition.portal_type and item.status == "active"
                    ),
                    None,
                )
                if definition.requires_portal_login and login is None:
                    raise ToolResolutionError(
                        f"The selected client has no active {definition.portal_type} login.",
                        code="portal_login_required",
                    )
                resolved_targets.append(
                    ResolvedToolTarget(
                        client_id=client.client_id,
                        login_id=login.login_id if login is not None else "",
                        portal_type=definition.portal_type,
                        identifier_value=(
                            login.identifier_value
                            if login is not None
                            else (client.gstin if definition.portal_type == "GST" else "")
                        ),
                    )
                )
            targets = tuple(resolved_targets)
        if definition.ref.name == "fetch_returns":
            requested_artifacts = _canonicalize_return_artifacts(
                arguments,
                allowed_keys=RETURN_ARTIFACT_KEYS,
                label="return",
            )
            for key in requested_artifacts:
                artifact = get_return_artifact(key)
                if artifact and artifact.required_module not in self.available_modules:
                    raise ToolResolutionError(
                        f"The {artifact.display_name} module is unavailable.",
                        code="module_unavailable",
                    )
            if len(client_ids) > MAX_DOWNLOAD_CLIENTS:
                raise ToolResolutionError(
                    f"A download Task supports at most {MAX_DOWNLOAD_CLIENTS} clients.",
                    code="batch_too_large",
                )
            item_count = len(client_ids) * len(periods) * len(requested_artifacts)
            if item_count > MAX_DOWNLOAD_ITEMS:
                raise ToolResolutionError(
                    f"A download Task supports at most {MAX_DOWNLOAD_ITEMS} client-period-artifact items.",
                    code="batch_too_large",
                )
        if definition.ref.name == "list_returns":
            requested_artifacts = _canonicalize_return_artifacts(
                arguments,
                allowed_keys=GST_RETURN_ARTIFACT_KEYS,
                label="GST return",
            )
            item_count = len(client_ids) * len(periods) * len(requested_artifacts)
            if item_count > MAX_GET_DATA_ITEMS:
                months_per_request = MAX_GET_DATA_ITEMS // (len(client_ids) * len(requested_artifacts))
                split = f"Use at most {months_per_request} months per lookup." if months_per_request else "Split by client or format."
                message = f"This lookup requests {item_count} items. The limit is {MAX_GET_DATA_ITEMS}. {split}"
                raise ToolResolutionError(message, code="too_many_items")
            if len(client_ids) > MAX_DOWNLOAD_CLIENTS:
                raise ToolResolutionError(
                    f"This GST return request supports at most {MAX_DOWNLOAD_CLIENTS} clients.",
                    code="batch_too_large",
                )

        identity = {
            "schema_version": 1,
            "tool_ref": str(definition.ref),
            "source": proposal.source,
            "client_ids": client_ids,
            "targets": [target.model_dump(mode="json") for target in targets],
            "periods": periods,
            "arguments": arguments,
        }
        fingerprint = hashlib.sha256(canonical_json(identity).encode("utf-8")).hexdigest()
        idempotency = hashlib.sha256(canonical_json(identity).encode("utf-8")).hexdigest()
        return ResolvedToolCall(
            call_id=new_id("call"),
            proposal_id=proposal.proposal_id,
            proposal_hash=proposal.proposal_hash,
            tool_name=definition.ref.name,
            tool_version=definition.ref.version,
            source=proposal.source,
            client_ids=client_ids,
            targets=targets,
            periods=periods,
            arguments=arguments,
            approval_fingerprint=fingerprint,
            idempotency_key=idempotency,
            handler_name=definition.handler_name,
            execution_mode=definition.execution_mode,
        )


def _canonicalize_return_artifacts(
    arguments: dict[str, Any], *, allowed_keys: tuple[str, ...], label: str
) -> tuple[str, ...]:
    resolved, unknown = canonical_return_artifact_keys(
        arguments.get("artifacts", ()), allowed_keys=allowed_keys
    )
    if unknown:
        requested = str(unknown[0])[:ARTIFACT_ECHO_LIMIT]
        message = f"Unknown {label} artifact '{requested}'. Allowed values: {', '.join(allowed_keys)}."
        suggestion = suggest_return_artifact(requested, allowed_keys=allowed_keys)
        if suggestion:
            message += f" Did you mean '{suggestion}'?"
        raise ToolResolutionError(message[:VALIDATION_MESSAGE_LIMIT])
    arguments["artifacts"] = resolved
    return resolved


def _flat_return_periods(value: ReturnArtifactsInput | ListReturnsInput) -> tuple[str, ...]:
    if value.period:
        return (value.period,)
    if value.periods:
        return tuple(sorted(set(value.periods), key=lambda item: (int(item[2:]), int(item[:2]))))
    start_year, start_month = int(value.from_period[2:]), int(value.from_period[:2])
    end_year, end_month = int(value.to_period[2:]), int(value.to_period[:2])
    start_index = start_year * 12 + start_month
    end_index = end_year * 12 + end_month
    if start_index > end_index:
        raise ToolResolutionError("from_period must not be after to_period.", code="invalid_period")
    result: list[str] = []
    for index in range(start_index, end_index + 1):
        year, month = divmod(index, 12)
        if month == 0:
            year -= 1
            month = 12
        result.append(f"{month:02d}{year:04d}")
    return tuple(result)


def _validation_message(model: Any, exc: ValidationError) -> str:
    """Return one short, input-free validation message for agents."""
    custom = getattr(model, "validation_message", None)
    if custom is not None:
        message = custom(exc)
    else:
        issue = exc.errors(include_input=False, include_context=False, include_url=False)[0]
        location = ".".join(map(str, issue["loc"]))
        message = f"{location}: {issue['msg']}." if location else str(issue["msg"]).removeprefix("Value error, ")
    return message[:VALIDATION_MESSAGE_LIMIT]


def _validate_flat(model: Any, arguments: dict[str, Any]) -> Any:
    try:
        return model.model_validate(arguments)
    except ValidationError as exc:
        raise ToolResolutionError(_validation_message(model, exc), code="schema_validation") from exc


def _uses_flat_return_arguments(arguments: dict[str, Any]) -> bool:
    return isinstance(arguments.get("target"), str)
