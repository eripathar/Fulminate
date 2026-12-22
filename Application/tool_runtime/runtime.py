from __future__ import annotations

from Application.storage_paths import app_data_root
from Application.sidecar.config import resolve_default_download_dir

import asyncio
import sqlite3
import uuid
from datetime import timedelta
from datetime import datetime, timezone
from pathlib import Path
from loguru import logger

from Application.tool_runtime.client_directory import ClientDirectory
from Application.credentials.service import CredentialService
from Application.tool_runtime.approval_policy import (
    create_approval_snapshot,
    decide_approval,
    normalize_approval_mode,
    snapshot_is_current,
)
from Application.tool_runtime.contracts import (
    DispatchReceipt,
    ResolvedToolCall,
    SubmissionAuthority,
    ToolCallProposal,
    new_id,
    utc_now,
)
from Application.tool_runtime.approval_reviews import (
    approval_fingerprint,
    build_approval_review,
    execution_signature,
    review_signature,
)
from Application.tool_runtime.artifact_registry import ToolArtifactRegistry
from Application.tool_runtime.definitions import effective_mcp_permission
from Application.tool_runtime.dispatcher import InProcessDispatcher
from Application.tool_runtime.dispatch_store import DurableDispatchStore
from Application.tool_runtime.handlers import ToolHandlers
from Application.tool_runtime.registry import ToolRegistry, get_tool_registry
from Application.tool_runtime.resolver import ToolCallResolver, ToolResolutionError
from Application.tool_runtime.public_contracts import (
    ApprovalReviewV1,
    TaskPublicResultV1,
)
from Application.tool_runtime.sqlite_store import ToolRuntimeStore
from Application.tool_runtime.runtime_approval import ToolRuntimeApprovalMixin
from Application.tool_runtime.processing_tool_handlers import PROCESSING_START_TOOLS
from Application.tool_runtime.permission_store import MCP_POLICY_KEY
from Application.tool_runtime.principal_access import (
    may_reuse_task, require_resolved_access, scrub_candidates, submission_access,
)

MAX_PENDING_MCP_WRITES = 5
MCP_SCOPED_TOOLS = frozenset({"list_returns", "fetch_returns"})
MCP_REQUIRED_ACCESS_LEVELS = {
    "list_notices": "read_notices",
    "fetch_notices": "read_sync_notices",
    "fetch_appeals": "read_sync_notices",
    "fetch_drc03s": "read_sync_notices",
}


def _receipt_status(task_status: str) -> str:
    return task_status if task_status in {"working", "input_required", "completed", "failed", "cancelled"} else "working"


