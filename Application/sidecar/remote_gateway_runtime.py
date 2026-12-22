"""Gateway lifecycle owned by the sidecar run; never persisted as enabled."""
from __future__ import annotations

import asyncio
import os
import secrets
import shutil
import socket
import time
from contextlib import contextmanager
from pathlib import Path

import httpx
import uvicorn

from Application.business_workflows.settings_workflow import load_settings, save_settings
from Application.sidecar.access_providers.types import VerifiedRequester
from Application.sidecar.remote_gateway import GatewayConfig, RemoteGateway
from Application.sidecar.remote_access_policy import FULL_DEVELOPMENT, SCOPED_REMOTE, VALID_MODES, RemoteAccessPolicy
from Application.sidecar.tailscale_verification import (
    DEVELOPMENT_PORT, require_free_serve_root, discover_origin, discover_serve, prepare_serve, read_serve_root,
    verify_connection, verify_https, wait_for_development_listener, TransientVerificationError,
)
from Application.sidecar.windows_job import WindowsJob, WindowsJobProcess, wait_for_process_exit

GATEWAY_HOST = "127.0.0.1"
GATEWAY_PORT = 8780
STARTUP_TIMEOUT_SECONDS = 10
MONITOR_INTERVAL_SECONDS = 5
VERIFICATION_LEASE_SECONDS = 22


class GatewayServer(uvicorn.Server):
    @contextmanager
    def capture_signals(self):
        # The owning sidecar server alone controls process shutdown signals.
        yield

    def install_signal_handlers(self) -> None:
        pass


