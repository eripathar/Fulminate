"""Fixed Windows credential and process probes; never prints private values."""
from __future__ import annotations

import ctypes
import base64
import json
import os
import subprocess
from contextlib import contextmanager
from pathlib import Path

SESSION_TARGET = "Fulminate.ApplicationSession.v1"
RUNNING = "Fulminate is currently running. Close the application completely and run cleanup again."
UNCERTAIN = "Could not verify whether Fulminate is closed. Retry."
PROCESS_CHECK_TIMEOUT_SECONDS = 15


class ProcessCheckUnavailable(OSError):
    def __init__(self):
        super().__init__(UNCERTAIN)


def powershell(script: str, *, timeout: int = 30) -> str:
    executable = Path(os.environ["SystemRoot"]) / "System32/WindowsPowerShell/v1.0/powershell.exe"
    try:
        result = subprocess.run([str(executable), "-NoProfile", "-NonInteractive", "-Command", script],
                                capture_output=True, text=True, timeout=timeout,
                                creationflags=subprocess.CREATE_NO_WINDOW)
    except subprocess.TimeoutExpired:
        raise OSError("Windows state inspection timed out.") from None
    if result.returncode:
        raise OSError("Windows state could not be inspected safely.")
    return result.stdout.strip()


def verify_user() -> str:
    if os.name != "nt":
        raise OSError("This cleanup utility supports Windows only.")
    data = json.loads(powershell("""
$ErrorActionPreference = 'Stop'
$identity = [Security.Principal.WindowsIdentity]::GetCurrent()
$principal = New-Object Security.Principal.WindowsPrincipal($identity)
@{sid=$identity.User.Value; elevated=$principal.IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)} | ConvertTo-Json -Compress
"""))
    if data.get("elevated") or not str(data.get("sid", "")).startswith("S-"):
        raise OSError("Run cleanup as your ordinary Windows user, without Run as administrator.")
    return data["sid"]


PROCESS_SCRIPT = r"""
$ErrorActionPreference = 'Stop'
$rows = @(foreach ($process in (Get-CimInstance Win32_Process -OperationTimeoutSec 5)) {
  if ($process.ProcessId -eq $cleanupPid -or $process.Name -notmatch '^(Fulminate|pythonw?|msedge|chrome|msedgewebview2)(\.exe)?$') { continue }
  $command = ([string]$process.CommandLine).ToLowerInvariant().Replace('/', '\')
  $relevant = $process.Name -ieq 'Fulminate.exe' -or $command.Contains('application.sidecar') -or $command.Contains('fulminate_mcp')
  foreach ($path in $paths) { if ($command.Contains($path)) { $relevant = $true; break } }
  # Preserve uncertain command lines; ownership/liveness must still be checked.
  if ($command -and -not $relevant) { continue }
  $ownerSid = $null
  try {
    $owner = Invoke-CimMethod -InputObject $process -MethodName GetOwnerSid -OperationTimeoutSec 3 -ErrorAction Stop
    if ($owner.ReturnValue -eq 0) { $ownerSid = $owner.Sid }
  } catch { }
  @{pid=$process.ProcessId; sid=$ownerSid; name=$process.Name; command=$process.CommandLine}
})
ConvertTo-Json -InputObject $rows -Compress
"""


