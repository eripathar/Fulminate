from __future__ import annotations

import hashlib
from datetime import datetime, timedelta, timezone

from Application.tool_runtime.artifacts import get_return_artifact
from Application.tool_runtime.client_directory import ClientDirectory
from Application.tool_runtime.contracts import ResolvedToolCall, canonical_json
from Application.tool_runtime.definitions import ToolDefinition
from Application.tool_runtime.public_contracts import ApprovalReviewV1, ApprovalTargetV1

SMALL_BATCH_APPROVAL_SECONDS = 10 * 60
LARGE_BATCH_APPROVAL_SECONDS = 30 * 60


async def build_approval_review(
    clients: ClientDirectory,
    resolved: ResolvedToolCall,
    definition: ToolDefinition,
    *,
    created_at: str = "",
    expires_at: str = "",
    requester_label: str = "",
) -> ApprovalReviewV1:
    now = datetime.now(timezone.utc)
    target_count = len(resolved.targets)
    ttl = (
        LARGE_BATCH_APPROVAL_SECONDS
        if target_count > 10
        else SMALL_BATCH_APPROVAL_SECONDS
    )
    created = created_at or now.isoformat(timespec="seconds")
    expiry = expires_at or (now + timedelta(seconds=ttl)).isoformat(timespec="seconds")
    targets: list[ApprovalTargetV1] = []
    for target in resolved.targets:
        client = await clients.by_id(target.client_id)
        portal_type = target.portal_type
        identifier_type = "GSTIN" if portal_type == "GST" else ("PAN" if portal_type else "")
        targets.append(
            ApprovalTargetV1(
                client_id=client.client_id,
                client_name=client.name or "Saved client",
                portal_type=portal_type,
                identifier_type=identifier_type,
                identifier_value=target.identifier_value,
            )
        )
    artifact_labels = tuple(
        artifact.display_name
        for key in tuple(resolved.arguments.get("artifacts", ()))
        if (artifact := get_return_artifact(str(key))) is not None
    )
    return ApprovalReviewV1(
        source=resolved.source,
        requester_label=requester_label,
        tool_title=definition.title,
        tool_ref=resolved.tool_ref,
        risk="high" if definition.risk == "restricted" else definition.risk,
        created_at=created,
        expires_at=expiry,
        overwrite_policy=str(resolved.arguments.get("overwrite_policy", "")),
        periods=resolved.periods,
        artifact_labels=artifact_labels,
        targets=tuple(targets),
        target_count=target_count,
        target_resolution_note=str(resolved.arguments.get("target_resolution_note", "")),
    )


def approval_fingerprint(resolved: ResolvedToolCall, review: ApprovalReviewV1) -> str:
    saved = resolved.model_copy(update={"approval_fingerprint": ""})
    envelope = {
        "resolved": saved.model_dump(mode="json"),
        "review": review.model_dump(mode="json"),
    }
    return hashlib.sha256(canonical_json(envelope).encode("utf-8")).hexdigest()


def execution_signature(resolved: ResolvedToolCall) -> str:
    payload = resolved.model_dump(
        mode="json",
        exclude={"call_id", "created_at", "approval_fingerprint"},
    )
    return canonical_json(payload)


def review_signature(review: ApprovalReviewV1) -> str:
    return canonical_json(
        review.model_dump(mode="json", exclude={"created_at", "expires_at"})
    )