class RemoteGatewayRuntime:
    def __init__(self, *, app_root: Path, upstream_url: str, token: str, sidecar_app) -> None:
        self.app_root = app_root
        self.upstream_url = upstream_url
        self.token = token
        self.sidecar_app = sidecar_app
        self.gateway: RemoteGateway | None = None
        self.server: GatewayServer | None = None
        self.task: asyncio.Task | None = None
        self.socket: socket.socket | None = None
        self.lock = asyncio.Lock()
        self.monitor: asyncio.Task | None = None
        self.failure = ""
        self.origin = ""
        self.mode = SCOPED_REMOTE
        self.starting = False
        self.serve_process: WindowsJobProcess | None = None
        self.serve_session: tuple[str, str] | None = None
        self.development: WindowsJobProcess | None = None
        self.development_challenge = ""
        self.development_config: GatewayConfig | None = None
        self.development_verified_until = 0.0

    def saved(self) -> dict:
        values = load_settings(self.app_root / "app_settings.txt", self.app_root / "app_settings.json").values
        for key in ("remote_external_origin", "remote_allowed_identity"):
            values[key] = values.get(key, values.get(key.replace("_", " "), ""))
        return values

    def status(self) -> dict:
        settings = self.saved()
        enabled = bool(self.gateway and self.gateway.enabled and time.monotonic() < self.gateway.verified_until
                       and self.server and self.server.started and self.task and not self.task.done())
        enabled = enabled or self.development_ready()
        enabled = bool(enabled and self.serve_process and self.serve_process.running)
        return {
            "enabled": enabled,
            "status": "Secure connection active" if enabled else self.failure or "Remote Access is off",
            "state": "STARTING" if self.starting else "READY" if enabled else "ERROR" if self.failure else "OFF",
            "mode": self.mode,
            "development_available": self.development_command() is not None,
            "external_origin": self.origin or str(settings.get("remote_external_origin", "")),
            "detected_origin": self.origin,
            "allowed_identity": str(settings.get("remote_allowed_identity", "")),
        }

    def development_ready(self) -> bool:
        return bool(self.development and self.development.running
                    and self.serve_process and self.serve_process.running
                    and time.monotonic() < self.development_verified_until)

    def development_command(self) -> tuple[str, Path] | None:
        ui = self.app_root / "ui"
        node = shutil.which("node.exe") if os.name == "nt" else None
        tokens = getattr(self.sidecar_app.state, "runtime_locator_tokens", {})
        vite = ui / "node_modules" / "vite" / "bin" / "vite.js"
        project_files = (vite, ui / "package.json", ui / "src" / "main.tsx", ui / "vite.config.ts",
                         ui / "node_modules" / "@vitejs" / "plugin-react" / "package.json")
        if node and tokens.get("full_development") and tokens.get("vite_proxy") and all(p.is_file() for p in project_files):
            return node, vite
        return None

    async def diagnose(self, mode: str) -> dict:
        async with self.lock:
            try:
                self.origin = ""
                self.origin = await discover_origin()
                root = await read_serve_root(self.origin)
                if self.serve_session == (self.origin, root.session) and self.status()["enabled"]:
                    message = "Fulminate owns the active private HTTPS session."
                else:
                    require_free_serve_root(root)
                    message = "Tailscale is connected and the private HTTPS root is available."
            except ValueError as exc:
                message = str(exc)
            return {**self.status(), "diagnostic": message}

    async def configure(self, external_origin: str, allowed_identity: str) -> dict:
        async with self.lock:
            if self.task or self.development:
                raise ValueError("Disable Remote Access before changing its configuration.")
            origin = external_origin or self.origin
            if not origin:
                origin, _ = await discover_serve()
            config = GatewayConfig.create(origin, allowed_identity)
            settings = self.saved()
            baseline = dict(settings)
            settings["remote_external_origin"] = config.origin
            settings["remote_allowed_identity"] = config.allowed_identity
            save_settings(self.app_root / "app_settings.txt", settings, baseline=baseline)
            return self.status()

    async def enable(self, mode: str = SCOPED_REMOTE) -> dict:
        async with self.lock:
            if mode not in VALID_MODES:
                raise ValueError("Choose an available Remote Access mode.")
            if mode == self.mode and self.status()["enabled"]:
                return self.status()
            self.starting = True
            replacing = False
            try:
                command = self.development_command() if mode == FULL_DEVELOPMENT else None
                if mode == FULL_DEVELOPMENT and command is None:
                    raise ValueError("Development Remote requires a running source-development backend and installed Vite dependencies.")
                static_root = self.app_root / "ui" / "dist-remote"
                if mode == SCOPED_REMOTE and not (static_root / "index.html").is_file():
                    raise ValueError("Build or install the remote interface before enabling access.")
                port = DEVELOPMENT_PORT if command else GATEWAY_PORT
                self.origin, root = await discover_serve()
                if (self.origin, root.session) != self.serve_session:
                    require_free_serve_root(root)
                config = GatewayConfig.create(self.origin, str(self.saved().get("remote_allowed_identity", "")))
                policy = RemoteAccessPolicy(self.app_root, legacy_scoped_identity=config.allowed_identity)
                if mode == SCOPED_REMOTE:
                    policy.validate_single_scoped_identity(config.allowed_identity)
                elif not policy.authorize(VerifiedRequester("tailscale", config.allowed_identity), mode).allowed:
                    raise ValueError("The permitted Tailscale login needs the full-development grant in the local access policy.")
                if not await self._stop():
                    raise ValueError(self.failure)
                replacing = True
                self.failure = ""
                self.mode = mode
                if command:
                    self._start_development(config, command)
                    await wait_for_development_listener(self.development, STARTUP_TIMEOUT_SECONDS)
                else:
                    await self._start_gateway(config, policy, static_root)
                self.serve_process = await prepare_serve(config.origin, port)
                await self._wait_for_serve(config.origin, port)
                if command:
                    await self._verify_development()
                    self.development_verified_until = time.monotonic() + VERIFICATION_LEASE_SECONDS
                else:
                    await verify_connection(self.gateway, GATEWAY_PORT)
                    self.gateway.verified_until = time.monotonic() + VERIFICATION_LEASE_SECONDS
                    self.gateway.enabled = True
                    self.sidecar_app.state.remote_principal_id = config.principal_id
                self.monitor = asyncio.create_task(self._monitor())
            except asyncio.CancelledError:
                if replacing:
                    await self._stop()
                raise
            except Exception as exc:
                message = str(exc) if isinstance(exc, ValueError) else "Remote Access could not start safely."
                if replacing and not await self._stop():
                    message = self.failure
                if not self.status()["enabled"] and not (self.serve_process or self.serve_session or self.development):
                    self.failure = message
                raise ValueError(message) from None
            finally:
                self.starting = False
            return self.status()

    async def _start_gateway(self, config: GatewayConfig, policy: RemoteAccessPolicy, static_root: Path) -> None:
        listener = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        try:
            if hasattr(socket, "SO_EXCLUSIVEADDRUSE"):
                listener.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
            listener.bind((GATEWAY_HOST, GATEWAY_PORT))
            listener.listen(socket.SOMAXCONN)
            listener.setblocking(False)
        except OSError as exc:
            listener.close()
            raise ValueError("Remote Access port 8780 is unavailable; stop its current owner first.") from exc
        self.socket = listener
        self.gateway = RemoteGateway(
            config=config, upstream_url=self.upstream_url, token=self.token,
            static_root=static_root,
            access_policy=policy,
        )
        # Only the authenticated connection check is available during verification.
        self.gateway.enabled = False
        self.gateway.verified_until = 0
        self.server = GatewayServer(uvicorn.Config(
            self.gateway, host=GATEWAY_HOST, port=GATEWAY_PORT, lifespan="off",
            access_log=False, log_level="warning", server_header=False, proxy_headers=False,
            timeout_graceful_shutdown=1, ws="none",
        ))
        self.task = asyncio.create_task(self.server.serve(sockets=[listener]))
        try:
            async with asyncio.timeout(STARTUP_TIMEOUT_SECONDS):
                while not self.server.started:
                    if self.task.done():
                        raise ValueError("Remote Access could not start.")
                    await asyncio.sleep(0.02)
                async with httpx.AsyncClient(trust_env=False, timeout=2) as client:
                    response = await client.get(f"http://{GATEWAY_HOST}:{GATEWAY_PORT}/health")
                    if response.status_code != 200 or response.json() != {"status": "ok"}:
                        raise ValueError("Remote Access health check failed.")
        except TimeoutError:
            raise ValueError("Remote Access health check timed out.") from None

    def _start_development(self, config: GatewayConfig, command: tuple[str, Path]) -> None:
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as port_check:
            try:
                port_check.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
                port_check.bind((GATEWAY_HOST, DEVELOPMENT_PORT))
            except OSError:
                raise ValueError("The Development Remote port is occupied. Stop the process using it first.") from None
        self.development_config = config
        tokens = self.sidecar_app.state.runtime_locator_tokens
        env = {key: value for key, value in os.environ.items()
               if not key.upper().startswith(("VITE_", "FULMINATE_", "NODE_OPTIONS"))}
        env.update(FULMINATE_REMOTE_BROWSER_DEV="1", FULMINATE_REMOTE_BROWSER_HOST=config.host,
                   FULMINATE_REMOTE_UPSTREAM=self.upstream_url, FULMINATE_REMOTE_BROWSER_TOKEN=tokens["full_development"],
                   FULMINATE_REMOTE_POLICY_TOKEN=tokens["vite_proxy"])
        node, vite = command
        job = WindowsJob.create()
        try:
            self.development = job.start(node, str(vite), "--config", "vite.config.ts",
                                         cwd=str(self.app_root / "ui"), env=env)
        except Exception:
            job.close()
            raise ValueError("Development Remote could not start its Vite server.") from None

    async def _wait_for_serve(self, origin: str, port: int) -> None:
        for _ in range(30):
            if not self.serve_process.running:
                raise ValueError("Tailscale setup requires approval. Enable HTTPS in Tailscale and check local permissions.")
            if self.development and not self.development.running:
                raise ValueError("The Development Remote server stopped. Check its dependencies and whether its port is occupied.")
            found_origin, root = await discover_serve()
            if found_origin == origin and root.session and root.target == f"http://127.0.0.1:{port}":
                self.serve_session = origin, root.session
                return
            await asyncio.sleep(0.15)
        raise ValueError("Serve verification failed. Diagnose the private HTTPS root and try again.")

    async def _verify_development(self) -> None:
        if not self.development or not self.development.running:
            raise ValueError("The Development Remote server is unavailable. Check its dependencies and port.")
        origin, root = await discover_serve()
        if (origin != self.development_config.origin or root.target != f"http://127.0.0.1:{DEVELOPMENT_PORT}"
                or (self.serve_process and (not self.serve_process.running or (origin, root.session) != self.serve_session))):
            raise ValueError("Serve verification failed. Check the Development Remote mapping.")
        requester = VerifiedRequester("tailscale", self.development_config.allowed_identity)
        if not RemoteAccessPolicy(self.app_root).authorize(requester, FULL_DEVELOPMENT).allowed:
            raise ValueError("The permitted Tailscale login needs the full-development grant in the local access policy.")
        for attempt in range(5 if self.starting else 1):
            self.development_challenge = secrets.token_urlsafe(32)
            try:
                await verify_https(origin, self.development_challenge)
                return
            except ValueError:
                if not self.starting or attempt == 4 or not self.development.running:
                    raise
                await asyncio.sleep(0.3)
            finally:
                self.development_challenge = ""

    async def _monitor(self) -> None:
        try:
            while True:
                await wait_for_process_exit(MONITOR_INTERVAL_SECONDS, self.task, self.serve_process, self.development)
                async with self.lock:
                    try:
                        if self.development:
                            await self._verify_development()
                            if not self.development_ready():
                                raise ValueError()
                            self.development_verified_until = time.monotonic() + VERIFICATION_LEASE_SECONDS
                            continue
                        if not self.gateway or not self.task or self.task.done():
                            raise ValueError()
                        if self.serve_process and not self.serve_process.running:
                            raise ValueError()
                        if self.serve_session:
                            origin, session = self.serve_session
                            if (await read_serve_root(origin)).session != session:
                                raise ValueError()
                        await verify_connection(self.gateway, GATEWAY_PORT)
                        # Never silently recover a connection whose verification lease expired.
                        if time.monotonic() >= self.gateway.verified_until:
                            raise ValueError()
                        self.gateway.verified_until = time.monotonic() + VERIFICATION_LEASE_SECONDS
                    except TransientVerificationError:
                        if self.development and self.development_ready():
                            continue
                        self.failure = "Remote Access stopped because the secure connection could not be verified. Check the configuration and enable it again."
                        await self._stop()
                        return
                    except Exception:
                        self.failure = "Remote Access stopped because the secure connection could not be verified. Check the configuration and enable it again."
                        await self._stop()
                        return
        except asyncio.CancelledError:
            return

    async def _stop(self) -> bool:
        self.sidecar_app.state.remote_principal_id = ""
        self.development_verified_until = 0.0
        self.development_config = None
        self.development_challenge = ""
        if self.gateway:
            self.gateway.enabled = False
        monitor, self.monitor = self.monitor, None
        if monitor and monitor is not asyncio.current_task():
            monitor.cancel()
            await asyncio.gather(monitor, return_exceptions=True)
        if self.serve_process and await self._close_process(self.serve_process):
            self.serve_process = None
        if self.serve_session:
            origin, session = self.serve_session
            try:
                for _ in range(10):
                    if (await read_serve_root(origin)).session != session:
                        self.serve_session = None
                        break
                    await asyncio.sleep(0.1)
                else:
                    raise ValueError()
            except ValueError:
                self.failure = "Tailscale did not confirm removal of the previous Serve session. Use Diagnose before enabling again."
        if self.development and await self._close_process(self.development):
            self.development = None
        if self.gateway and (self.serve_process or self.serve_session):
            return False
        if self.gateway:
            await self.gateway.close()
        if self.server:
            self.server.should_exit = True
        if self.task:
            try:
                await asyncio.wait_for(asyncio.shield(self.task), timeout=5)
            except (TimeoutError, asyncio.CancelledError):
                self.task.cancel()
                await asyncio.gather(self.task, return_exceptions=True)
            except Exception:
                pass
        if self.socket:
            self.socket.close()
        self.gateway = self.server = self.task = self.socket = None
        return not (self.serve_process or self.serve_session or self.development)

    async def _close_process(self, process: WindowsJobProcess) -> bool:
        try:
            await asyncio.to_thread(process.close)
            return True
        except Exception:
            self.failure = "A Remote Access process did not stop. Diagnose the Serve mapping before enabling again."
            return False

    async def disable(self) -> dict:
        async with self.lock:
            if await self._stop():
                self.failure = ""
            return self.status()

    async def shutdown(self) -> bool:
        return (await self.disable())["state"] == "OFF"
