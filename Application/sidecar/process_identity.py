"""Windows process handles prevent PID reuse during explicit force termination."""
from __future__ import annotations

import ctypes
import os
from contextlib import contextmanager
from ctypes import wintypes


@contextmanager
def process_handle(pid: int, *, terminate: bool = False):
    if os.name != "nt":
        raise OSError("Process control is supported only on Windows.")
    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
    kernel.OpenProcess.restype = wintypes.HANDLE
    kernel.CloseHandle.argtypes = [wintypes.HANDLE]
    handle = kernel.OpenProcess(0x1000 | (0x0001 if terminate else 0), False, pid)
    if not handle:
        raise OSError("The existing Fulminate process cannot be verified.")
    try:
        yield kernel, handle
    finally:
        kernel.CloseHandle(handle)


def _stamp(kernel, handle) -> str:
    values = [wintypes.FILETIME() for _ in range(4)]
    kernel.GetProcessTimes.argtypes = [wintypes.HANDLE] + [ctypes.POINTER(wintypes.FILETIME)] * 4
    if not kernel.GetProcessTimes(handle, *(ctypes.byref(value) for value in values)):
        raise OSError("Could not verify the existing Fulminate process.")
    if values[1].dwHighDateTime or values[1].dwLowDateTime:
        raise OSError("The existing Fulminate process has exited.")
    return str((values[0].dwHighDateTime << 32) | values[0].dwLowDateTime)


def process_stamp(pid: int) -> str:
    if os.name != "nt":
        return _posix_stamp(pid)
    with process_handle(pid) as (kernel, handle):
        return _stamp(kernel, handle)


def _posix_stamp(pid: int) -> str:
    from pathlib import Path
    return Path(f"/proc/{pid}/stat").read_text().rsplit(")", 1)[1].split()[19]


def force_stop(pid: int, expected_stamp: str) -> None:
    with process_handle(pid, terminate=True) as (kernel, handle):
        if _stamp(kernel, handle) != expected_stamp:
            raise OSError("The existing process changed; nothing was stopped.")
        kernel.TerminateProcess.argtypes = [wintypes.HANDLE, wintypes.UINT]
        if not kernel.TerminateProcess(handle, 1):
            raise OSError("The existing Fulminate process could not be stopped.")
