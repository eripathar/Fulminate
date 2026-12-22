"""Verify Windows Serve provenance from kernel TCP ownership, never HTTP claims."""
from __future__ import annotations

import ctypes
from ctypes import wintypes
import os
import socket
import struct

MAX_TCP_TABLE_BYTES = 4 * 1024 * 1024
MAX_PROCESS_TABLE_BYTES = 32 * 1024 * 1024
TCP_TABLE_OWNER_PID_CONNECTIONS = 4
TCP_ESTABLISHED = 5
SERVICE_RUNNING = 4


class _ServiceStatus(ctypes.Structure):
    _fields_ = [(name, wintypes.DWORD) for name in (
        "service_type", "state", "controls", "exit_code", "specific_exit_code",
        "checkpoint", "wait_hint", "pid", "flags",
    )]


class _ProcessHeader(ctypes.Structure):
    # SYSTEM_PROCESS_INFORMATION prefix on the supported Windows x64 runtime.
    _fields_ = [("next_offset", wintypes.DWORD), ("threads", wintypes.DWORD),
                ("reserved1", ctypes.c_byte * 24), ("created", ctypes.c_int64),
                ("reserved2", ctypes.c_byte * 40), ("pid", ctypes.c_size_t),
                ("parent", ctypes.c_size_t)]


def _process_generations() -> dict[int, tuple[int, int]]:
    # Unlike OpenProcess, this read-only snapshot includes the protected service.
    if ctypes.sizeof(ctypes.c_void_p) != 8 or ctypes.sizeof(_ProcessHeader) != 96:
        raise OSError("Unsupported process information layout")
    api = ctypes.WinDLL("ntdll", use_last_error=True).NtQuerySystemInformation
    api.argtypes = [ctypes.c_int, ctypes.c_void_p, wintypes.ULONG, ctypes.POINTER(wintypes.ULONG)]
    api.restype = ctypes.c_long
    size = 256 * 1024
    needed = wintypes.ULONG()
    for _ in range(3):
        if size > MAX_PROCESS_TABLE_BYTES:
            break
        buffer = ctypes.create_string_buffer(size)
        result = api(5, buffer, size, ctypes.byref(needed))  # SystemProcessInformation
        if result == 0:
            return _parse_process_generations(buffer.raw[:needed.value])
        if result & 0xFFFFFFFF != 0xC0000004:  # STATUS_INFO_LENGTH_MISMATCH
            break
        size = max(size * 2, needed.value)
    raise OSError("Process ownership unavailable")


def _parse_process_generations(data: bytes) -> dict[int, tuple[int, int]]:
    offset = 0
    processes = {}
    while offset + ctypes.sizeof(_ProcessHeader) <= len(data):
        entry = _ProcessHeader.from_buffer_copy(data, offset)
        if entry.pid in processes:
            raise OSError("Ambiguous process ownership")
        processes[entry.pid] = (entry.parent, entry.created)
        if not entry.next_offset:
            return processes
        if entry.next_offset < ctypes.sizeof(_ProcessHeader):
            break
        offset += entry.next_offset
    raise OSError("Incomplete process ownership")


def _service_generation(service_pid: int, owner_pid: int) -> tuple[int, int] | None:
    processes = _process_generations()
    service = processes.get(service_pid)
    owner = processes.get(owner_pid)
    if (not service or not owner or service[1] <= 0 or owner[1] < service[1]
            or (owner_pid != service_pid and owner[0] != service_pid)):
        return None
    # Creation times reject stale parent PIDs after service/worker PID reuse.
    return service[1], owner[1]


def _connection_owner(table: bytes, peer: tuple[str, int], server: tuple[str, int]) -> int | None:
    if len(table) < 4:
        return None
    count = struct.unpack_from("=I", table)[0]
    if count > (len(table) - 4) // 24:
        return None
    owners = []
    for index in range(count):
        state, local, local_port, remote, remote_port, pid = struct.unpack_from("=6I", table, 4 + index * 24)
        local_endpoint = (socket.inet_ntoa(struct.pack("=I", local)), socket.ntohs(local_port & 0xFFFF))
        remote_endpoint = (socket.inet_ntoa(struct.pack("=I", remote)), socket.ntohs(remote_port & 0xFFFF))
        if state == TCP_ESTABLISHED and local_endpoint == peer and remote_endpoint == server:
            owners.append(pid)
    return owners[0] if len(owners) == 1 and owners[0] else None


