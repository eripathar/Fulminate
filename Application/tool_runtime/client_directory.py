from __future__ import annotations

import asyncio
import re
from dataclasses import dataclass
from difflib import SequenceMatcher
from pathlib import Path
from typing import Iterable

from Application.credentials.service import CredentialService, get_credential_service, normalize_segment_key

_MATCH_RE = re.compile(r"[^a-z0-9]+")


def normalize_client_match(value: object) -> str:
    return _MATCH_RE.sub("", str(value or "").strip().lower())


@dataclass(frozen=True)
class DirectoryLogin:
    login_id: str
    portal_type: str
    status: str
    identifier_value: str
    record_version: int


@dataclass(frozen=True)
class DirectoryClient:
    client_id: str
    name: str
    username: str
    gstin: str
    segments: tuple[str, ...]
    record_version: int
    gst_login_id: str
    logins: tuple[DirectoryLogin, ...]


@dataclass(frozen=True)
class ClientCandidate:
    client_id: str
    display_name: str


class ClientResolutionError(ValueError):
    def __init__(self, message: str, candidates: Iterable[ClientCandidate] = ()) -> None:
        super().__init__(message)
        self.candidates = tuple(candidates)


class ClientDirectory:
    def __init__(self, _legacy_workbook_path: Path | None = None, *, service: CredentialService | None = None) -> None:
        self._service = service
        self._load_lock = asyncio.Lock()

    @property
    def service(self) -> CredentialService:
        return self._service or get_credential_service()

    @staticmethod
    def _record(item: dict) -> DirectoryClient:
        gst = next(
            (
                login for login in item.get("logins", [])
                if login.get("portal_type") == "GST" and login.get("status") == "active"
            ),
            {},
        )
        gst_identifier = gst or next(
            (login for login in item.get("logins", []) if login.get("portal_type") == "GST"),
            {},
        )
        logins = tuple(
            DirectoryLogin(
                login_id=str(login.get("login_id", "")),
                portal_type=str(login.get("portal_type", "")),
                status=str(login.get("status", "")),
                identifier_value=str(login.get("identifier_value", "")),
                record_version=int(login.get("record_version", 1)),
            )
            for login in item.get("logins", ())
        )
        return DirectoryClient(
            client_id=str(item["client_id"]),
            name=str(item.get("name", "")),
            username=str(gst.get("username", "")),
            gstin=str(gst_identifier.get("identifier_value", "")),
            segments=tuple(str(value) for value in item.get("segments", [])),
            record_version=int(item.get("record_version", 1)),
            gst_login_id=str(gst.get("login_id", "")),
            logins=logins,
        )

    def all_sync(self) -> tuple[DirectoryClient, ...]:
        return tuple(self._record(item) for item in self.service.list_clients())

    def by_id_sync(self, client_id: str) -> DirectoryClient:
        for client in self.all_sync():
            if client.client_id == str(client_id or "").strip():
                return client
        raise ClientResolutionError("Saved client was not found.")

    async def all(self) -> tuple[DirectoryClient, ...]:
        async with self._load_lock:
            return await asyncio.to_thread(self.all_sync)

    @staticmethod
    def safe_view(client: DirectoryClient) -> dict[str, object]:
        return {
            "client_id": client.client_id,
            "name": client.name,
            "display_name": client.name or client.username,
            "segments": list(client.segments),
            "portal_availability": {"GST": bool(client.gst_login_id)},
        }

    async def by_id(self, client_id: str) -> DirectoryClient:
        for client in await self.all():
            if client.client_id == str(client_id or "").strip():
                return client
        raise ClientResolutionError("Saved client was not found.")

    @classmethod
    def _resolve_members(cls, target, clients: tuple[DirectoryClient, ...]) -> tuple[str, ...]:
        if target.kind != "selection":
            return (cls._resolve_exact(target.value, clients).client_id,)
        lookup = {client.client_id: client for client in clients}
        try:
            return tuple(lookup[str(value or "").strip()].client_id for value in target.client_ids)
        except KeyError as exc:
            raise ClientResolutionError("Saved client was not found.") from exc

    def resolve_members_sync(self, target) -> tuple[str, ...]:
        return self._resolve_members(target, self.all_sync())

    async def resolve_members(self, target) -> tuple[str, ...]:
        return self._resolve_members(target, await self.all())

    async def resolve_exact(self, value: str) -> DirectoryClient:
        return self._resolve_exact(value, await self.all())

    def resolve_exact_sync(self, value: str) -> DirectoryClient:
        return self._resolve_exact(value, self.all_sync())

    @staticmethod
    def _resolve_exact(value: str, clients: tuple[DirectoryClient, ...]) -> DirectoryClient:
        query = normalize_client_match(value)
        if not query:
            raise ClientResolutionError("A client name is required.")
        exact = [
            client
            for client in clients
            if query in {
                normalize_client_match(client.client_id),
                normalize_client_match(client.name),
                normalize_client_match(client.username),
                normalize_client_match(f"{client.name} {client.username}"),
            }
        ]
        if len(exact) == 1:
            return exact[0]
        if len(exact) > 1:
            raise ClientResolutionError(
                "More than one client has that exact name.",
                [ClientCandidate(item.client_id, item.name or item.username) for item in exact],
            )
        contained = [
            client
            for client in clients
            if query in normalize_client_match(f"{client.name} {client.username}")
        ]
        if len(contained) == 1:
            return contained[0]
        if len(contained) > 1:
            raise ClientResolutionError(
                "More than one client matches that name.",
                [
                    ClientCandidate(item.client_id, item.name or item.username)
                    for item in contained[:5]
                ],
            )
        scored: list[tuple[float, DirectoryClient]] = []
        for client in clients:
            labels = (client.name, client.username, f"{client.name} {client.username}")
            score = max(SequenceMatcher(None, query, normalize_client_match(label)).ratio() for label in labels)
            if score >= 0.55:
                scored.append((score, client))
        candidates = [
            ClientCandidate(client.client_id, client.name or client.username)
            for _score, client in sorted(scored, key=lambda item: item[0], reverse=True)[:5]
        ]
        raise ClientResolutionError("No exact client match was found.", candidates)

    async def segment_members(self, segment_name: str) -> tuple[DirectoryClient, ...]:
        key = normalize_segment_key(segment_name)
        if not key:
            raise ClientResolutionError("A segment name is required.")
        members = tuple(
            client for client in await self.all() if key in {normalize_segment_key(value) for value in client.segments}
        )
        if not members:
            raise ClientResolutionError(f"Segment '{key}' has no members.")
        return members

    async def segment_summaries(self) -> list[dict[str, object]]:
        return await asyncio.to_thread(self.service.list_segment_summaries)

    async def segment_members_by_id(self, segment_id: str) -> tuple[DirectoryClient, ...]:
        try:
            member_ids = await asyncio.to_thread(self.service.list_segment_member_ids, segment_id)
        except KeyError as exc:
            raise ClientResolutionError("Saved segment was not found.") from exc
        clients = {client.client_id: client for client in await self.all()}
        return tuple(clients[client_id] for client_id in member_ids if client_id in clients)

    async def search(self, query: str, *, allowed: frozenset[str] | None = None) -> list[dict[str, object]]:
        token = normalize_client_match(query)
        if not token:
            return []
        matches = [
            client for client in await self.all()
            if (allowed is None or client.client_id in allowed)
            and token in normalize_client_match(f"{client.name} {client.username}")
        ]
        return [self.safe_view(client) for client in matches[:20]]

    async def set_segments(self, client_id: str, segments: Iterable[str]) -> DirectoryClient:
        from Application.sidecar.change_stream import change_stream

        current = await self.by_id(client_id)
        await asyncio.to_thread(
            self.service.set_client_segments,
            client_id,
            list(segments),
            expected_record_version=current.record_version,
        )
        change_stream.publish(client_access=True)
        return await self.by_id(client_id)
