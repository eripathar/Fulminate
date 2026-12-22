from __future__ import annotations

import hashlib
from typing import Literal

from Application.tool_runtime.contracts import ApprovalSnapshot, canonical_json, utc_now
from Application.tool_runtime.definitions import ToolDefinition

APPROVAL_POLICY_VERSION = 1

ApprovalMode = Literal["ask", "smart", "auto"]
ApprovalDecision = Literal["execute", "require_approval", "deny"]


def normalize_approval_mode(value: object) -> ApprovalMode:
    mode = str(value or "").strip().lower()
    return mode if mode in {"ask", "smart", "auto"} else "ask"


def safety_fingerprint(definition: ToolDefinition) -> str:
    value = {
        "tool_ref": str(definition.ref),
        "lifecycle": definition.lifecycle,
        "effect": definition.effect,
        "risk": definition.risk,
        "approval_policy": definition.approval_policy,
        "auto_approval_eligible": definition.auto_approval_eligible,
        "portal_type": definition.portal_type,
        "requires_portal_login": definition.requires_portal_login,
    }
    return hashlib.sha256(canonical_json(value).encode("utf-8")).hexdigest()


def decide_approval(
    definition: ToolDefinition,
    *,
    mode: ApprovalMode,
    source: str,
    schedule_grant: bool = False,
    standing_schedule_grant: bool = False,
) -> ApprovalDecision:
    if definition.lifecycle in {"blocked", "sunset"} or definition.approval_policy == "blocked":
        return "deny"
    if source == "schedule":
        if not schedule_grant:
            return "deny"
        return "execute" if standing_schedule_grant else "require_approval"
    if definition.approval_policy == "grant_required":
        return "deny"
    if definition.approval_policy == "never":
        return "execute"
    if definition.approval_policy == "always":
        return "require_approval"
    if mode == "ask":
        return "require_approval"
    if mode == "smart":
        return "require_approval" if definition.effect == "write" else "execute"
    can_auto_execute = (
        mode == "auto"
        and definition.auto_approval_eligible is True
        and definition.lifecycle in {"active", "deprecated"}
        and definition.approval_policy == "interactive_policy"
        and definition.risk in {"low", "medium"}
        and source in {"ui", "chat"}
    )
    return "execute" if can_auto_execute else "require_approval"


def create_approval_snapshot(
    definition: ToolDefinition,
    *,
    mode: ApprovalMode,
    decision: ApprovalDecision,
    model_profile: str,
) -> ApprovalSnapshot:
    return ApprovalSnapshot(
        mode=mode,
        decision=decision,
        policy_version=APPROVAL_POLICY_VERSION,
        tool_safety_fingerprint=safety_fingerprint(definition),
        model_profile=model_profile,
        created_at=utc_now(),
    )


def snapshot_is_current(snapshot: ApprovalSnapshot, definition: ToolDefinition) -> bool:
    return (
        snapshot.policy_version == APPROVAL_POLICY_VERSION
        and snapshot.tool_safety_fingerprint == safety_fingerprint(definition)
    )
