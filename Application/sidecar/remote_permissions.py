"""Short-lived, per-run permissions for a previously authorized byte transfer."""
from __future__ import annotations

import base64
import hashlib
import hmac
import json
import secrets
import time
from dataclasses import asdict, dataclass
from typing import Callable, Literal

from Application.sidecar.remote_context import OperationContext

TRANSFER_PERMISSION_HEADER = "X-Fulminate-Transfer-Permission"
PERMISSION_START_SECONDS = 5 * 60


class TransferError(ValueError):
    """Safe error text suitable for remote adapters."""


@dataclass(frozen=True)
class TransferClaim:
    version: int
    operation: Literal["upload", "download"]
    principal_id: str
    workspace_id: str
    client_id: str | None
    resource_id: str
    byte_size: int
    sha256: str
    expires_at: float


class TransferPermissions:
    def __init__(self, *, clock: Callable[[], float] = time.time) -> None:
        self._secret = secrets.token_bytes(32)
        self._clock = clock

    def issue(self, context: OperationContext, operation: Literal["upload", "download"],
              resource_id: str, byte_size: int, sha256: str = "") -> str:
        if operation not in {"upload", "download"} or not resource_id or byte_size < 0:
            raise TransferError("Invalid transfer authorization.")
        claim = TransferClaim(1, operation, *context.binding, resource_id,
                              byte_size, sha256, self._clock() + PERMISSION_START_SECONDS)
        payload = json.dumps(asdict(claim), sort_keys=True, separators=(",", ":")).encode()
        encoded = base64.urlsafe_b64encode(payload).rstrip(b"=")
        signature = hmac.new(self._secret, encoded, hashlib.sha256).hexdigest().encode()
        return (encoded + b"." + signature).decode("ascii")

    def verify(self, token: str, context: OperationContext,
               operation: Literal["upload", "download"]) -> TransferClaim:
        try:
            encoded, signature = token.encode("ascii").split(b".")
            expected = hmac.new(self._secret, encoded, hashlib.sha256).hexdigest().encode()
            if not hmac.compare_digest(expected, signature):
                raise ValueError()
            values = json.loads(base64.urlsafe_b64decode(encoded + b"=" * (-len(encoded) % 4)))
            claim = TransferClaim(**values)
            if (claim.version != 1 or claim.operation != operation
                    or (claim.principal_id, claim.workspace_id, claim.client_id) != context.binding
                    or self._clock() >= claim.expires_at):
                raise ValueError()
            return claim
        except (ValueError, TypeError, KeyError, UnicodeError) as exc:
            raise TransferError("Transfer permission is invalid or expired. Request permission again.") from exc
