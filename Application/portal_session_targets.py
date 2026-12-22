from __future__ import annotations

from Application.resource_coordination import ResourceKey

_TARGETS: dict[str, ResourceKey] = {}


def bind_portal_session(session_id: str, login_id: str, portal_type: str) -> None:
    session = str(session_id or "").strip()
    if session:
        _TARGETS[session] = ResourceKey.portal(login_id, portal_type)


def get_portal_session_target(session_id: str) -> ResourceKey | None:
    return _TARGETS.get(str(session_id or "").strip())


def release_portal_session_target(session_id: str) -> None:
    _TARGETS.pop(str(session_id or "").strip(), None)
