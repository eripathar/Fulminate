from __future__ import annotations

import asyncio
import threading
from collections.abc import AsyncIterator, Awaitable, Callable


class ChangeStream:
    """Small in-process invalidation bus; snapshots remain the source of truth."""

    def __init__(self) -> None:
        self._revision = 0
        self._access_revision = 0
        self._subscribers: dict[asyncio.Queue[int | None], asyncio.AbstractEventLoop] = {}
        self._lock = threading.Lock()
        self._stopping = False

    def publish(self, *, client_access: bool = False) -> None:
        with self._lock:
            if self._stopping:
                return
            self._revision += 1
            if client_access:
                self._access_revision = self._revision
            revision, subscribers = self._revision, tuple(self._subscribers.items())
        for queue, loop in subscribers:
            try:
                loop.call_soon_threadsafe(self._publish_to_queue, queue, revision)
            except RuntimeError:
                with self._lock:
                    self._subscribers.pop(queue, None)

    def _publish_to_queue(self, queue: asyncio.Queue[int | None], revision: int | None) -> None:
        with self._lock:
            if self._stopping:
                revision = None
        if queue.full():
            previous = queue.get_nowait()
            revision = None if revision is None or previous is None else max(revision, previous)
        queue.put_nowait(revision)

    def stop(self) -> None:
        with self._lock:
            if self._stopping:
                return
            self._stopping = True
            subscribers = tuple(self._subscribers.items())
        for queue, loop in subscribers:
            try:
                loop.call_soon_threadsafe(self._publish_to_queue, queue, None)
            except RuntimeError:
                with self._lock:
                    self._subscribers.pop(queue, None)

    async def subscribe(self) -> AsyncIterator[int | None]:
        queue: asyncio.Queue[int | None] = asyncio.Queue(maxsize=1)
        with self._lock:
            self._subscribers[queue] = asyncio.get_running_loop()
            initial = None if self._stopping else self._revision
        try:
            yield initial
            if initial is None:
                return
            while True:
                value = await queue.get()
                yield value
                if value is None:
                    return
        finally:
            with self._lock:
                self._subscribers.pop(queue, None)

    async def events(self, may_receive_access: Callable[[], Awaitable[bool]] | None = None) -> AsyncIterator[str]:
        access_admitted = may_receive_access is not None and await may_receive_access()
        last_access_revision = None
        async for revision in self.subscribe():
            if revision is None:
                yield "event: shutdown\ndata: stopping\n\n"
                return
            with self._lock:
                access_revision = self._access_revision
            message = f"event: changed\ndata: {revision}\n\n"
            if access_admitted and last_access_revision != access_revision:
                # Invalidate once even if this change ended the session itself.
                if last_access_revision is not None and may_receive_access is not None:
                    access_admitted = await may_receive_access()
                last_access_revision = access_revision
                message += "event: client-access\ndata: changed\n\n"
            yield message


change_stream = ChangeStream()
