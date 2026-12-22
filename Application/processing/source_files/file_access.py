"""Recognize file sharing errors without treating access denied as a lock."""

from contextlib import contextmanager
from pathlib import Path
import sys


FILE_IN_USE_MESSAGE = "The file is currently in use. Close it and try again."
_WINDOWS_LOCK_ERRORS = {32, 33}


class SourceFileInUseError(ValueError):
    def __init__(self) -> None:
        super().__init__(FILE_IN_USE_MESSAGE)


def _is_in_use(path: Path, error: OSError, *, write: bool = False) -> bool:
    code = getattr(error, "winerror", None)
    if code in _WINDOWS_LOCK_ERRORS:
        return True
    if code is not None and (not write or code != 5):
        return False
    if sys.platform != "win32" or not isinstance(error, PermissionError):
        return False

    # Python's CRT open can collapse a sharing violation into EACCES.
    import _winapi

    generic_read = 0x80000000
    generic_write = 0x40000000
    delete = 0x00010000
    share_read_write_delete = 7
    open_existing = 3
    try:
        access = generic_write | delete if write else generic_read
        handle = _winapi.CreateFile(str(path), access, share_read_write_delete,
                                    0, open_existing, 0, 0)
    except OSError as native_error:
        return getattr(native_error, "winerror", None) in _WINDOWS_LOCK_ERRORS
    _winapi.CloseHandle(handle)
    return False


@contextmanager
def report_source_lock(path: Path, *, write: bool = False):
    try:
        yield
    except OSError as error:
        if _is_in_use(path, error, write=write):
            raise SourceFileInUseError() from error
        raise
