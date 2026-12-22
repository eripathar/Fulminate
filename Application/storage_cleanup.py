"""Delete managed trees without following links or racing directory redirects."""
from __future__ import annotations

import ctypes
import os
import shutil
from contextlib import ExitStack, contextmanager
from pathlib import Path

from Application.storage_paths import check_no_links, checked_path


@contextmanager
def _windows_handle(path: Path, *, deleting: bool = False):
    from ctypes import wintypes
    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    create = kernel.CreateFileW
    create.argtypes = [wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD, ctypes.c_void_p,
                       wintypes.DWORD, wintypes.DWORD, wintypes.HANDLE]
    create.restype = wintypes.HANDLE
    close = kernel.CloseHandle
    close.argtypes = [wintypes.HANDLE]
    info = kernel.GetFileInformationByHandleEx
    info.argtypes = [wintypes.HANDLE, ctypes.c_int, ctypes.c_void_p, wintypes.DWORD]
    # Ancestors are opened without FILE_SHARE_DELETE: they cannot be replaced
    # while a child is inspected or removed. Open reparse points themselves.
    handle = create(str(path), 0x81 | (0x10000 if deleting else 0),
                    7 if deleting else 3, None, 3, 0x02200000, None)
    if handle == ctypes.c_void_p(-1).value:
        raise ctypes.WinError(ctypes.get_last_error())
    try:
        attributes = (wintypes.DWORD * 2)()
        if not info(handle, 9, attributes, ctypes.sizeof(attributes)):
            raise ctypes.WinError(ctypes.get_last_error())
        if attributes[0] & 0x400:
            raise ValueError("Linked cleanup paths are not supported.")
        yield handle
    finally:
        close(handle)


def _delete_handle(path: Path) -> None:
    from ctypes import wintypes
    with _windows_handle(path, deleting=True) as handle:
        kernel = ctypes.WinDLL("kernel32", use_last_error=True)
        delete = kernel.SetFileInformationByHandle
        delete.argtypes = [wintypes.HANDLE, ctypes.c_int, ctypes.c_void_p, wintypes.DWORD]
        disposition = wintypes.BOOL(1)
        if not delete(handle, 4, ctypes.byref(disposition), ctypes.sizeof(disposition)):
            raise ctypes.WinError(ctypes.get_last_error())


@contextmanager
def pinned_directory(path: Path):
    check_no_links(path)
    if os.name != "nt":
        yield
        return
    with ExitStack() as stack:
        for ancestor in reversed((path, *path.parents)):
            if ancestor.exists():
                stack.enter_context(_windows_handle(ancestor))
        yield


def _windows_tree(path: Path) -> None:
    with _windows_handle(path):
        for child in path.iterdir():
            # Inspection while parent is pinned; the opened child handle is
            # checked again and deleting a file acts on that exact handle.
            check_no_links(child)
            if child.is_dir():
                _windows_tree(child)
            else:
                _delete_handle(child)
    _delete_handle(path)


def remove_tree(path: Path, *, boundary: Path, ignore_errors: bool = False) -> None:
    try:
        boundary = Path(boundary).absolute()
        target = checked_path(boundary, str(Path(path).absolute().relative_to(boundary)))
        if target == boundary:
            raise ValueError("Cannot remove the storage boundary.")
        if not target.exists():
            return
        with pinned_directory(target.parent):
            if os.name == "nt":
                _windows_tree(target)
            else:
                if not shutil.rmtree.avoids_symlink_attacks:
                    raise OSError("Safe directory cleanup is unavailable.")
                shutil.rmtree(target)
    except (OSError, ValueError):
        if not ignore_errors:
            raise
