"""Resolve and enforce a user's current client grants.

Segment grants intentionally follow current segment membership, so adding or
removing a client from a granted segment changes the next authorization check.
"""
from __future__ import annotations

from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from typing import Protocol

from fastapi import HTTPException
from sqlalchemy import select

from Application.credentials.database import Client, ClientDatabase, ClientSegment, Segment
from Application.security.authentication.models import UserClientGrant, UserSegmentGrant


class UserLike(Protocol):
    user_id: str
    role: str


@dataclass(frozen=True)
class ClientAccess:
    """A resolved client scope for one authenticated user."""

    user_id: str
    role: str
    client_ids: frozenset[str]

    def allows(self, client_id: str) -> bool:
        return client_id in self.client_ids


class AuthorizationService:
    """Read current grants from the existing client database."""

    def __init__(self, database: ClientDatabase) -> None:
        self.database = database

    def access_for(self, user: UserLike) -> ClientAccess:
        user_id = str(getattr(user, "user_id", "") or "").strip()
        role = str(getattr(user, "role", "") or "").strip().casefold()
        if not user_id or role not in {"admin", "user"}:
            return ClientAccess(user_id, role, frozenset())

        with self.database.session_factory() as session:
            if role == "admin":
                ids = session.scalars(select(Client.client_id)).all()
                return ClientAccess(user_id, role, frozenset(map(str, ids)))

            direct_ids = select(UserClientGrant.client_id).where(UserClientGrant.user_id == user_id)
            segment_ids = select(UserSegmentGrant.segment_id).where(UserSegmentGrant.user_id == user_id)
            segment_client_ids = (
                select(ClientSegment.client_id)
                .join(Segment, Segment.segment_id == ClientSegment.segment_id)
                .where(
                    ClientSegment.segment_id.in_(segment_ids),
                    Segment.status == "active",
                )
            )
            ids = session.scalars(
                select(Client.client_id)
                .where(
                    Client.status == "active",
                    Client.client_id.in_(direct_ids.union(segment_client_ids)),
                )
            ).all()
        return ClientAccess(user_id, role, frozenset(map(str, ids)))

    def allows_client(self, user: UserLike, client_id: str) -> bool:
        target = str(client_id or "").strip()
        if not target:
            return False
        return self.access_for(user).allows(target)

    def require_client(self, user: UserLike, client_id: str) -> None:
        if not self.allows_client(user, client_id):
            raise HTTPException(status_code=403, detail="You do not have access to this client.")

    def filter_clients(self, user: UserLike, clients: Iterable[Mapping[str, object]]) -> list[Mapping[str, object]]:
        access = self.access_for(user)
        return [
            client for client in clients
            if str(client.get("client_id", "") or "") in access.client_ids
        ]


def effective_client_ids(user: UserLike, database: ClientDatabase | None = None) -> frozenset[str]:
    """Return client IDs accessible through direct or live segment grants."""
    if database is None:
        from Application.credentials.service import get_credential_service

        database = get_credential_service().database
    return AuthorizationService(database).access_for(user).client_ids


def require_client_access(
    user: UserLike,
    client_id: str,
    database: ClientDatabase | None = None,
) -> None:
    """Raise 403 unless this signed-in user may access the requested client."""
    if database is None:
        from Application.credentials.service import get_credential_service

        database = get_credential_service().database
    AuthorizationService(database).require_client(user, client_id)


def filter_clients(
    user: UserLike,
    clients: Iterable[Mapping[str, object]],
    database: ClientDatabase | None = None,
) -> list[Mapping[str, object]]:
    """Filter client records before they are decorated or returned."""
    if database is None:
        from Application.credentials.service import get_credential_service

        database = get_credential_service().database
    return AuthorizationService(database).filter_clients(user, clients)
