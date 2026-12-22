"""Tailscale Serve identity adapter; shared policy code does not inspect headers."""
from __future__ import annotations

from typing import Mapping

from Application.sidecar.access_providers.types import VerifiedRequester


class TailscaleProvider:
    provider_id = "tailscale"

    @staticmethod
    def from_headers(headers: Mapping[str, object]) -> VerifiedRequester | None:
        """Read a single Serve-authenticated login claim, rejecting ambiguity."""
        getlist = getattr(headers, "getlist", None)
        if callable(getlist):
            values = getlist("tailscale-user-login")
        else:
            value = headers.get("tailscale-user-login")
            values = [] if value is None else [value]
        if len(values) != 1:
            return None
        identity = str(values[0]).strip().casefold()
        if not identity or any(ord(char) < 33 for char in identity):
            return None
        return VerifiedRequester(TailscaleProvider.provider_id, identity)
