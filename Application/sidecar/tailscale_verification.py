"""Manage one private HTTPS root and verify routing independently of user grants."""
from __future__ import annotations

import asyncio
from dataclasses import dataclass
import json
import os
import re
import secrets
import shutil
import subprocess
import time
from pathlib import Path
from urllib.parse import urlsplit

import httpx

from Application.sidecar.remote_gateway import CONNECTION_CHECK_PATH, PROBE_HEADER, GatewayConfig, RemoteGateway
from Application.sidecar.tailscale_peer import connection_owned_by
from Application.sidecar.windows_job import WindowsJob, WindowsJobProcess

CLI_TIMEOUT_SECONDS = 5
VERIFICATION_TIMEOUT_SECONDS = 15
HTTPS_TIMEOUT_SECONDS = 4
MAX_STATUS_BYTES = 4 * 1024 * 1024
DEVELOPMENT_PORT = 5174


class TransientVerificationError(ValueError):
    """The HTTPS verification service temporarily did not respond."""


def tailscale_executable() -> str:
    installed = Path(os.environ.get("ProgramFiles", r"C:\Program Files")) / "Tailscale" / "tailscale.exe"
    executable = str(installed) if installed.is_file() else shutil.which("tailscale")
    if not executable:
        raise ValueError("Install Tailscale and sign in on this PC before enabling Remote Access.")
    return executable


async def read_tailscale_json(*arguments: str) -> dict:
    executable = tailscale_executable()
    process = None
    try:
        process = await asyncio.create_subprocess_exec(
            executable, *arguments, stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.DEVNULL,
            creationflags=subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0,
        )
        async with asyncio.timeout(CLI_TIMEOUT_SECONDS):
            output, _ = await process.communicate()
        if process.returncode or len(output) > MAX_STATUS_BYTES:
            raise ValueError()
        result = json.loads(output)
        if not isinstance(result, dict):
            raise ValueError()
        return result
    except asyncio.CancelledError:
        raise
    except Exception:
        raise ValueError("Could not verify Tailscale. Check that it is installed, running and signed in on this PC.") from None
    finally:
        if process is not None and process.returncode is None:
            try:
                process.kill()
            except ProcessLookupError:
                pass
            await process.wait()


def tailscale_origin(node: dict) -> str:
    own_node = node.get("Self")
    if (node.get("BackendState") != "Running" or not isinstance(own_node, dict)
            or own_node.get("Online") is not True):
        raise ValueError("Connect Tailscale on this PC before enabling Remote Access.")
    dns_name = str(own_node.get("DNSName", "")).rstrip(".").lower()
    if not re.fullmatch(r"[a-z0-9-]+(?:\.[a-z0-9-]+)+\.ts\.net", dns_name):
        raise ValueError("Enable MagicDNS and HTTPS in Tailscale on this PC.")
    return f"https://{dns_name}"


@dataclass(frozen=True)
class ServeRoot:
    target: str | None = None
    session: str = ""


def serve_root(origin: str, serve: dict) -> ServeRoot:
    parsed = urlsplit(origin)
    port = parsed.port or 443
    host_port = f"{parsed.hostname}:{port}"
    foreground = serve.get("Foreground", {})
    if not isinstance(foreground, dict):
        raise ValueError("Tailscale Serve configuration could not be verified.")
    configurations = [("", serve), *foreground.items()]
    matches = []
    for session, item in configurations:
        if not isinstance(item, dict):
            raise ValueError("Tailscale Serve configuration could not be verified.")
        funnel = item.get("AllowFunnel", {})
        web = item.get("Web", {})
        tcp = item.get("TCP", {})
        if not all(isinstance(value, dict) for value in (funnel, web, tcp)):
            raise ValueError("Tailscale Serve configuration could not be verified.")
        if funnel.get(host_port, False) is not False:
            raise ValueError("Disable public Funnel for this HTTPS address. Remote Access requires private Tailscale Serve.")
        same_port = {host: entry for host, entry in web.items() if host.endswith(f":{port}")}
        if same_port or str(port) in tcp:
            matches.append((session, same_port, tcp.get(str(port))))
    if not matches:
        return ServeRoot()
    if len(matches) != 1:
        raise ValueError("The Tailscale HTTPS root is occupied by more than one mapping. Free it before enabling Remote Access.")
    session, web_entries, tcp = matches[0]
    if len(web_entries) > 1:
        raise ValueError("Tailscale HTTPS port 443 is occupied by more than one hostname. Review these mappings in Tailscale first.")
    web = web_entries.get(host_port)
    handlers = web.get("Handlers") if isinstance(web, dict) else None
    handler = handlers.get("/") if isinstance(handlers, dict) else None
    if (tcp != {"HTTPS": True} or set(web_entries) != {host_port}
            or not isinstance(handlers, dict) or set(handlers) != {"/"}
            or not isinstance(handler, dict)
            or set(handler) != {"Proxy"} or not isinstance(handler["Proxy"], str)):
        raise ValueError("The Tailscale HTTPS root is occupied. Free it before enabling Remote Access.")
    return ServeRoot(handler["Proxy"].removesuffix("/"), session)


