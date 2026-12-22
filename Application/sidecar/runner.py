from __future__ import annotations

import argparse
import asyncio
import atexit
import json
import os
import secrets
import signal
import subprocess
import sys
import time
from typing import Optional

import httpx
import uvicorn

from Application.sidecar.config import (
    resolve_sidecar_address,
    sidecar_base_url,
    local_caller_type,
    resolve_app_root,
)
from Application.sidecar.security import CALLER_TOKENS_ENV, SIDECAR_TOKEN_ENV
_PROCS: list[subprocess.Popen] = []
_sidecar_proc: subprocess.Popen | None = None
REQUEST_DRAIN_SECONDS = 10
STREAM_SHUTDOWN_GRACE_SECONDS = 0.3


class GracefulServer(uvicorn.Server):
    def request_stop(self) -> None:
        if getattr(self, "stop_requested", False):
            return
        self.stop_requested = True
        self.runtime_app.state.runtime_ready = False
        self.runtime_app.state.runtime_stopping = True
        from Application.sidecar.change_stream import change_stream
        change_stream.stop()
        asyncio.get_running_loop().call_later(STREAM_SHUTDOWN_GRACE_SECONDS, setattr, self, "should_exit", True)

    def handle_exit(self, sig, frame) -> None:
        if getattr(self, "stop_requested", False):
            if sig == signal.SIGINT:
                self.should_exit = True
                self.force_exit = True
            return
        self.request_stop()


def _cleanup_sidecars() -> None:
    for proc in list(_PROCS):
        try:
            stop_sidecar(proc)
        except Exception:
            pass
        try:
            _PROCS.remove(proc)
        except ValueError:
            pass


atexit.register(_cleanup_sidecars)


def _create_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Run the GSTR FastAPI sidecar.")
    parser.add_argument("--host")
    parser.add_argument("--port", type=int)
    return parser


async def _serve_sidecar(*, host: str, port: int) -> None:
    from Application.sidecar.app import create_app
    from Application.sidecar.workspace_owner import WorkspaceBusy
    from Application.sidecar.instance_switch import offer_instance_switch
    while True:
        try:
            app = create_app()
            break
        except WorkspaceBusy:
            offer_instance_switch(resolve_app_root())
    web = os.environ.get("FULMINATE_RUNTIME_MODE") == "web"
    app.state.startup_conflict_handler = lambda: offer_instance_switch(resolve_app_root())
    target = app
    if web:
        from Application.sidecar.local_web import LocalWeb, verify_assets
        assets = resolve_app_root() / "ui" / "dist-local"
        verify_assets(assets)
        target = LocalWeb(app, static_root=assets, origin=sidecar_base_url(host=host, port=port),
                          token=os.environ[SIDECAR_TOKEN_ENV],
                          caller_tokens=app.state.runtime_caller_tokens)
    config = uvicorn.Config(
        app=target,
        host=str(host),
        port=int(port),
        loop="asyncio",
        reload=False,
        log_level="info",
        timeout_graceful_shutdown=REQUEST_DRAIN_SECONDS,
    )
    server = GracefulServer(config)
    server.runtime_app = app
    def request_stop():
        server.request_stop()
    app.state.request_runtime_stop = request_stop
    if web:
        from Application.sidecar.web_console import supervise_web
        await supervise_web(server, app, sidecar_base_url(host=host, port=port))
    else:
        from Application.sidecar.parent_watch import watch_parent
        watcher = asyncio.create_task(watch_parent(server))
        try:
            await server.serve()
        finally:
            watcher.cancel()
            await asyncio.gather(watcher, return_exceptions=True)


def run_sidecar(*, host: str | None = None, port: int | None = None) -> None:
    address = resolve_sidecar_address(host=host, port=port)
    os.environ.setdefault(SIDECAR_TOKEN_ENV, secrets.token_hex(32))
    if not str(os.environ.get(CALLER_TOKENS_ENV, "") or "").strip():
        local_caller = local_caller_type()
        os.environ[CALLER_TOKENS_ENV] = json.dumps(
            {
                local_caller: os.environ[SIDECAR_TOKEN_ENV],
                "vite_proxy": secrets.token_hex(32),
                "powertoys": secrets.token_hex(32),
                "mcp": secrets.token_hex(32),
            },
            separators=(",", ":"),
            sort_keys=True,
        )
    os.environ["SIDECAR_HOST"] = address.host
    os.environ["SIDECAR_PORT"] = str(address.port)
    if sys.platform == "win32":
        with asyncio.Runner(loop_factory=asyncio.ProactorEventLoop) as runner:
            runner.run(_serve_sidecar(host=address.host, port=address.port))
        return
    asyncio.run(_serve_sidecar(host=address.host, port=address.port))


