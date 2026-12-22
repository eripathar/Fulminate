from __future__ import annotations
import asyncio
import threading
from collections.abc import AsyncIterator


class RuntimeChangeWake:
    def __init__(self) -> None:
        self._revision = 0
        self._lock = threading.Lock()
        self._queues: dict[asyncio.Queue[int], asyncio.AbstractEventLoop] = {}
    def publish(self) -> None:
        with self._lock:
            self._revision += 1
            items = tuple(self._queues.items())
        for queue, loop in items:
            try: loop.call_soon_threadsafe(self._put, queue, self._revision)
            except RuntimeError:
                with self._lock: self._queues.pop(queue, None)
    @staticmethod
    def _put(queue: asyncio.Queue[int], value: int) -> None:
        if queue.full(): value = max(value, queue.get_nowait())
        queue.put_nowait(value)
    async def subscribe(self) -> AsyncIterator[int]:
        queue: asyncio.Queue[int] = asyncio.Queue(maxsize=1)
        with self._lock:
            self._queues[queue] = asyncio.get_running_loop(); initial = self._revision
        try:
            yield initial
            while True: yield await queue.get()
        finally:
            with self._lock: self._queues.pop(queue, None)


runtime_change_wake = RuntimeChangeWake()
