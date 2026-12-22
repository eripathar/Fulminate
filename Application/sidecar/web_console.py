"""One-process Web lifecycle; closing a browser tab does not stop processing."""
from __future__ import annotations

import asyncio
import msvcrt
import time
import webbrowser

import httpx

STARTUP_NOTICE_SECONDS = 75


async def supervise_web(server, app, base_url: str):
    task = asyncio.create_task(server.serve())
    notice = time.monotonic() + STARTUP_NOTICE_SECONDS
    try:
        while not server.started and not task.done():
            if time.monotonic() >= notice:
                print("Fulminate is still starting. Waiting; press Ctrl+C to cancel.")
                notice = time.monotonic() + STARTUP_NOTICE_SECONDS
            await asyncio.sleep(0.1)
        if task.done():
            await task
            raise RuntimeError("The backend did not start. Check the local runtime logs.")
        async with httpx.AsyncClient(trust_env=False, timeout=5) as client:
            response = await client.get(base_url + "/internal/runtime/ready", headers={
                "Authorization": "Bearer " + app.state.runtime_owner.token,
            })
            response.raise_for_status()
            if response.json().get("generation") != app.state.runtime_owner.generation or not response.json().get("ready"):
                raise RuntimeError("The local browser runtime could not be verified.")
            ui = await client.get(base_url + "/")
            if ui.status_code != 200 or "text/html" not in ui.headers.get("content-type", ""):
                raise RuntimeError("The compiled browser interface is not ready.")
        if not webbrowser.open(base_url, new=2):
            print("The default browser could not be opened. Open " + base_url)
        print("Fulminate is running at " + base_url)
        print("Workspace: " + str(app.state.runtime_owner.root))
        print("Press S to stop Fulminate gracefully. Closing the browser tab leaves it running.")
        while not task.done():
            if msvcrt.kbhit() and msvcrt.getwch().lower() == "s":
                app.state.request_runtime_stop()
                print("Stopping Fulminate; waiting for cleanup...")
            await asyncio.sleep(0.2)
        await task
    finally:
        if not task.done():
            server.should_exit = True
            await task
