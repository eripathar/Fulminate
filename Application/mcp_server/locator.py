from __future__ import annotations

import json
import os
import re
import stat
import subprocess
import threading
from pathlib import Path

from Application.sidecar.process_identity import process_stamp
from Application.sidecar.runtime_locator import runtime_locator_path


ACL_TIMEOUT_SECONDS = 2
# Every read still runs its own fresh check; bursts of concurrent MCP calls wait in turn.
ACL_CONCURRENT_CHECKS = 2
ACL_QUEUE_WAIT_SECONDS = 10
_ACL_LOCK = threading.BoundedSemaphore(ACL_CONCURRENT_CHECKS)
_ACL_TIMEOUT_MESSAGE = "Could not verify Fulminate connection security in time. Try again."
_INVALID_LOCATOR_MESSAGE = "Fulminate desktop connection information is unavailable."
_STALE_LOCATOR_MESSAGE = "Fulminate runtime locator is stale."
_LOOPBACK_BASE_URL = re.compile(r"http://(?:127\.0\.0\.1|localhost|\[::1\]):([0-9]{1,5})/?", re.IGNORECASE | re.ASCII)


class RuntimeUnavailableError(RuntimeError):
    code = "FULMINATE_NOT_RUNNING"

    def __init__(self, message: str = "Fulminate desktop is not running.") -> None:
        super().__init__(message)

    @property
    def next_step(self) -> str:
        return "Start Fulminate, then try again."


def _locator_is_private(path: Path, mode: int) -> bool:
    if os.name != "nt":
        return stat.S_IMODE(mode) & 0o077 == 0
    script = (
        "$a=Get-Acl -LiteralPath $env:FULMINATE_LOCATOR_CHECK_PATH;"
        "$s=[System.Security.Principal.WindowsIdentity]::GetCurrent().User.Value;"
        "$bad=@($a.Access|Where-Object {"
        "$_.AccessControlType -ne 'Allow' -or "
        "$_.IdentityReference.Translate([System.Security.Principal.SecurityIdentifier]).Value -ne $s});"
        "if($a.AreAccessRulesProtected -and $a.Access.Count -ge 1 -and $bad.Count -eq 0){exit 0}else{exit 1}"
    )
    try:
        check_environment = dict(os.environ)
        check_environment["FULMINATE_LOCATOR_CHECK_PATH"] = str(path.resolve())
        if not _ACL_LOCK.acquire(timeout=ACL_QUEUE_WAIT_SECONDS):
            raise RuntimeUnavailableError(_ACL_TIMEOUT_MESSAGE)
        try:
            result = subprocess.run(
                ["powershell", "-NoProfile", "-NonInteractive", "-Command", script],
                check=False,
                capture_output=True,
                env=check_environment,
                timeout=ACL_TIMEOUT_SECONDS,
                creationflags=subprocess.CREATE_NO_WINDOW,
            )
        finally:
            _ACL_LOCK.release()
    except subprocess.TimeoutExpired:
        raise RuntimeUnavailableError(_ACL_TIMEOUT_MESSAGE) from None
    except (OSError, subprocess.SubprocessError):
        return False
    return result.returncode == 0


def read_runtime_locator(path: Path | None = None) -> dict[str, object]:
    try:
        locator = path or runtime_locator_path()
        metadata = locator.stat()
        if not stat.S_ISREG(metadata.st_mode):
            raise RuntimeUnavailableError(_INVALID_LOCATOR_MESSAGE)
        if not _locator_is_private(locator, metadata.st_mode):
            raise RuntimeUnavailableError(
                "Fulminate desktop connection information is not private to this Windows user."
            )
        payload = json.loads(locator.read_text(encoding="utf-8"))
        if not isinstance(payload, dict) or int(payload.get("schema_version", -1)) != 1:
            raise RuntimeUnavailableError(_INVALID_LOCATOR_MESSAGE)
        pid = payload["pid"]
        created = payload["created"]
        base_url = payload["base_url"]
        if type(pid) is not int or pid <= 0 or not isinstance(created, str) or not created:
            raise RuntimeUnavailableError(_INVALID_LOCATOR_MESSAGE)
        address = _LOOPBACK_BASE_URL.fullmatch(base_url) if isinstance(base_url, str) else None
        if address is None or not 1 <= int(address[1]) <= 65535:
            raise RuntimeUnavailableError(_INVALID_LOCATOR_MESSAGE)
    except FileNotFoundError:
        raise RuntimeUnavailableError("Fulminate is not running.") from None
    except (OSError, ValueError, TypeError, KeyError, OverflowError):
        raise RuntimeUnavailableError(_INVALID_LOCATOR_MESSAGE) from None
    token = payload.get("bearer_token")
    if not isinstance(token, str) or len(token) < 64 or not token.isascii():
        raise RuntimeUnavailableError("Fulminate runtime locator has no valid bearer token.")
    try:
        live_stamp = process_stamp(pid)
    except (OSError, ValueError, TypeError, KeyError):
        raise RuntimeUnavailableError(_STALE_LOCATOR_MESSAGE) from None
    if live_stamp != created:
        raise RuntimeUnavailableError(_STALE_LOCATOR_MESSAGE)
    return payload
