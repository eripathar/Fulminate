"""Shared mode grants for remote development and the scoped remote gateway."""
from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path
from Application.sidecar.access_providers.types import VerifiedRequester

FULL_DEVELOPMENT = "full-development"
SCOPED_REMOTE = "scoped-remote"
VALID_MODES = frozenset({FULL_DEVELOPMENT, SCOPED_REMOTE})
POLICY_FILENAME = "remote_access_policy.json"


@dataclass(frozen=True)
class PolicyDecision:
    allowed: bool
    reason: str


class RemoteAccessPolicy:
    """Loads a host-local grant file and supports the legacy scoped owner only."""

    def __init__(self, app_root: Path, *, legacy_scoped_identity: str = "",
                 policy_path: Path | None = None) -> None:
        self.policy_path = (policy_path or (Path(app_root) / POLICY_FILENAME)).resolve()
        self.legacy_scoped_identity = _normalize_identity(legacy_scoped_identity)

    def authorize(self, requester: VerifiedRequester | None, mode: str) -> PolicyDecision:
        if mode not in VALID_MODES:
            return PolicyDecision(False, "unsupported_mode")
        if requester is None or not requester.provider or not requester.identity:
            return PolicyDecision(False, "identity_required")
        try:
            grants = self._load_grants()
        except (OSError, ValueError, TypeError, json.JSONDecodeError):
            return PolicyDecision(False, "policy_unavailable")
        identity = _normalize_identity(requester.identity)
        if not identity:
            return PolicyDecision(False, "identity_required")
        if mode == SCOPED_REMOTE and not self.policy_path.exists() and identity == self.legacy_scoped_identity:
            return PolicyDecision(True, "legacy_scoped_owner")
        if mode in grants.get((requester.provider, identity), frozenset()):
            return PolicyDecision(True, "granted")
        return PolicyDecision(False, "grant_required")

    def _load_grants(self) -> dict[tuple[str, str], frozenset[str]]:
        if not self.policy_path.exists():
            return {}
        raw = json.loads(self.policy_path.read_text(encoding="utf-8"))
        if not isinstance(raw, dict) or raw.get("version") != 1 or not isinstance(raw.get("users"), list):
            raise ValueError("Invalid access policy format.")
        grants: dict[tuple[str, str], frozenset[str]] = {}
        for entry in raw["users"]:
            if not isinstance(entry, dict):
                raise ValueError("Invalid access policy entry.")
            provider = str(entry.get("provider", "")).strip().casefold()
            identity = _normalize_identity(entry.get("identity", ""))
            modes = entry.get("grants")
            if not provider or not identity or not isinstance(modes, list):
                raise ValueError("Invalid access policy entry.")
            normalized_modes = frozenset(str(mode).strip() for mode in modes)
            if not normalized_modes.issubset(VALID_MODES):
                raise ValueError("Invalid access policy grant.")
            key = (provider, identity)
            if key in grants:
                raise ValueError("Duplicate access policy identity.")
            grants[key] = normalized_modes
        return grants

    def validate_single_scoped_identity(self, identity: str) -> None:
        """Reject conflicting host policy without rewriting grants for other modes."""
        identity = _normalize_identity(identity)
        try:
            grants = self._load_grants()
            if not self.policy_path.exists() and identity == self.legacy_scoped_identity:
                return
            scoped = {key for key, modes in grants.items() if SCOPED_REMOTE in modes}
            if scoped == {("tailscale", identity)}:
                return
        except (OSError, ValueError, TypeError):
            pass
        raise ValueError("The local access policy conflicts with the permitted Tailscale login. Review it on this PC before enabling Remote Access.")


def _normalize_identity(value: object) -> str:
    identity = str(value or "").strip().casefold()
    if not identity or any(ord(char) < 33 for char in identity):
        return ""
    return identity