def validate_serve_configuration(config: GatewayConfig, node: dict, serve: dict, gateway_port: int) -> None:
    if urlsplit(config.origin).hostname != urlsplit(tailscale_origin(node)).hostname:
        raise ValueError("Use this PC's Tailscale HTTPS address.")
    if serve_root(config.origin, serve).target != f"http://127.0.0.1:{gateway_port}":
        raise ValueError("Serve verification failed. Check the private HTTPS root mapping.")


async def discover_serve() -> tuple[str, ServeRoot]:
    origin = await discover_origin()
    return origin, await read_serve_root(origin)


async def discover_origin() -> str:
    return tailscale_origin(await read_tailscale_json("status", "--json"))


async def read_serve_root(origin: str) -> ServeRoot:
    return serve_root(origin, await read_tailscale_json("serve", "status", "--json"))


def require_free_serve_root(root: ServeRoot) -> None:
    if root.target is not None:
        raise ValueError("The Tailscale HTTPS root is occupied. Stop its current owner or remove the existing mapping in Tailscale first.")


async def prepare_serve(origin: str, port: int) -> WindowsJobProcess:
    actual_origin, root = await discover_serve()
    if origin != actual_origin:
        raise ValueError("The Tailscale HTTPS address changed. Diagnose and try again.")
    require_free_serve_root(root)
    target = f"http://127.0.0.1:{port}"
    job = WindowsJob.create()
    if job is None:
        raise ValueError("Automatic Tailscale Serve setup requires Windows.")
    try:
        return job.start(tailscale_executable(), "serve", "--https=443", target)
    except Exception:
        job.close()
        raise ValueError("Tailscale setup requires approval. Check your Tailscale settings and permissions.") from None


async def wait_for_development_listener(process: WindowsJobProcess, timeout: float) -> None:
    address = "127.0.0.1", DEVELOPMENT_PORT
    deadline = time.monotonic() + timeout
    while process.running and time.monotonic() < deadline:
        try:
            _, writer = await asyncio.wait_for(asyncio.open_connection(*address), timeout=0.5)
            try:
                if connection_owned_by(process.pid, address, writer.get_extra_info("sockname")):
                    return
            finally:
                writer.close()
        except OSError:
            pass
        await asyncio.sleep(0.1)
    raise ValueError("Development Remote could not open its own listener. Check its dependencies and port.")


async def verify_https(origin: str, challenge: str) -> None:
    try:
        async with httpx.AsyncClient(trust_env=False, timeout=HTTPS_TIMEOUT_SECONDS, follow_redirects=False) as client:
            response = await client.get(origin + CONNECTION_CHECK_PATH, headers={PROBE_HEADER: challenge})
        if response.status_code in {503, 504}:
            raise TransientVerificationError("Serve verification is temporarily unavailable.")
        if response.status_code == 200 and response.json() == {"connection_check": challenge}:
            return
    except TransientVerificationError:
        raise
    except httpx.TimeoutException:
        raise TransientVerificationError("Serve verification timed out.") from None
    except (httpx.HTTPError, ValueError):
        pass
    raise ValueError("Serve verification failed. Check Tailscale HTTPS, then try again.")


async def verify_connection(gateway: RemoteGateway, gateway_port: int) -> None:
    """Keep policy validation independent from the identity of the HTTPS probe."""
    try:
        async with asyncio.timeout(VERIFICATION_TIMEOUT_SECONDS):
            node = await read_tailscale_json("status", "--json")
            serve = await read_tailscale_json("serve", "status", "--json")
            validate_serve_configuration(gateway.config, node, serve, gateway_port)
            gateway.access_policy.validate_single_scoped_identity(gateway.config.allowed_identity)
            challenge = secrets.token_urlsafe(32)
            gateway.connection_check = challenge
            try:
                await verify_https(gateway.config.origin, challenge)
            finally:
                gateway.connection_check = ""
    except asyncio.CancelledError:
        raise
    except ValueError:
        raise
    except Exception:
        raise ValueError("Serve verification failed. Check Tailscale HTTPS, then try again.") from None
