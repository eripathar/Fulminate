from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class VerifiedRequester:
    """Provider-neutral identity established before shared access policy runs."""

    provider: str
    identity: str
