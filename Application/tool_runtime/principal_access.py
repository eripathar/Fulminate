"""Human principals for Tool Runtime work.

UI submissions and scheduled runs carry ``user:<id>``. MCP, PowerToys and
internal callers keep their existing caller-token checks; per-person MCP
permissions are a later feature (L10).
"""
from __future__ import annotations

import asyncio
from collections.abc import Iterable
from dataclasses import dataclass
from types import SimpleNamespace

from loguru import logger

from Application.tool_runtime.resolver import ToolResolutionError

USER_PRINCIPAL_PREFIX = "user:"
# L7: the same Admin-only writes need an Admin on every path.
ADMIN_ONLY_TOOLS = frozenset({"set_client_segments", "set_model_profile"})
CLIENT_ACCESS_DENIED = "You do not have access to this client."
ADMIN_REQUIRED = "Administrator access required."
ACCOUNT_INACTIVE = "Your account no longer has access."


class ClientAccessDenied(ToolResolutionError):
    def __init__(self, message: str = CLIENT_ACCESS_DENIED) -> None:
        super().__init__(message, code="client_access_denied")


def human_principal(user_id: str) -> str:
    value = str(user_id or "").strip()
    return f"{USER_PRINCIPAL_PREFIX}{value}" if value else ""


def principal_user_id(principal_id: str) -> str:
    value = str(principal_id or "")
    return value[len(USER_PRINCIPAL_PREFIX):] if value.startswith(USER_PRINCIPAL_PREFIX) else ""


@dataclass(frozen=True)
class PrincipalAccess:
    user_id: str
    is_admin: bool
    active: bool
    client_ids: frozenset[str] = frozenset()

    def allows(self, client_ids: Iterable[str]) -> bool:
        # Admins may touch every client in the firm's instance (L1).
        return self.active and (self.is_admin or set(client_ids) <= self.client_ids)

    def owns(self, principal_id: str) -> bool:
        """L4: only the starter or an Admin."""
        return self.active and (self.is_admin or principal_user_id(principal_id) == self.user_id)

    @property
    def granted(self) -> frozenset[str] | None:
        """Client IDs to filter listings by; None means every client (Admin)."""
        return None if self.is_admin else (self.client_ids if self.active else frozenset())


def access_for_user(user, client_ids: frozenset[str]) -> PrincipalAccess:
    """Build access for an already authenticated session user."""
    is_admin = str(getattr(user, "role", "") or "").strip().casefold() == "admin"
    return PrincipalAccess(str(getattr(user, "user_id", "") or ""), is_admin, True,
                           frozenset() if is_admin else frozenset(client_ids))


def load_principal_access(principal_id: str, clients=None) -> PrincipalAccess | None:
    """Read the current role, account state and grants; None for machine callers."""
    user_id = principal_user_id(principal_id)
    if not user_id:
        return None
    from Application.security.authentication.models import AppUser
    from Application.security.authorization.service import AuthorizationService

    if clients is not None:
        database = clients.service.database
    else:
        from Application.credentials.service import get_credential_service
        database = get_credential_service().database
    with database.session_factory() as session:
        user = session.get(AppUser, user_id)
        role = str(user.role) if user is not None else ""
        active = user is not None and bool(user.enabled)
    if not active:
        return PrincipalAccess(user_id, False, False)
    if role == "admin":
        return PrincipalAccess(user_id, True, True)
    identity = SimpleNamespace(user_id=user_id, role=role)
    return PrincipalAccess(user_id, False, True, AuthorizationService(database).access_for(identity).client_ids)


def log_admin_step_in(access: PrincipalAccess, owner_principal: str) -> None:
    owner = principal_user_id(owner_principal)
    if access.is_admin and owner and owner != access.user_id:
        logger.info("Admin {} accessed work started by user {}.", access.user_id, owner)


def principal_may_run(source: str, principal_id: str, tool_name: str,
                      client_ids: Iterable[str], clients=None) -> bool:
    """Step-boundary check before a queued Task is claimed for execution."""
    # By design: revocation applies at step boundaries (L5). The step already
    # running finishes; every later run, retry or approved step needs the
    # starter's current active account, role and client grants.
    access = load_principal_access(principal_id, clients)
    if access is None:
        # L16: scheduled work runs only for a recorded owner.
        return source != "schedule" and tool_name not in ADMIN_ONLY_TOOLS
    if tool_name in ADMIN_ONLY_TOOLS and not access.is_admin:
        return False
    return access.allows(client_ids)


async def submission_access(principal_id: str, clients) -> PrincipalAccess | None:
    access = await asyncio.to_thread(load_principal_access, principal_id, clients)
    if access is not None and not access.active:
        raise ClientAccessDenied(ACCOUNT_INACTIVE)
    return access


def require_resolved_access(access: PrincipalAccess | None, resolved) -> None:
    """F3/F6: every resolved client must be granted; Admin-only tools need an Admin."""
    if resolved.tool_name in ADMIN_ONLY_TOOLS and not (access is not None and access.is_admin):
        raise ClientAccessDenied(ADMIN_REQUIRED)
    if access is not None and not access.allows(resolved.client_ids):
        raise ClientAccessDenied()


async def may_reuse_task(access: PrincipalAccess | None, record, store) -> bool:
    """F2: hand an existing Task back only to its starter or an Admin with current grants."""
    if access is None:
        return True
    if not access.owns(record.principal_id):
        return False
    targets = await store.list_task_targets(record.task_id)
    if not access.allows(str(target.get("client_id") or "") for target in targets):
        raise ClientAccessDenied()
    log_admin_step_in(access, record.principal_id)
    return True


async def scrub_candidates(access: PrincipalAccess | None, exc: ToolResolutionError, clients) -> None:
    """Keep clarification choices to clients this person may already see."""
    if access is None or access.is_admin or not exc.candidates:
        return
    names = {client.name or client.username for client in await clients.all()
             if client.client_id in access.client_ids}
    exc.candidates = tuple(
        item for item in exc.candidates
        if str(item.get("display_name", "")).startswith("segment:")
        or str(item.get("display_name", "")).removeprefix("client:") in names
    )
