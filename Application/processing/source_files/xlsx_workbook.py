"""Open uploaded XLSX workbooks independently of their filename."""
from asyncio import CancelledError
from contextlib import contextmanager
from contextvars import ContextVar
import errno
import os
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
from typing import BinaryIO
from xml.parsers.expat import ParserCreate
from zlib import error as ZlibError
from zipfile import BadZipFile, ZipFile

from .file_access import report_source_lock
from .read_files import MAX_ARCHIVE_MEMBERS, MAX_SOURCE_BYTES

_MAX_MANIFEST_BYTES = 1024 * 1024
XLSX_INPUT_SUFFIXES = frozenset({".xlsx", ".xls"})
INVALID_XLSX_MESSAGE = "Select a readable .xlsx workbook. If this is an old .xls file, save it as .xlsx and try again."
export_staging_callback = ContextVar("export_staging_callback", default=None)


class InvalidXlsxError(ValueError):
    def __init__(self):
        super().__init__(INVALID_XLSX_MESSAGE)


@contextmanager
def open_xlsx_stream(stream: BinaryIO, *, data_only: bool = True):
    from openpyxl import load_workbook
    from openpyxl.packaging.manifest import Manifest
    from openpyxl.utils.exceptions import InvalidFileException
    from openpyxl.xml.constants import XLSX
    from openpyxl.xml.functions import fromstring

    try:
        with ZipFile(stream) as archive:
            entries = archive.infolist()
            if len(entries) > MAX_ARCHIVE_MEMBERS or sum(item.file_size for item in entries) > MAX_SOURCE_BYTES:
                raise InvalidXlsxError()
            with archive.open("[Content_Types].xml") as manifest_file:
                contents = manifest_file.read(_MAX_MANIFEST_BYTES + 1)
            if len(contents) > _MAX_MANIFEST_BYTES or not Manifest.from_tree(fromstring(contents)).find(XLSX):
                raise InvalidXlsxError()
        stream.seek(0)
        book = load_workbook(stream, read_only=True, data_only=data_only, keep_links=False)
        if not book.worksheets:
            book.close()
            raise InvalidXlsxError()
    except InvalidXlsxError:
        raise
    except (BadZipFile, InvalidFileException, KeyError, ValueError, TypeError,
            SyntaxError, RuntimeError, EOFError, ZlibError) as exc:
        raise InvalidXlsxError() from exc
    try:
        yield book
    finally:
        book.close()


@contextmanager
def open_xlsx(path: Path, *, data_only: bool = True):
    with report_source_lock(path), path.open("rb") as source:
        with open_xlsx_stream(source, data_only=data_only) as book:
            yield book


def xlsx_sheet_names(path: Path) -> list[str]:
    with open_xlsx(path) as book:
        return [sheet.title for sheet in book.worksheets]


class WorkbookValidationError(ValueError):
    """An export could not be read or is missing required worksheets."""


def validate_export_workbook(path: Path, *, expected_sheets=(), stop_callback=None) -> None:
    from openpyxl import load_workbook

    try:
        with ZipFile(path) as archive:
            for entry in archive.infolist():
                with archive.open(entry) as member:
                    parser = ParserCreate() if entry.filename.startswith("xl/worksheets/") and entry.filename.endswith(".xml") else None
                    # Parse the full worksheet while reading all members through their ZIP CRC checks.
                    _check_export_cancelled(stop_callback)
                    while chunk := member.read(1024 * 1024):
                        if parser is not None:
                            parser.Parse(chunk, False)
                        _check_export_cancelled(stop_callback)
                    if parser is not None:
                        parser.Parse(b"", True)
        workbook = load_workbook(path, read_only=True, keep_links=False)
        try:
            names = set(workbook.sheetnames)
        finally:
            workbook.close()
    except Exception as exc:
        raise WorkbookValidationError("The output workbook is missing or unreadable.") from exc
    if not names:
        raise WorkbookValidationError("The output workbook has no worksheets.")
    if missing := set(expected_sheets) - names:
        raise WorkbookValidationError("The output workbook is missing worksheets: " + ", ".join(sorted(missing)) + ".")


@contextmanager
def staged_export_workbook(destination: Path, *, expected_sheets, stop_callback=None):
    """Publish a closed, validated workbook on the destination filesystem."""
    destination = Path(destination)
    register = export_staging_callback.get()
    replace_existing = register is None and destination.exists()
    with TemporaryDirectory(prefix=".reco-export-", dir=destination.parent) as staging:
        staged = Path(staging) / destination.name
        if register is not None:
            register(staged, published=False)
        yield staged
        _check_export_cancelled(stop_callback)
        validate_export_workbook(staged, expected_sheets=expected_sheets, stop_callback=stop_callback)
        if register is not None:
            register(destination, published=False, staged_workbook=staged)
        _check_export_cancelled(stop_callback)
        if replace_existing:
            staged.replace(destination)
        else:
            publish_new_workbook(staged, destination)
        if register is not None:
            register(destination, published=True)


def _check_export_cancelled(stop_callback):
    if stop_callback and stop_callback():
        raise CancelledError("Reconciliation cancelled.")


def publish_new_workbook(staged: Path, destination: Path) -> None:
    try:
        os.link(staged, destination)
        return
    except OSError as exc:
        if exc.errno not in {errno.EOPNOTSUPP, errno.ENOSYS, errno.EXDEV, errno.EPERM} and getattr(
            exc, "winerror", None
        ) not in {1, 50, 120}:
            raise

    if os.name == "nt":
        # Windows rename refuses an existing destination.
        os.rename(staged, destination)
    elif sys.platform == "linux":
        _linux_rename_new_file(staged, destination)
    else:
        raise OSError(errno.EOPNOTSUPP, "This filesystem does not support safe workbook publication.")


def _linux_rename_new_file(staged: Path, destination: Path) -> None:
    import ctypes

    at_fdcwd = -100
    rename_noreplace = 1
    rename = getattr(ctypes.CDLL(None, use_errno=True), "renameat2", None)
    if rename is None:
        raise OSError(errno.ENOSYS, "Safe workbook rename is unavailable.")
    rename.argtypes = [ctypes.c_int, ctypes.c_char_p, ctypes.c_int, ctypes.c_char_p, ctypes.c_uint]
    rename.restype = ctypes.c_int
    if rename(at_fdcwd, os.fsencode(staged), at_fdcwd, os.fsencode(destination), rename_noreplace) != 0:
        code = ctypes.get_errno()
        raise OSError(code, os.strerror(code), destination)
