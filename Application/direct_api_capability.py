from __future__ import annotations

from Application.modules.registry import has_module, reset_module_registry


def is_direct_api_available() -> bool:
    """Compatibility wrapper for callers not yet migrated to module terminology."""

    return has_module("download-api")


def _reset_direct_api_capability_cache() -> None:
    """Test helper for simulated package add/remove checks."""

    reset_module_registry()