def assert_stopped(sid: str, paths: list[Path]) -> None:
    # Encode path data rather than interpolating it into executable PowerShell.
    normalized = [str(path).lower().replace("/", "\\") for path in paths]
    encoded = base64.b64encode(json.dumps(normalized).encode("utf-8")).decode("ascii")
    script = (f"$cleanupPid = {os.getpid()}\n"
              f"$paths = @([Text.Encoding]::UTF8.GetString([Convert]::FromBase64String('{encoded}')) | ConvertFrom-Json)\n"
              + PROCESS_SCRIPT)
    try:
        records = json.loads(powershell(script, timeout=PROCESS_CHECK_TIMEOUT_SECONDS))
        if not isinstance(records, list):
            raise ValueError("Unexpected process response.")
    except (OSError, subprocess.TimeoutExpired, ValueError):
        raise ProcessCheckUnavailable() from None
    for record in records:
        try:
            pid, owner = int(record["pid"]), record["sid"]
            if pid <= 0:
                raise ValueError("Invalid process identity.")
            if pid == os.getpid() or (owner and owner != sid):
                continue
            # CIM ownership can fail simply because this process has exited.
            if not process_exists(pid):
                continue
            if not owner:
                raise ProcessCheckUnavailable()
            name = str(record["name"]).lower()
            command = str(record["command"] or "").lower().replace("/", "\\")
        except (OSError, ValueError, TypeError, KeyError):
            raise ProcessCheckUnavailable() from None
        if name == "fulminate.exe":
            raise RuntimeError(RUNNING)
        if not command:
            raise ProcessCheckUnavailable()
        if ("application.sidecar" in command or "fulminate_mcp" in command
                or any(path in command for path in normalized)):
            raise RuntimeError(RUNNING)


def _credential_api():
    from ctypes import wintypes
    api = ctypes.WinDLL("advapi32", use_last_error=True)
    api.CredReadW.argtypes = [wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD, ctypes.POINTER(ctypes.c_void_p)]
    api.CredReadW.restype = wintypes.BOOL
    api.CredDeleteW.argtypes = [wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD]
    api.CredDeleteW.restype = wintypes.BOOL
    api.CredFree.argtypes = [ctypes.c_void_p]
    return api


def desktop_present() -> bool:
    api = _credential_api()
    pointer = ctypes.c_void_p()
    if api.CredReadW(SESSION_TARGET, 1, 0, ctypes.byref(pointer)):
        api.CredFree(pointer)
        return True
    if ctypes.get_last_error() == 1168:
        return False
    raise OSError("The desktop session credential could not be inspected.")


def delete_desktop() -> None:
    api = _credential_api()
    if not api.CredDeleteW(SESSION_TARGET, 1, 0) and ctypes.get_last_error() != 1168:
        raise OSError("The desktop session credential could not be removed.")


def process_exists(pid: int) -> bool:
    """A missing PID is distinct from an inaccessible, possibly live owner."""
    if pid <= 0:
        raise ValueError("Invalid process owner.")
    if os.name != "nt":
        return Path(f"/proc/{pid}").exists()
    from ctypes import wintypes
    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
    kernel.OpenProcess.restype = wintypes.HANDLE
    kernel.CloseHandle.argtypes = [wintypes.HANDLE]
    handle = kernel.OpenProcess(0x1000, False, pid)
    if not handle:
        if ctypes.get_last_error() == 87:
            return False
        raise OSError("A process owner is inaccessible.")
    try:
        code = wintypes.DWORD()
        kernel.GetExitCodeProcess.argtypes = [wintypes.HANDLE, ctypes.POINTER(wintypes.DWORD)]
        if not kernel.GetExitCodeProcess(handle, ctypes.byref(code)):
            raise OSError("A process owner could not be inspected.")
        return code.value == 259
    finally:
        kernel.CloseHandle(handle)


@contextmanager
def stable_file(path: Path):
    """Deny writes and replacement while a source file is inspected."""
    from Application.storage_paths import check_no_links
    check_no_links(path)
    if os.name != "nt":
        with path.open("rb"):
            yield
        return
    from ctypes import wintypes
    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel.CreateFileW.argtypes = [wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD,
                                  ctypes.c_void_p, wintypes.DWORD, wintypes.DWORD, wintypes.HANDLE]
    kernel.CreateFileW.restype = wintypes.HANDLE
    kernel.CloseHandle.argtypes = [wintypes.HANDLE]
    handle = kernel.CreateFileW(str(path), 0x80000000, 1, None, 3, 0x00200000, None)
    if handle == ctypes.c_void_p(-1).value:
        raise OSError("A database or browser file is in use or inaccessible.")
    try:
        from Application.storage_cleanup import _windows_handle
        with _windows_handle(path):
            yield
    finally:
        kernel.CloseHandle(handle)