def _tcp_table() -> bytes:
    api = ctypes.WinDLL("iphlpapi", use_last_error=True).GetExtendedTcpTable
    api.argtypes = [ctypes.c_void_p, ctypes.POINTER(wintypes.DWORD), wintypes.BOOL,
                    wintypes.ULONG, ctypes.c_int, wintypes.ULONG]
    api.restype = wintypes.DWORD
    size = wintypes.DWORD()
    result = api(None, ctypes.byref(size), False, socket.AF_INET, TCP_TABLE_OWNER_PID_CONNECTIONS, 0)
    for _ in range(3):
        if result != 122 or not 4 <= size.value <= MAX_TCP_TABLE_BYTES:
            raise OSError("TCP ownership unavailable")
        buffer = ctypes.create_string_buffer(size.value)
        result = api(buffer, ctypes.byref(size), False, socket.AF_INET, TCP_TABLE_OWNER_PID_CONNECTIONS, 0)
        if result == 0:
            return buffer.raw[:size.value]
    raise OSError("TCP ownership unavailable")


def connection_owned_by(pid: int, local: tuple[str, int], remote: tuple[str, int]) -> bool:
    return _connection_owner(_tcp_table(), local, remote) == pid


def _service_api():
    api = ctypes.WinDLL("advapi32", use_last_error=True)
    api.OpenSCManagerW.argtypes = [wintypes.LPCWSTR, wintypes.LPCWSTR, wintypes.DWORD]
    api.OpenSCManagerW.restype = wintypes.HANDLE
    api.OpenServiceW.argtypes = [wintypes.HANDLE, wintypes.LPCWSTR, wintypes.DWORD]
    api.OpenServiceW.restype = wintypes.HANDLE
    api.QueryServiceStatusEx.argtypes = [wintypes.HANDLE, ctypes.c_int, ctypes.c_void_p,
                                       wintypes.DWORD, ctypes.POINTER(wintypes.DWORD)]
    api.QueryServiceStatusEx.restype = wintypes.BOOL
    api.CloseServiceHandle.argtypes = [wintypes.HANDLE]
    api.CloseServiceHandle.restype = wintypes.BOOL
    return api


def _running_pid(api, service) -> int:
    status = _ServiceStatus()
    size = wintypes.DWORD()
    if (not api.QueryServiceStatusEx(service, 0, ctypes.byref(status), ctypes.sizeof(status), ctypes.byref(size))
            or status.state != SERVICE_RUNNING or not status.pid):
        raise OSError("Tailscale service unavailable")
    return int(status.pid)


def _verify_windows_peer(peer: tuple[str, int], server: tuple[str, int]) -> bool:
    api = _service_api()
    manager = api.OpenSCManagerW(None, None, 1)  # SC_MANAGER_CONNECT
    if not manager:
        return False
    service = None
    try:
        service = api.OpenServiceW(manager, "Tailscale", 4)  # SERVICE_QUERY_STATUS
        if not service:
            return False
        pid = _running_pid(api, service)
        owner = _connection_owner(_tcp_table(), peer, server)
        if owner is None:
            return False
        generation = _service_generation(pid, owner)
        # SCM and kernel ownership are readable without opening the protected daemon.
        # Recheck both; do not retain a PID or positive decision between requests.
        return (generation is not None
                and _running_pid(api, service) == pid
                and _connection_owner(_tcp_table(), peer, server) == owner
                and _service_generation(pid, owner) == generation
                and _running_pid(api, service) == pid)
    finally:
        if service:
            api.CloseServiceHandle(service)
        api.CloseServiceHandle(manager)


def is_tailscale_peer(peer: tuple[str, int] | None, server: tuple[str, int] | None) -> bool:
    if os.name != "nt" or not peer or not server or peer[0] != "127.0.0.1" or server[0] != "127.0.0.1":
        return False
    try:
        return _verify_windows_peer(peer, server)
    except (OSError, ValueError, TypeError, struct.error):
        return False
