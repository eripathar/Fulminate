from __future__ import annotations

from fastapi import APIRouter, Request

from Application.modules.registry import get_module_registry


router = APIRouter(tags=["system"])


@router.get("/api/modules")
def list_optional_modules(request: Request) -> dict[str, object]:
    """Return non-sensitive, startup-resolved local product configuration."""

    registry = getattr(request.app.state, "module_registry", None) or get_module_registry()
    return registry.api_response()
