from __future__ import annotations

import importlib.util
from pathlib import Path
from typing import Any

_REQUIRED_PATHS = (
    "mcp_server/launcher.py",
    "mcp_server/locator.py",
    "mcp_server/sidecar_client.py",
    "mcp_server/stdio.py",
    "sidecar/routes/mcp_tools.py",
    "sidecar/routes/mcp_purchase_inputs.py",
)


def verify_installation() -> None:
    if importlib.util.find_spec("mcp") is None:
        raise ModuleNotFoundError("Missing MCP SDK dependency.")
    root = Path(__file__).resolve().parents[1]
    missing = [path for path in _REQUIRED_PATHS if not (root / path).is_file()]
    if missing:
        raise ModuleNotFoundError(f"Missing MCP Server implementation: {', '.join(missing)}")


def load_routers() -> tuple[Any, ...]:
    from Application.sidecar.routes.mcp_tools import router
    from Application.sidecar.routes.mcp_purchase_inputs import router as purchase_inputs
    return (router, purchase_inputs)


def load_activity_sources() -> tuple[object, ...]:
    return ()
