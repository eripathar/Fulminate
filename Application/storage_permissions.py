"""Restrict private processing and browser directories before writing data."""
from __future__ import annotations

import csv
import os
import subprocess
from pathlib import Path


def secure_directory(path: Path) -> None:
    if os.name != "nt":
        path.chmod(0o700)
        if path.stat().st_mode & 0o077:
            raise OSError("Private storage permissions could not be verified.")
        return
    identity = subprocess.run(["whoami", "/user", "/fo", "csv", "/nh"],
                              check=True, capture_output=True, text=True, timeout=10)
    rows = list(csv.reader(identity.stdout.splitlines()))
    if not rows or len(rows[0]) < 2 or not rows[0][1].startswith("S-"):
        raise OSError("Windows storage permissions could not be established.")
    sid = rows[0][1]
    import ctypes
    from ctypes import wintypes
    advapi = ctypes.WinDLL("advapi32", use_last_error=True)
    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    descriptor = ctypes.c_void_p()
    acl = ctypes.c_void_p()
    present = wintypes.BOOL()
    defaulted = wintypes.BOOL()
    convert = advapi.ConvertStringSecurityDescriptorToSecurityDescriptorW
    convert.argtypes = [wintypes.LPCWSTR, wintypes.DWORD, ctypes.POINTER(ctypes.c_void_p), ctypes.c_void_p]
    get_dacl = advapi.GetSecurityDescriptorDacl
    get_dacl.argtypes = [ctypes.c_void_p, ctypes.POINTER(wintypes.BOOL), ctypes.POINTER(ctypes.c_void_p), ctypes.POINTER(wintypes.BOOL)]
    get_control = advapi.GetSecurityDescriptorControl
    get_control.argtypes = [ctypes.c_void_p, ctypes.POINTER(wintypes.WORD), ctypes.POINTER(wintypes.DWORD)]
    get_acl_info = advapi.GetAclInformation
    get_acl_info.argtypes = [ctypes.c_void_p, ctypes.c_void_p, wintypes.DWORD, ctypes.c_int]
    get_ace = advapi.GetAce
    get_ace.argtypes = [ctypes.c_void_p, wintypes.DWORD, ctypes.POINTER(ctypes.c_void_p)]
    convert_sid = advapi.ConvertStringSidToSidW
    convert_sid.argtypes = [wintypes.LPCWSTR, ctypes.POINTER(ctypes.c_void_p)]
    equal_sid = advapi.EqualSid
    equal_sid.argtypes = [ctypes.c_void_p, ctypes.c_void_p]
    valid_sid = advapi.IsValidSid
    valid_sid.argtypes = [ctypes.c_void_p]
    sid_length = advapi.GetLengthSid
    sid_length.argtypes = [ctypes.c_void_p]
    sid_length.restype = wintypes.DWORD
    set_info = advapi.SetNamedSecurityInfoW
    set_info.argtypes = [wintypes.LPWSTR, ctypes.c_int, wintypes.DWORD, ctypes.c_void_p, ctypes.c_void_p, ctypes.c_void_p, ctypes.c_void_p]
    get_info = advapi.GetNamedSecurityInfoW
    get_info.argtypes = [wintypes.LPWSTR, ctypes.c_int, wintypes.DWORD, ctypes.c_void_p, ctypes.c_void_p, ctypes.POINTER(ctypes.c_void_p), ctypes.c_void_p, ctypes.POINTER(ctypes.c_void_p)]
    kernel.LocalFree.argtypes = [ctypes.c_void_p]
    actual = ctypes.c_void_p()
    expected = "D:P(A;OICI;FA;;;" + sid + ")"

    class AclInfo(ctypes.Structure):
        _fields_ = [("AceCount", wintypes.DWORD), ("AclBytesInUse", wintypes.DWORD), ("AclBytesFree", wintypes.DWORD)]

    class AceHeader(ctypes.Structure):
        _fields_ = [("AceType", wintypes.BYTE), ("AceFlags", wintypes.BYTE), ("AceSize", wintypes.WORD)]

    class AllowedAce(ctypes.Structure):
        _fields_ = [("Header", AceHeader), ("Mask", wintypes.DWORD), ("SidStart", wintypes.DWORD)]

    try:
        if not convert(expected, 1, ctypes.byref(descriptor), None):
            raise OSError("Private storage permissions could not be constructed.")
        if not get_dacl(descriptor, ctypes.byref(present), ctypes.byref(acl), ctypes.byref(defaulted)) or not present:
            raise OSError("Private storage permissions could not be constructed.")
        if set_info(str(path), 1, 0x80000004, None, None, acl, None):
            raise OSError("Private storage permissions could not be applied.")
        if get_info(str(path), 1, 4, None, None, None, None, ctypes.byref(actual)):
            raise OSError("Private storage permissions could not be inspected.")
        control, revision = wintypes.WORD(), wintypes.DWORD()
        if not get_control(actual, ctypes.byref(control), ctypes.byref(revision)):
            raise OSError("Private storage permissions could not be inspected.")
        if not (control.value & 0x1000) or not get_dacl(actual, ctypes.byref(present), ctypes.byref(acl), ctypes.byref(defaulted)) or not present or not acl:
            raise OSError("Private storage permissions could not be verified.")
        info = AclInfo()
        if not get_acl_info(acl, ctypes.byref(info), ctypes.sizeof(info), 2) or info.AceCount != 1:
            raise OSError("Private storage permissions could not be verified.")
        ace_ptr = ctypes.c_void_p()
        if not get_ace(acl, 0, ctypes.byref(ace_ptr)) or not ace_ptr:
            raise OSError("Private storage permissions could not be verified.")
        header = ctypes.cast(ace_ptr, ctypes.POINTER(AceHeader)).contents
        sid_offset = AllowedAce.SidStart.offset
        if header.AceSize < sid_offset + 8:
            raise OSError("Private storage permissions could not be verified.")
        sid_ptr = ctypes.c_void_p(ace_ptr.value + sid_offset)
        if not valid_sid(sid_ptr) or sid_length(sid_ptr) > header.AceSize - sid_offset:
            raise OSError("Private storage permissions could not be verified.")
        ace = ctypes.cast(ace_ptr, ctypes.POINTER(AllowedAce)).contents
        expected_sid = ctypes.c_void_p()
        try:
            if (ace.Header.AceType != 0 or ace.Header.AceFlags != 0x03 or ace.Mask != 0x001F01FF
                    or not convert_sid(sid, ctypes.byref(expected_sid))
                    or not equal_sid(sid_ptr, expected_sid)):
                raise OSError("Private storage permissions could not be verified.")
        finally:
            if expected_sid:
                kernel.LocalFree(expected_sid)
    finally:
        for pointer in (actual, descriptor):
            if pointer:
                kernel.LocalFree(pointer)
