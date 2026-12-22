"""Stop an orphaned Desktop backend without trusting a reused parent PID."""
from __future__ import annotations

import asyncio
import os

from Application.sidecar.process_identity import process_stamp


async def watch_parent(server):
    raw = os.environ.get("SIDECAR_PARENT_PID", "")
    if not raw:
        return
    try:
        pid = int(raw)
        stamp = process_stamp(pid)
    except (ValueError, OSError):
        server.request_stop()
        return
    while not server.should_exit:
        await asyncio.sleep(0.5)
        try:
            if process_stamp(pid) == stamp:
                continue
        except OSError:
            pass
        server.request_stop()
