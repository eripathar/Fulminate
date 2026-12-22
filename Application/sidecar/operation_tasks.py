"""Wait for accepted filesystem work before cancellation releases owned inputs."""
from __future__ import annotations

import asyncio


async def await_thread(operation, *args, on_cancel=None, **kwargs):
    task = asyncio.create_task(asyncio.to_thread(operation, *args, **kwargs))
    try:
        return await asyncio.shield(task)
    except asyncio.CancelledError:
        if on_cancel is not None:
            on_cancel()
        await asyncio.gather(task, return_exceptions=True)
        raise