class ToolRuntime(ToolRuntimeApprovalMixin):
    def __init__(
        self,
        *,
        app_root: Path,
        available_modules: tuple[str, ...] = (),
        registry: ToolRegistry | None = None,
        credential_service: CredentialService | None = None,
        mcp_principal_id: str = "",
    ) -> None:
        self.registry = registry or get_tool_registry()
        self.clients = ClientDirectory(service=credential_service)
        self.store = ToolRuntimeStore(app_data_root(app_root) / "tool_runtime.sqlite3")
        self.resolver = ToolCallResolver(
            self.registry,
            self.clients,
            available_modules=available_modules,
        )
        self.handlers = ToolHandlers(self.clients, self.store, app_root=app_root)
        self.handlers.cancel_mcp_task = self.cancel_mcp
        self.artifacts = ToolArtifactRegistry(
            self.store, self.clients, resolve_default_download_dir(app_root), app_root=app_root
        )
        self.handlers.bind_artifact_registry(self.artifacts)
        self._mcp_principal_id = mcp_principal_id
        self.dispatch_store = DurableDispatchStore(
            self.store, self.registry, self.clients, mcp_principal_id=mcp_principal_id,
        )
        self.dispatcher = InProcessDispatcher(
            self.store, self.handlers, self.dispatch_store, self.artifacts
        )
        self._mcp_submission_lock = asyncio.Lock()
        self._mcp_request_locks = tuple(asyncio.Lock() for _ in range(32))
        self._mcp_access_session_id = uuid.uuid4().hex
        self.handlers.bind_dispatcher(self.dispatcher)
        from Application.tool_runtime.schedule_service import ScheduleService
        self.schedules = ScheduleService(self)
        self.dispatch_store.schedule_dispatch_allowed = lambda: self.schedules.execution_available
        self.handlers.bind_schedule_service(self.schedules)
        from Application.tool_runtime.process_manager import WorkflowProcessManager
        self.workflows = WorkflowProcessManager(self)
        if "local-ai" in self.resolver.available_modules:
            from Application.local_ai.service import LocalAIService
            self.local_ai = LocalAIService(self)
            self.handlers.bind_local_ai_service(self.local_ai)
        else:
            self.local_ai = None
        self._closed_resources: set[str] = set()
        self.cleanup_complete = False

    async def initialize(self, *, before_workers=None) -> None:
        try:
            await self.store.initialize()
            if before_workers is not None:
                before_workers()
            await self.store.prune_history()
            await self.artifacts.initialize()
            await self.store.expire_stale_tasks()
            await self.dispatcher.start()
            await self.schedules.initialize()
        except BaseException:
            await self.close()
            raise

    async def close(self) -> bool:
        async def close_resource(name, operation) -> bool:
            if name in self._closed_resources:
                return True
            try:
                await operation()
            except (Exception, asyncio.CancelledError) as exc:
                logger.warning("Tool runtime {} cleanup failed: {}", name, type(exc).__name__)
                return False
            self._closed_resources.add(name)
            return True

        schedules_stopped = await close_resource("schedules", self.schedules.close)
        dispatcher_stopped = await close_resource("dispatcher", self.dispatcher.shutdown)
        if not schedules_stopped or not dispatcher_stopped:
            logger.warning("Tool runtime worker dependencies retained because shutdown is incomplete.")
            return False
        artifacts_closed = await close_resource("artifacts", self.artifacts.close)
        store_closed = await close_resource("database", self.store.close)
        self.cleanup_complete = artifacts_closed and store_closed
        return self.cleanup_complete

    async def public_result(self, record) -> TaskPublicResultV1:
        approval = await self.store.get_latest_approval(record.task_id)
        review_data = (approval or {}).get("payload", {}).get("review")
        review = ApprovalReviewV1.model_validate(review_data) if review_data else None
        artifacts = (
            () if str(record.tool_ref).startswith("list_returns@")
            else await self.artifacts.descriptors(record.task_id, review)
        )
        items = await self.dispatcher.items.list(record.task_id)
        public = TaskPublicResultV1.from_record(record, review, artifacts, items)
        if str(record.tool_ref).startswith("list_returns@") and not await self.artifacts.has_session_artifacts(record.task_id):
            public = public.model_copy(update={"safe_summary": _without_resource_uris(public.safe_summary)})
        return public

    async def submit(
        self,
        proposal: ToolCallProposal,
        *,
        authority: SubmissionAuthority | None = None,
    ) -> DispatchReceipt:
        if proposal.source == "mcp" and proposal.source_request_id:
            if proposal.source_request_id.startswith("mcp_cli_") and proposal.tool_name not in PROCESSING_START_TOOLS:
                return DispatchReceipt(task_id="", status="cancelled", message="CLI request IDs are supported for Reco and Conso starts.")
            # Serialize retries through the existing persisted request lookup and creation.
            index = hash(proposal.source_request_id) % len(self._mcp_request_locks)
            async with self._mcp_request_locks[index]:
                return await self._submit(proposal, authority=authority)
        return await self._submit(proposal, authority=authority)

    async def _submit(self, proposal: ToolCallProposal, *, authority) -> DispatchReceipt:
        authority = authority or SubmissionAuthority(source=proposal.source)
        if authority.source != proposal.source:
            return DispatchReceipt(
                task_id="",
                status="cancelled",
                message="Submission source does not match the owning route.",
            )
        if authority.principal_id == MCP_POLICY_KEY:
            return DispatchReceipt(task_id="", status="cancelled", message="Submission authority is invalid.")
        if proposal.source == "mcp":
            definition = self.registry.resolve(proposal.tool_name, proposal.tool_version)
            if definition is not None:
                name = definition.ref.name
                permissions = await self.store.tool_permissions(MCP_POLICY_KEY)
                if effective_mcp_permission(name, permissions.get(name)) == "off":
                    return DispatchReceipt(task_id="", status="cancelled", message="Access Denied: Please allow this tool in MCP Settings")
        if authority.source == "schedule" and not self.schedules.execution_available:
            return DispatchReceipt(task_id="", status="cancelled",
                                   message=self.schedules.availability_message)
        access = await submission_access(authority.principal_id, self.clients)
        if proposal.source_request_id:
            prior = await self.store.find_task_by_source_request(
                proposal.source_request_id, source=proposal.source
            )
            if prior is not None:
                if (proposal.source == "mcp" and prior.principal_id != authority.principal_id) or not await may_reuse_task(access, prior, self.store):
                    return DispatchReceipt(task_id="", status="cancelled", message="This request identifier is unavailable. Use a new request identifier.")
                matches = await self.store.source_request_matches(
                    proposal.source_request_id,
                    source=proposal.source,
                    tool_ref=proposal.tool_ref,
                    arguments=dict(proposal.arguments),
                )
                if not matches:
                    return DispatchReceipt(
                        task_id="" if proposal.source == "mcp" else prior.task_id,
                        status="cancelled",
                        message="This request identifier was already used for different inputs.",
                    )
                return DispatchReceipt(
                    task_id=prior.task_id,
                    status=_receipt_status(prior.status),
                    message="Matching tool call already exists.",
                    approval_status=prior.approval_status,
                )
        try:
            resolved = await self.resolver.resolve(proposal)
        except ToolResolutionError as exc:
            if exc.audit_reason == "forbidden_identifier_shape":
                await self._record_rejected_notice_target(proposal, authority)
            await scrub_candidates(access, exc, self.clients)
            raise
        require_resolved_access(access, resolved)
        duplicate = await self.store.find_task_by_idempotency(resolved.idempotency_key)
        if duplicate is not None:
            if (proposal.source == "mcp" and duplicate.principal_id != authority.principal_id) or not await may_reuse_task(access, duplicate, self.store):
                return DispatchReceipt(task_id="", status="cancelled", message="A matching portal operation is already pending. Try again later.")
            if proposal.source == "mcp" and proposal.source_request_id.startswith("mcp_cli_"):
                return DispatchReceipt(task_id="", status="cancelled", message="A matching task is already active. This request ID was not registered. Check recent tasks.")
            return DispatchReceipt(
                task_id=duplicate.task_id,
                status=_receipt_status(duplicate.status),
                message="Matching tool call already exists.",
                approval_status=duplicate.approval_status,
            )
        definition = self.registry.resolve(resolved.tool_name, resolved.tool_version)
        if definition is None:
            return DispatchReceipt(task_id="", status="cancelled", message="Tool definition was not found.")
        mode = normalize_approval_mode(authority.approval_mode)
        decision = decide_approval(
            definition,
            mode=mode,
            source=authority.source,
            schedule_grant=authority.schedule_grant,
            standing_schedule_grant=authority.standing_schedule_grant,
        )
        if resolved.source == "mcp":
            overrides = await self.store.tool_permissions(MCP_POLICY_KEY)
            permission = effective_mcp_permission(resolved.tool_name, overrides.get(resolved.tool_name))
            if permission == "off":
                return DispatchReceipt(
                    task_id="", status="cancelled",
                    message="Access Denied: Please allow this tool in MCP Settings",
                )
            decision = "require_approval" if permission == "ask" else "execute"
        snapshot = create_approval_snapshot(
            definition,
            mode=mode,
            decision=decision,
            model_profile=authority.model_profile,
        )
        if decision == "deny":
            return DispatchReceipt(task_id="", status="cancelled", message="Tool policy denied this call.")
        needs_approval = decision == "require_approval"
        review = (
            await build_approval_review(
                self.clients,
                resolved,
                definition,
                expires_at=authority.approval_expires_at,
                requester_label=authority.caller_label if resolved.source == "mcp" else "",
            )
            if needs_approval
            else None
        )
        if review is not None:
            resolved = resolved.model_copy(
                update={"approval_fingerprint": approval_fingerprint(resolved, review)}
            )
        initial_status = "working"
        approval_status = "pending" if needs_approval else "not_required"
        async def create_task():
            await self.store.save_proposal(proposal, resolved.call_id)
            return await self.store.create_task(
                    call_id=resolved.call_id,
                    tool_ref=resolved.tool_ref,
                    source=resolved.source,
                    caller_label=authority.caller_label if resolved.source == "mcp" else "",
                    principal_id=authority.principal_id,
                    status=initial_status,
                    status_message=(
                        "Awaiting approval in Fulminate." if needs_approval else "Queued for execution."
                    ),
                    approval_status=approval_status,
                    idempotency_key=resolved.idempotency_key,
                    approval_snapshot=snapshot,
                    resolved_call=resolved,
                )

        try:
            if resolved.source == "mcp" and definition.effect == "write" and needs_approval:
                async with self._mcp_submission_lock:
                    pending = await self.store.owner_call(
                        lambda conn: int(conn.execute(
                            "SELECT COUNT(*) FROM tasks WHERE source='mcp' "
                            "AND status='working' AND approval_status='pending'"
                        ).fetchone()[0])
                    )
                    if pending >= MAX_PENDING_MCP_WRITES:
                        raise ToolResolutionError(
                            "Review or reject existing MCP requests before preparing another.",
                            code="pending_mcp_limit",
                        )
                    task = await create_task()
            else:
                task = await create_task()
        except sqlite3.IntegrityError:
            duplicate = await self.store.find_task_by_idempotency(resolved.idempotency_key)
            if duplicate is None:
                raise
            if (resolved.source == "mcp" and duplicate.principal_id != authority.principal_id) or not await may_reuse_task(access, duplicate, self.store):
                return DispatchReceipt(task_id="", status="cancelled", message="A matching portal operation is already pending. Try again later.")
            if proposal.source == "mcp" and proposal.source_request_id.startswith("mcp_cli_"):
                return DispatchReceipt(task_id="", status="cancelled", message="A matching task is already active. This request ID was not registered. Check recent tasks.")
            return DispatchReceipt(
                task_id=duplicate.task_id,
                status=_receipt_status(duplicate.status),
                message="Matching tool call already exists.",
                approval_status=duplicate.approval_status,
            )
        await self.store.add_task_targets(task.task_id, resolved.targets, initial_status)
        if authority.standing_schedule_grant and not needs_approval:
            approved_at = utc_now()
            deadline = authority.approval_expires_at or approved_at
            await self.store.owner_call(lambda conn: conn.execute(
                "UPDATE tasks SET approved_at=?, execution_deadline=?, last_updated_at=? WHERE task_id=?",
                (approved_at, deadline, approved_at, task.task_id),
            ))
        if needs_approval:
            await self.store.create_approval(
                task_id=task.task_id,
                fingerprint=resolved.approval_fingerprint,
                payload={
                    "proposal": proposal.model_dump(mode="json"),
                    "resolved": resolved.model_dump(mode="json"),
                    "review": review.model_dump(mode="json"),
                },
                expires_at=review.expires_at,
            )
            return DispatchReceipt(
                task_id=task.task_id,
                status="working",
                message="Awaiting approval in Fulminate.",
                approval_status="pending",
            )
        return await self.dispatcher.submit(task.task_id, resolved)


def _without_resource_uris(value):
    if isinstance(value, dict):
        return {key: _without_resource_uris(item) for key, item in value.items() if key != "uri"}
    if isinstance(value, list):
        return [_without_resource_uris(item) for item in value]
    return value