def main(argv: list[str] | None = None) -> int:
    args = _create_parser().parse_args(argv)
    try:
        run_sidecar(host=args.host, port=args.port)
    except (RuntimeError, OSError, ValueError) as exc:
        # Startup errors must not serialize credentials or arbitrary framework state.
        print(f"Fulminate could not start: {exc}", file=sys.stderr)
        return 1
    return 0


def start_sidecar(
    *,
    host: str | None = None,
    port: int | None = None,
    extra_env: dict[str, str] | None = None,
) -> subprocess.Popen:
    """Start sidecar as a subprocess and return process handle."""
    address = resolve_sidecar_address(host=host, port=port)
    cmd = [
        sys.executable,
        "-m",
        "Application.sidecar.runner",
        "--port",
        str(address.port),
        "--host",
        address.host,
    ]
    env = os.environ.copy()
    env.setdefault("SIDECAR_PARENT_PID", str(os.getpid()))
    env.setdefault("SIDECAR_HOST", address.host)
    env.setdefault("SIDECAR_PORT", str(address.port))
    if extra_env:
        env.update({str(k): str(v) for k, v in extra_env.items()})
    proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, env=env)
    _PROCS.append(proc)
    return proc


def start_sidecar_managed(*, host: str | None = None, port: int | None = None) -> subprocess.Popen:
    global _sidecar_proc
    if _sidecar_proc is not None and _sidecar_proc.poll() is None:
        return _sidecar_proc
    _sidecar_proc = start_sidecar(host=host, port=port)
    atexit.register(_shutdown_sidecar)
    return _sidecar_proc


def _probe_host_status(*, host: str | None = None, port: int | None = None) -> tuple[Optional[bool], Optional[bool]]:
    """Return (host_app_linked, host_app_running) from session-info when available."""
    address = resolve_sidecar_address(host=host, port=port)
    try:
        response = httpx.get(f"{address.base_url}/api/notices/session-info", timeout=1.5)
        if response.status_code != 200:
            return None, None
        data = response.json()
        linked = data.get("host_app_linked")
        running = data.get("host_app_running")
        return (
            linked if isinstance(linked, bool) else None,
            running if isinstance(running, bool) else None,
        )
    except Exception:
        return None, None


def ensure_sidecar_managed(*, host: str | None = None, port: int | None = None) -> Optional[subprocess.Popen]:
    """Ensure port sidecar is managed by this process; replace stale/manual instances."""
    global _sidecar_proc
    address = resolve_sidecar_address(host=host, port=port)

    if _sidecar_proc is not None and _sidecar_proc.poll() is None:
        return _sidecar_proc

    if health_check(host=address.host, port=address.port, retries=2):
        host_linked, host_running = _probe_host_status(host=address.host, port=address.port)
        if host_linked is True and host_running is True:
            return _sidecar_proc
        raise RuntimeError(
            f"Sidecar port {address.port} is already serving another process at {address.base_url}; "
            "stop that process or change SIDECAR_PORT before retrying."
        )

    _sidecar_proc = start_sidecar(host=address.host, port=address.port)
    atexit.register(_shutdown_sidecar)
    return _sidecar_proc


def stop_sidecar(proc: subprocess.Popen) -> None:
    try:
        proc.terminate()
        proc.wait(timeout=5)
    except Exception:
        proc.kill()
    finally:
        try:
            _PROCS.remove(proc)
        except ValueError:
            pass


def _shutdown_sidecar() -> None:
    global _sidecar_proc
    if _sidecar_proc is None:
        return
    try:
        stop_sidecar(_sidecar_proc)
    finally:
        _sidecar_proc = None


def stop_sidecar_managed() -> None:
    """Stop managed sidecar process if it is running."""
    _shutdown_sidecar()


def health_check(*, host: str | None = None, port: int | None = None, retries: int = 5) -> bool:
    address = resolve_sidecar_address(host=host, port=port)
    for _ in range(max(1, int(retries))):
        try:
            response = httpx.get(f"{sidecar_base_url(host=address.host, port=address.port)}/health", timeout=0.75)
            if response.status_code == 200:
                return True
        except Exception:
            pass
        time.sleep(0.2)
    return False


if __name__ == "__main__":
    raise SystemExit(main())
