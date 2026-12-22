from __future__ import annotations

import csv
import json
import os
import stat
import subprocess
import tempfile
from contextlib import contextmanager
from pathlib import Path
from urllib.parse import urlparse

LOCATOR_NAMES = {
    "browser_dev": "sidecar-runtime-browser-dev.json",
    "vite_proxy": "sidecar-runtime-vite-proxy.json",
    "powertoys": "sidecar-runtime-powertoys.json",
    "mcp": "sidecar-runtime-mcp.json",
}


def runtime_locator_path(caller_type: str = "mcp") -> Path:
    local_app_data = str(os.environ.get("LOCALAPPDATA", "") or "").strip()
    base = Path(local_app_data) if local_app_data else Path.home() / ".local" / "share"
    try:
        filename = LOCATOR_NAMES[caller_type]
    except KeyError as exc:
        raise ValueError("Unknown sidecar caller runtime locator.") from exc
    return base / "Fulminate" / filename


def _restrict_to_current_user(path: Path) -> None:
    if os.name == "nt":
        identity = subprocess.run(
            ["whoami", "/user", "/fo", "csv", "/nh"],
            check=True,
            capture_output=True,
            text=True,
            timeout=5,
        )
        rows = list(csv.reader(identity.stdout.splitlines()))
        if not rows or len(rows[0]) < 2 or not rows[0][1].startswith("S-"):
            raise OSError("Could not resolve the current Windows user SID.")
        secured = subprocess.run(
            [
                "icacls",
                str(path),
                "/inheritance:r",
                "/grant:r",
                f"*{rows[0][1]}:(F)",
            ],
            check=False,
            capture_output=True,
            text=True,
            timeout=5,
        )
        if secured.returncode != 0:
            raise OSError("Could not restrict the sidecar runtime locator ACL.")
        return
    os.chmod(path, 0o600)
    if stat.S_IMODE(path.stat().st_mode) & 0o077:
        raise OSError("Could not restrict the sidecar runtime locator permissions.")


def _same_address_is_owned_by_live_peer(path: Path, base_url: str) -> bool:
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
        peer_pid = int(payload.get("pid", -1))
        peer_url = str(payload.get("base_url", "") or "").rstrip("/")
    except (OSError, TypeError, ValueError, json.JSONDecodeError):
        return False
    if peer_pid <= 0 or peer_pid == os.getpid() or peer_url != base_url.rstrip("/"):
        return False
    try:
        from Application.sidecar.process_identity import process_stamp
        # A PID alone can belong to an unrelated process after reuse. Also,
        # os.kill(pid, 0) is not a safe Windows liveness probe.
        generation = str(payload.get("created", ""))
        if not generation or process_stamp(peer_pid) != generation:
            return False
    except OSError:
        return False
    return True


@contextmanager
def _locator_lock(path: Path):
    """Serialize publication and ownership-checked removal across sidecars."""
    with path.with_suffix(".lock").open("a+b") as stream:
        stream.seek(0, os.SEEK_END)
        if not stream.tell():
            stream.write(b"0")
            stream.flush()
        stream.seek(0)
        if os.name == "nt":
            import msvcrt
            msvcrt.locking(stream.fileno(), msvcrt.LK_NBLCK, 1)
        else:
            import fcntl
            fcntl.flock(stream.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        try:
            yield
        finally:
            stream.seek(0)
            if os.name == "nt":
                msvcrt.locking(stream.fileno(), msvcrt.LK_UNLCK, 1)
            else:
                fcntl.flock(stream.fileno(), fcntl.LOCK_UN)


def write_runtime_locator(*, base_url: str, bearer_token: str, caller_type: str = "mcp") -> Path | None:
    parsed = urlparse(base_url)
    if parsed.scheme != "http" or parsed.hostname not in {"127.0.0.1", "localhost", "::1"}:
        raise ValueError("Runtime locator requires a loopback HTTP address.")
    if not bearer_token:
        return None
    path = runtime_locator_path(caller_type)
    path.parent.mkdir(parents=True, exist_ok=True)
    with _locator_lock(path):
        return _publish_runtime_locator(path, base_url, bearer_token)


def _publish_runtime_locator(path: Path, base_url: str, bearer_token: str) -> Path | None:
    if _same_address_is_owned_by_live_peer(path, base_url):
        return None
    from Application.sidecar.process_identity import process_stamp
    payload = {
        "schema_version": 1,
        "base_url": base_url.rstrip("/"),
        "bearer_token": bearer_token,
        "pid": os.getpid(),
        "created": process_stamp(os.getpid()),
    }
    descriptor, raw_temp = tempfile.mkstemp(prefix=".runtime-", suffix=".json", dir=path.parent)
    temp_path = Path(raw_temp)
    try:
        with os.fdopen(descriptor, "w", encoding="utf-8") as stream:
            _restrict_to_current_user(temp_path)
            json.dump(payload, stream, ensure_ascii=True, separators=(",", ":"), sort_keys=True)
        os.replace(temp_path, path)
        # Some synchronized Windows folders reapply inherited ACLs on replacement.
        try:
            _restrict_to_current_user(path)
        except BaseException:
            _remove_owned_locator(path)
            raise
        return path
    finally:
        temp_path.unlink(missing_ok=True)


def remove_runtime_locator(path: Path | None) -> None:
    if path is None:
        return
    try:
        with _locator_lock(path):
            _remove_owned_locator(path)
    except OSError:
        pass


def _remove_owned_locator(path: Path) -> None:
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
        if int(payload.get("pid", -1)) == os.getpid():
            path.unlink(missing_ok=True)
    except (OSError, ValueError, json.JSONDecodeError):
        pass
