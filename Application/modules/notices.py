from __future__ import annotations

from pathlib import Path
from typing import Any

from Application.modules.contracts import ActivitySource


_REQUIRED_PATHS = (
    "notices/__init__.py",
    "notices/case_types.py",
    "notices/dashboard_data.py",
    "notices/notices_downloader.py",
    "notices/notice_portal_list.py",
    "notices/notice_case_capture.py",
    "notices/notice_case_records.py",
    "notices/notice_download_actions.py",
    "notices/notice_repository.py",
    "notices/notice_json_repository.py",
    "notices/notice_sync.py",
    "notices/notice_payload.py",
    "sidecar/notice_models.py",
    "sidecar/notice_export.py",
    "sidecar/notice_paths.py",
    "sidecar/routes/notices.py",
    "sidecar/routes/notices_portal.py",
    "sidecar/routes/notices_files.py",
)


def verify_installation() -> None:
    application_root = Path(__file__).resolve().parents[1]
    missing = [name for name in _REQUIRED_PATHS if not (application_root / name).is_file()]
    if missing:
        raise ModuleNotFoundError(f"Missing Notices implementation: {', '.join(missing)}")


def load_routers() -> tuple[Any, ...]:
    from Application.sidecar.routes.notices_files import router as notices_files_router
    from Application.sidecar.routes.notices_portal import router as notices_portal_router
    from Application.sidecar.routes.notices import router as notices_router

    return notices_portal_router, notices_files_router, notices_router


def load_activity_sources() -> tuple[ActivitySource, ...]:
    from Application.sidecar.routes.notices_portal import _SYNC_JOBS

    return (ActivitySource("notice_sync", "Notice portal sync", _SYNC_JOBS),)
