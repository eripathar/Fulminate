"""Remote connection providers. Provider-specific claims stay at this boundary."""

from Application.sidecar.access_providers.tailscale import TailscaleProvider
from Application.sidecar.access_providers.types import VerifiedRequester

__all__ = ["TailscaleProvider", "VerifiedRequester"]
