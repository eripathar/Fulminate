from __future__ import annotations

from pathlib import Path
from typing import Any

from Application.modules.contracts import ActivitySource


_REQUIRED_PATHS = (
    "orchestrator.py",
    "downloads/request_execution.py",
    "returns/__init__.py",
    "sidecar/routes/download.py",
    "sidecar/routes/downloads.py",
    "sidecar/routes/progress.py",
)


def verify_installation() -> None:
    application_root = Path(__file__).resolve().parents[1]
    missing = [name for name in _REQUIRED_PATHS if not (application_root / name).is_file()]
    if missing:
        raise ModuleNotFoundError(f"Missing Portal Downloads implementation: {', '.join(missing)}")


def load_routers() -> tuple[Any, ...]:
    from Application.sidecar.routes.download import router as download_router
    from Application.sidecar.routes.downloads import router as downloads_router
    from Application.sidecar.routes.progress import router as progress_router

    return download_router, downloads_router, progress_router


def load_activity_sources() -> tuple[ActivitySource, ...]:
    from Application.sidecar.routes.download import _JOBS

    return (ActivitySource("download", "GST return download", _JOBS),)
