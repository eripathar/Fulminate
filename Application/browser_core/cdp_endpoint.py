"""Verify a loopback debugging listener belongs to our launched browser."""
from __future__ import annotations

import asyncio
import ctypes
import os
import socket
import struct

CDP_ENDPOINT_READY_SECONDS = 15


def listener_pid(port: int) -> int | None:
    if os.name != "nt":
        raise RuntimeError("System-browser adoption requires Windows endpoint verification.")
    size = ctypes.c_ulong(0)
    api = ctypes.WinDLL("iphlpapi").GetExtendedTcpTable
    api(None, ctypes.byref(size), False, socket.AF_INET, 5, 0)
    buffer = ctypes.create_string_buffer(size.value)
    if api(buffer, ctypes.byref(size), False, socket.AF_INET, 5, 0):
        raise RuntimeError("Could not verify the system-browser debugging listener.")
    count = struct.unpack_from("=I", buffer.raw)[0]
    for index in range(count):
        state, address, local_port, _, _, pid = struct.unpack_from("=6I", buffer.raw, 4 + index * 24)
        if state == 2 and socket.ntohs(local_port & 0xFFFF) == port:
            if socket.inet_ntoa(struct.pack("=I", address)) != "127.0.0.1":
                raise RuntimeError("The system-browser debugging listener is not local-only.")
            return pid
    return None


async def wait_for_owned_endpoint(process, port: int) -> None:
    deadline = asyncio.get_running_loop().time() + CDP_ENDPOINT_READY_SECONDS
    while asyncio.get_running_loop().time() < deadline:
        if process.poll() is not None:
            raise RuntimeError("The system browser stopped before attachment.")
        owner = await asyncio.to_thread(listener_pid, port)
        if owner is not None:
            if owner != process.pid:
                raise RuntimeError("The debugging port belongs to another process. Start login again.")
            return
        await asyncio.sleep(0.1)
    raise RuntimeError("The system-browser debugging endpoint did not become ready.")
