from __future__ import annotations

from datetime import datetime, timedelta, timezone

from Application.tool_runtime.approval_policy import snapshot_is_current
from Application.tool_runtime.approval_reviews import approval_fingerprint, build_approval_review, execution_signature, review_signature
from Application.tool_runtime.contracts import DispatchReceipt, ResolvedToolCall, SubmissionAuthority, ToolCallProposal, new_id
from Application.tool_runtime.definitions import effective_mcp_permission
from Application.tool_runtime.permission_store import MCP_POLICY_KEY, STALE_MCP_WORK_MESSAGE
from Application.tool_runtime.public_contracts import ApprovalReviewV1
from Application.tool_runtime.resolver import ToolResolutionError

MCP_SCOPED_TOOLS = frozenset({"list_returns", "fetch_returns"})
MCP_REQUIRED_ACCESS_LEVELS = {
    "list_notices": "read_notices",
    "fetch_notices": "read_sync_notices",
    "fetch_appeals": "read_sync_notices",
    "fetch_drc03s": "read_sync_notices",
}

def _receipt_status(task_status: str) -> str:
    return task_status if task_status in {"working", "input_required", "completed", "failed", "cancelled"} else "working"

class ToolRuntimeApprovalMixin:
    async def _record_rejected_notice_target(
        self, proposal: ToolCallProposal, authority: SubmissionAuthority,
    ) -> None:
        call_id = new_id("call")
        await self.store.save_proposal(proposal, call_id)
        task = await self.store.create_task(
            call_id=call_id,
            tool_ref=proposal.tool_ref,
            source=proposal.source,
            caller_label=authority.caller_label,
            principal_id=authority.principal_id,
            status="cancelled",
            status_message="Client target could not be resolved.",
            approval_status="rejected",
        )
        await self.store.update_task(
            task.task_id,
            status="cancelled",
            status_message="Client target could not be resolved.",
            approval_status="rejected",
            result={"audit_reason": "forbidden_identifier_shape"},
        )

    async def approve(self, task_id: str, mcp_access: dict | None = None) -> DispatchReceipt:
        approval = await self.store.get_pending_approval(task_id)
        if approval is None:
            record = await self.store.get_task(task_id)
            return DispatchReceipt(
                task_id=task_id,
                status=_receipt_status(record.status) if record else "cancelled",
                message=record.status_message if record else "Pending approval was not found.",
                approval_status=record.approval_status if record else "not_required",
            )
        if datetime.fromisoformat(approval["expires_at"]) <= datetime.now(timezone.utc):
            await self.store.resolve_approval(approval["approval_id"], "expired")
            await self.store.update_task(
                task_id, status="cancelled", status_message="Approval expired.",
                approval_status="rejected",
            )
            return DispatchReceipt(task_id=task_id, status="cancelled", message="Approval expired.", approval_status="rejected")

        proposal = ToolCallProposal.model_validate(approval["payload"]["proposal"])
        previous = ResolvedToolCall.model_validate(approval["payload"]["resolved"])
        review = ApprovalReviewV1.model_validate(approval["payload"]["review"])
        record = await self.store.get_task(task_id)
        if record is not None and record.source == "schedule" and not self.schedules.execution_available:
            return DispatchReceipt(task_id=task_id, status="input_required", approval_status="pending",
                                   message=self.schedules.availability_message)
        definition = self.registry.resolve(previous.tool_name, previous.tool_version)
        if (
            record is None
            or record.approval_snapshot is None
            or definition is None
            or not snapshot_is_current(record.approval_snapshot, definition)
        ):
            await self.store.resolve_approval(approval["approval_id"], "stale_policy")
            message = "Approval rules changed; prepare and review this action again."
            await self.store.update_task(task_id, status="failed", status_message=message, approval_status="rejected")
            return DispatchReceipt(task_id=task_id, status="failed", message=message, approval_status="rejected")
        if record.source == "mcp":
            message = ""
            if record.principal_id != self._mcp_principal_id:
                message = STALE_MCP_WORK_MESSAGE
            else:
                name = definition.ref.name
                permissions = await self.store.tool_permissions(MCP_POLICY_KEY)
                if effective_mcp_permission(name, permissions.get(name)) == "off":
                    message = "Access denied: this MCP tool is Off."
            if message:
                rejected = await self.dispatch_store.resolve_pending(task_id=task_id, approval_status="rejected", task_status="cancelled", message=message)
                if rejected:
                    return DispatchReceipt(task_id=task_id, status="cancelled", message=message, approval_status="rejected")
                current_record = await self.store.get_task(task_id)
                return DispatchReceipt(task_id=task_id, status=_receipt_status(current_record.status) if current_record else "cancelled", message=current_record.status_message if current_record else message, approval_status=current_record.approval_status if current_record else "not_required")
        try:
            current = await self.resolver.resolve(proposal)
        except ToolResolutionError as exc:
            return DispatchReceipt(task_id=task_id, status="cancelled", message=str(exc))
        candidate_review = await build_approval_review(
            self.clients, current,
            definition,
            created_at=review.created_at,
            expires_at=review.expires_at,
            requester_label=review.requester_label,
        )
        envelope_is_valid = approval["fingerprint"] == approval_fingerprint(previous, review)
        changed = (
            not envelope_is_valid
            or execution_signature(current) != execution_signature(previous)
            or review_signature(candidate_review) != review_signature(review)
        )
        if changed:
            await self.store.resolve_approval(approval["approval_id"], "stale")
            added = {target.client_id for target in current.targets} - {
                target.client_id for target in previous.targets
            }
            removed = {target.client_id for target in previous.targets} - {
                target.client_id for target in current.targets
            }
            fresh_review = await build_approval_review(
                self.clients, current, definition, requester_label=review.requester_label
            )
            current = current.model_copy(
                update={"approval_fingerprint": approval_fingerprint(current, fresh_review)}
            )
            await self.store.replace_task_targets(
                task_id, current.targets, "working"
            )
            await self.store.create_approval(
                task_id=task_id,
                fingerprint=current.approval_fingerprint,
                payload={
                    "proposal": proposal.model_dump(mode="json"),
                    "resolved": current.model_dump(mode="json"),
                    "review": fresh_review.model_dump(mode="json"),
                },
                expires_at=fresh_review.expires_at,
            )
            await self.store.update_resolved_call(task_id, current)
            message = f"Client list changed: {len(added)} added, {len(removed)} removed. Review again."
            await self.store.update_task(
                task_id, status="working", status_message=message, approval_status="pending"
            )
            return DispatchReceipt(task_id=task_id, status="working", message=message, approval_status="pending")
        if previous.source == "mcp" and (
            previous.tool_name in MCP_SCOPED_TOOLS
            or previous.tool_name in MCP_REQUIRED_ACCESS_LEVELS
        ):
            try:
                await self._apply_mcp_access_choice(previous, mcp_access or {})
            except ValueError as exc:
                return DispatchReceipt(task_id=task_id, status="working", message=str(exc), approval_status="pending")
        if previous.source == "schedule":
            blocker = await self.schedules.approval_blocker(task_id)
            if blocker:
                return DispatchReceipt(
                    task_id=task_id,
                    status="working",
                    message="An earlier occurrence of this schedule is still active. Review this batch after it finishes.",
                    approval_status="pending",
                )
        claimed = await self.dispatch_store.approve_and_enqueue(
            approval_id=approval["approval_id"],
            task_id=task_id,
            call=previous,
        )
        if not claimed:
            if previous.source == "schedule" and not self.schedules.execution_available:
                return DispatchReceipt(task_id=task_id, status="input_required", approval_status="pending",
                                       message=self.schedules.availability_message)
            record = await self.store.get_task(task_id)
            return DispatchReceipt(
                task_id=task_id,
                status=_receipt_status(record.status) if record else "cancelled",
                message=record.status_message if record else "Approval is no longer pending.",
                approval_status=record.approval_status if record else "not_required",
            )
        held = await self.dispatcher.hold_if_automated(task_id, previous)
        if held is not None:
            return held
        self.dispatcher.notify()
        return DispatchReceipt(task_id=task_id, status="working", message="Task queued.", approval_status="approved")

    async def _apply_mcp_access_choice(
        self, call: ResolvedToolCall, choice: dict,
    ) -> None:
        scope_kind = str(choice.get("scope_kind", ""))
        scope_id = str(choice.get("scope_id", ""))
        access_level = str(choice.get("access_level", ""))
        duration = str(choice.get("duration", ""))
        if scope_kind == "client":
            allowed_ids = ((await self.clients.by_id(scope_id)).client_id,)
        elif scope_kind == "segment":
            allowed_ids = tuple(item.client_id for item in await self.clients.segment_members_by_id(scope_id))
        else:
            raise ValueError("Choose a client or segment for MCP access.")
        if access_level not in {"read", "read_download", "read_notices", "read_sync_notices"}:
            raise ValueError("Choose an MCP access level.")
        if duration not in {"once", "30_minutes", "app_session"}:
            raise ValueError("Choose how long to allow MCP access.")
        required_access_level = MCP_REQUIRED_ACCESS_LEVELS.get(call.tool_name, "")
        if required_access_level and access_level != required_access_level:
            raise ValueError("Choose the access level required for this MCP tool.")
        if call.tool_name == "fetch_returns" and access_level != "read_download":
            raise ValueError("Downloading returns requires Read and download returns access.")
        if not set(call.client_ids).issubset(set(allowed_ids)):
            raise ValueError("The chosen MCP scope does not include this request.")
        if duration == "once":
            return
        expires_at = ""
        if duration == "30_minutes":
            expires_at = (datetime.now(timezone.utc) + timedelta(minutes=30)).isoformat(timespec="seconds")
        await self.store.create_mcp_access_grant(
            client_ids=allowed_ids,
            access_level=access_level,
            session_id=self._mcp_access_session_id,
            expires_at=expires_at,
        )

    async def reject(self, task_id: str) -> DispatchReceipt:
        claimed = await self.dispatch_store.resolve_pending(
            task_id=task_id,
            approval_status="rejected",
            task_status="cancelled",
            message="Tool call rejected.",
        )
        if claimed:
            return DispatchReceipt(task_id=task_id, status="cancelled", message="Tool call rejected.", approval_status="rejected")
        record = await self.store.get_task(task_id)
        return DispatchReceipt(
            task_id=task_id,
            status=_receipt_status(record.status) if record else "cancelled",
            message=record.status_message if record else "Pending approval was not found.",
            approval_status=record.approval_status if record else "not_required",
        )

    async def cancel_mcp(self, task_id: str) -> DispatchReceipt:
        claimed = await self.dispatch_store.resolve_pending(
            task_id=task_id,
            approval_status="rejected",
            task_status="cancelled",
            message="Task cancelled.",
        )
        if claimed:
            return DispatchReceipt(task_id=task_id, status="cancelled", message="Task cancelled.", approval_status="rejected")
        return await self.cancel(task_id)

    async def cancel(self, task_id: str) -> DispatchReceipt:
        cancelled = await self.dispatcher.cancel(task_id)
        if not cancelled:
            return DispatchReceipt(task_id=task_id, status="cancelled", message="Task is not active.")
        record = await self.store.get_task(task_id)
        status = _receipt_status(record.status) if record else "working"
        return DispatchReceipt(task_id=task_id, status=status, message="Cancellation requested.")
