from __future__ import annotations

import asyncio
from collections import defaultdict, deque
from dataclasses import dataclass
from typing import Protocol


@dataclass(frozen=True)
class ResourceKey:
    resource_type: str
    owner_id: str
    portal_type: str = ""

    @classmethod
    def portal(cls, login_id: str, portal_type: str) -> "ResourceKey":
        return cls("portal", str(login_id or "").strip(), str(portal_type or "").strip().upper())

    @classmethod
    def reconciliation(cls, client_id: str, portal_type: str) -> "ResourceKey":
        return cls("reconciliation", str(client_id or "").strip(), str(portal_type or "").strip().upper())


class ResourceLease(Protocol):
    key: ResourceKey

    async def release(self) -> None: ...

    async def __aenter__(self) -> "ResourceLease": ...

    async def __aexit__(self, exc_type, exc, traceback) -> None: ...


class ResourceCoordinator(Protocol):
    async def acquire(self, key: ResourceKey) -> ResourceLease: ...

    async def try_acquire(self, key: ResourceKey) -> ResourceLease | None: ...


class _LocalLease:
    def __init__(
        self, coordinator: "LocalResourceCoordinator", key: ResourceKey,
        owner: asyncio.Task[object],
    ) -> None:
        self._coordinator = coordinator
        self.key = key
        self._owner = owner
        self._released = False

    async def release(self) -> None:
        if not self._released:
            self._released = True
            await self._coordinator.release(self.key, self._owner)

    async def __aenter__(self) -> "_LocalLease":
        return self

    async def __aexit__(self, exc_type, exc, traceback) -> None:
        await self.release()


class LocalResourceCoordinator:
    """FIFO in-process leases with no polling or persisted Boolean lock."""

    def __init__(self) -> None:
        self._guard = asyncio.Lock()
        self._active: dict[ResourceKey, tuple[asyncio.Task[object], int]] = {}
        self._waiters: dict[
            ResourceKey, deque[tuple[asyncio.Future[None], asyncio.Task[object]]]
        ] = defaultdict(deque)

    @staticmethod
    def _validate(key: ResourceKey) -> None:
        if not key.owner_id:
            raise ValueError("A resource owner ID is required.")
        if key.resource_type in {"portal", "reconciliation"} and not key.portal_type:
            raise ValueError("A portal type is required for this resource.")

    async def acquire(self, key: ResourceKey) -> _LocalLease:
        self._validate(key)
        loop = asyncio.get_running_loop()
        owner = asyncio.current_task()
        if owner is None:
            raise RuntimeError("Resource acquisition requires an asyncio task.")
        waiter: asyncio.Future[None] | None = None
        async with self._guard:
            active = self._active.get(key)
            if active is None:
                self._active[key] = (owner, 1)
                return _LocalLease(self, key, owner)
            if active[0] is owner:
                self._active[key] = (owner, active[1] + 1)
                return _LocalLease(self, key, owner)
            waiter = loop.create_future()
            self._waiters[key].append((waiter, owner))
        try:
            await waiter
            return _LocalLease(self, key, owner)
        except asyncio.CancelledError:
            if waiter.done() and not waiter.cancelled():
                await self.release(key, owner)
                raise
            async with self._guard:
                queue = self._waiters.get(key)
                if queue is not None:
                    try:
                        queue.remove((waiter, owner))
                    except ValueError:
                        pass
                    if not queue:
                        self._waiters.pop(key, None)
            raise

    async def try_acquire(self, key: ResourceKey) -> _LocalLease | None:
        self._validate(key)
        owner = asyncio.current_task()
        if owner is None:
            raise RuntimeError("Resource acquisition requires an asyncio task.")
        async with self._guard:
            active = self._active.get(key)
            if active is not None and active[0] is not owner:
                return None
            self._active[key] = (owner, (active[1] + 1) if active else 1)
            return _LocalLease(self, key, owner)

    async def release(self, key: ResourceKey, owner: asyncio.Task[object]) -> None:
        async with self._guard:
            active = self._active.get(key)
            if active is None or active[0] is not owner:
                return
            if active[1] > 1:
                self._active[key] = (owner, active[1] - 1)
                return
            queue = self._waiters.get(key)
            while queue:
                waiter, next_owner = queue.popleft()
                if not waiter.done():
                    self._active[key] = (next_owner, 1)
                    waiter.set_result(None)
                    if not queue:
                        self._waiters.pop(key, None)
                    return
            self._waiters.pop(key, None)
            self._active.pop(key, None)


local_resource_coordinator: ResourceCoordinator = LocalResourceCoordinator()


def resource_busy_detail(key: ResourceKey) -> dict[str, str]:
    return {
        "code": "resource_busy",
        "resource_type": key.resource_type,
        "portal_type": key.portal_type,
        "message": "Another operation is already using this saved client resource.",
    }
