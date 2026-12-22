"""Bounded raw reads and short-lived, per-run input snapshots; no database payloads."""
from __future__ import annotations

from contextvars import ContextVar
from contextlib import contextmanager
from dataclasses import dataclass, field
from functools import wraps
import hashlib
import gzip
import bz2
import stat
import tarfile
import io
import inspect
import json
from pathlib import Path, PurePosixPath
import zipfile
import zlib
from Application.processing.source_files.file_access import report_source_lock

# Retain the existing GSTR1 expanded-size ceiling across raw-source readers.
MAX_SOURCE_BYTES = 500 * 1024 * 1024
MAX_ARCHIVE_MEMBERS = 10000
MAX_READ_ATTEMPTS = 2
INDEX_WARNING = "FILE_INDEX_WARNING: Validated original files are being used, but the file index could not be updated. Use Rescan files in Downloads; do not download the saved files again."


@dataclass
class SourceRun:
    files: dict[Path, bytes] = field(default_factory=dict)
    warned: bool = False
    progress: object = None


_run: ContextVar[SourceRun | None] = ContextVar("raw_source_run", default=None)


@contextmanager
def source_bytes(path: Path, content: bytes):
    """Let existing path-based parsers validate the exact bytes being cataloged."""
    parent = _run.get()
    files = dict(parent.files) if parent else {}
    files[Path(path).resolve()] = content
    token = _run.set(SourceRun(files=files, progress=parent.progress if parent else None))
    try:
        yield
    finally:
        _run.reset(token)


def raw_file_run(function):
    if inspect.iscoroutinefunction(function):
        @wraps(function)
        async def async_wrapped(*args, **kwargs):
            if _run.get() is not None:
                return await function(*args, **kwargs)
            arguments = inspect.signature(function).bind_partial(*args, **kwargs).arguments
            token = _run.set(SourceRun(progress=arguments.get("progress_callback")))
            try:
                return await function(*args, **kwargs)
            finally:
                _run.reset(token)
        return async_wrapped
    @wraps(function)
    def wrapped(*args, **kwargs):
        existing = _run.get()
        if existing is not None:
            return function(*args, **kwargs)
        arguments = inspect.signature(function).bind_partial(*args, **kwargs).arguments
        progress = next((arguments.get(name) for name in ("progress_callback", "report_cb", "log_callback", "log_cb") if callable(arguments.get(name))), None)
        token = _run.set(SourceRun(progress=progress))
        try:
            return function(*args, **kwargs)
        finally:
            _run.reset(token)
    return wrapped


def warn_index(progress=None) -> None:
    run = _run.get()
    if run is not None:
        if run.warned:
            return
        run.warned = True
    callback = progress or (run.progress if run else None)
    if callable(callback):
        callback(INDEX_WARNING)


def source_worker(function):
    """Carry the same frozen inputs into existing exporter worker threads."""
    parent = _run.get()
    @wraps(function)
    def wrapped(*args, **kwargs):
        token = _run.set(parent)
        try:
            return function(*args, **kwargs)
        finally:
            _run.reset(token)
    return wrapped


def file_stamp(path: Path) -> tuple[int, int, int]:
    stat = path.stat()
    return stat.st_size, stat.st_mtime_ns, stat.st_ino


def read_source_bytes(path: Path, *, fresh: bool = False) -> bytes:
    path = Path(path).resolve()
    run = _run.get()
    if not fresh and run is not None and path in run.files:
        return run.files[path]
    for _attempt in range(MAX_READ_ATTEMPTS):
        before = file_stamp(path)
        if before[0] > MAX_SOURCE_BYTES:
            raise ArchiveSafetyError("The source file exceeds the supported 500 MB size limit.")
        with report_source_lock(path), path.open("rb") as stream:
            content = stream.read(before[0] + 1)
        if len(content) > MAX_SOURCE_BYTES:
            raise ArchiveSafetyError("The source file exceeds the supported 500 MB size limit.")
        if len(content) == before[0] and before == file_stamp(path):
            if run is not None and not fresh:
                run.files[path] = content
            return content
    raise ValueError("Source files changed while being read. Wait for saving to finish and retry.")


def read_source_set(paths: list[Path]) -> dict[Path, bytes]:
    run = _run.get()
    paths = [Path(path).resolve() for path in paths]
    if run is not None and all(path in run.files for path in paths):
        return {path: run.files[path] for path in paths}
    # Files already selected stay frozen when another return is added to a run.
    frozen = {path: run.files[path] for path in paths if run is not None and path in run.files}
    pending = [path for path in paths if path not in frozen]
    for _attempt in range(MAX_READ_ATTEMPTS):
        before = {path: file_stamp(path) for path in pending}
        content = {path: read_source_bytes(path, fresh=True) for path in pending}
        if all(file_stamp(path) == before[path] for path in pending):
            if run is not None:
                run.files.update(content)
            return {**frozen, **content}
    raise ValueError("The source set changed while being read. Wait for saving to finish and retry.")


def load_source_json(path: Path) -> dict:
    value = json.loads(read_source_bytes(path).decode("utf-8-sig"))
    if not isinstance(value, dict):
        raise ValueError("The return file must contain a JSON object.")
    return value


def content_hash(content: bytes) -> str:
    return hashlib.sha256(content).hexdigest()


class ArchiveSafetyError(ValueError):
    """A rejected source must not become a partial success through a fallback."""


ARCHIVE_CHUNK_BYTES = 64 * 1024
MAX_ARCHIVE_HEADER_BYTES = 1024 * 1024


@dataclass
class ArchiveBudget:
    expanded: int = 0
    members: int = 0

    def consume(self, count: int) -> None:
        self.expanded += count
        if self.expanded > MAX_SOURCE_BYTES:
            raise ArchiveSafetyError("The source archive expands beyond the supported 500 MB limit.")

    def member(self) -> None:
        self.members += 1
        if self.members > MAX_ARCHIVE_MEMBERS:
            raise ArchiveSafetyError("The source archive contains too many files.")


def _safe_archive_name(name: str) -> None:
    name = name.replace("\\", "/")
    if PurePosixPath(name).is_absolute() or ".." in PurePosixPath(name).parts or ":" in name:
        raise ArchiveSafetyError("Unsafe archive member location (unsafe path).")


def validate_archive(content: bytes, *, gstr1: bool = False, _budget: ArchiveBudget | None = None, _depth: int = 0) -> None:
    """Preflight and stream all entries; nested workbooks share the source budget."""
    if len(content) > MAX_SOURCE_BYTES:
        raise ArchiveSafetyError("The source file exceeds the supported 500 MB size limit.")
    if _depth > 1:
        raise ArchiveSafetyError("Nested source archives are not supported.")
    budget = _budget if _budget is not None else ArchiveBudget()
    try:
        with zipfile.ZipFile(io.BytesIO(content)) as archive:
            members = archive.infolist()
            limit = 100 if gstr1 else MAX_ARCHIVE_MEMBERS
            if len(members) > limit:
                raise ArchiveSafetyError("The source archive contains too many files.")
            if sum(member.file_size for member in members) + budget.expanded > MAX_SOURCE_BYTES:
                raise ArchiveSafetyError("The source archive expands beyond the supported 500 MB limit.")
            for member in members:
                budget.member()
                _safe_archive_name(member.filename)
                if member.flag_bits & 1:
                    raise ArchiveSafetyError("Encrypted source archives are not supported.")
                if stat.S_ISLNK(member.external_attr >> 16):
                    raise ArchiveSafetyError("Unsafe archive member type.")
                suffix = Path(member.filename).suffix.lower()
                if suffix in {".zip", ".rar", ".7z", ".tar", ".gz", ".bz2"}:
                    raise ArchiveSafetyError("Nested source archives are not supported.")
            if gstr1 and sum(not member.is_dir() and member.filename.lower().endswith(".json") for member in members) != 1:
                raise ArchiveSafetyError("GSTR1 ZIP must contain exactly one JSON file.")
            for member in members:
                if member.is_dir():
                    continue
                nested = Path(member.filename).suffix.lower() in {".xlsx", ".xls"}
                payload = bytearray() if nested else None
                actual = 0
                with archive.open(member) as stream:
                    while chunk := stream.read(ARCHIVE_CHUNK_BYTES):
                        budget.consume(len(chunk))
                        actual += len(chunk)
                        if payload is not None:
                            payload.extend(chunk)
                if actual != member.file_size:
                    raise ArchiveSafetyError("The source archive member size is invalid.")
                if payload is not None and (payload.startswith(b"PK") or zipfile.is_zipfile(io.BytesIO(payload))):
                    validate_archive(bytes(payload), _budget=budget, _depth=_depth + 1)
    except ArchiveSafetyError:
        raise
    except (zipfile.BadZipFile, RuntimeError, NotImplementedError, EOFError, ValueError, UnicodeError, zlib.error) as exc:
        raise ArchiveSafetyError("The source archive is invalid or unsupported.") from exc


def validated_source_bytes(path: Path) -> bytes:
    content = read_source_bytes(path)
    if content.startswith(b"PK") or zipfile.is_zipfile(io.BytesIO(content)):
        validate_archive(content)
    return content


class _BoundedArchiveReader:
    def __init__(self, stream, budget: ArchiveBudget):
        self.stream, self.budget = stream, budget

    def read(self, size: int = -1) -> bytes:
        remaining = MAX_SOURCE_BYTES - self.budget.expanded
        size = min(size, remaining + 1) if size >= 0 else remaining + 1
        content = self.stream.read(size)
        self.budget.consume(len(content))
        return content


class _BoundedTarInfo(tarfile.TarInfo):
    def _proc_pax(self, archive):
        self._check_header_size()
        return super()._proc_pax(archive)

    def _proc_gnulong(self, archive):
        self._check_header_size()
        return super()._proc_gnulong(archive)

    def _check_header_size(self) -> None:
        if self.size > MAX_ARCHIVE_HEADER_BYTES:
            raise ArchiveSafetyError("The source archive contains oversized metadata.")


def extract_source_tar(path: Path, root: Path) -> None:
    """Extract regular files only, validating all workbooks before callers parse."""
    content = read_source_bytes(path)
    budget = ArchiveBudget()
    buffer = io.BytesIO(content)
    stream = gzip.GzipFile(fileobj=buffer) if content.startswith(b"\x1f\x8b") else bz2.BZ2File(buffer) if content.startswith(b"BZh") else buffer
    reader = _BoundedArchiveReader(stream, budget)
    try:
        with tarfile.open(fileobj=reader, mode="r|", tarinfo=_BoundedTarInfo) as archive:
            while (member := archive.next()) is not None:
                budget.member()
                _safe_archive_name(member.name)
                if not (member.isdir() or member.isreg()) or member.issparse():
                    raise ArchiveSafetyError("Unsafe archive member type.")
                target = (root / member.name).resolve()
                if target != root and root not in target.parents:
                    raise ArchiveSafetyError("Unsafe archive member location.")
                if member.size > MAX_SOURCE_BYTES:
                    raise ArchiveSafetyError("The source archive expands beyond the supported 500 MB limit.")
                if member.isdir():
                    target.mkdir(parents=True, exist_ok=True)
                else:
                    target.parent.mkdir(parents=True, exist_ok=True)
                    source = archive.extractfile(member)
                    if source is None:
                        raise ArchiveSafetyError("The source archive member cannot be read.")
                    with source, target.open("wb") as output:
                        while chunk := source.read(ARCHIVE_CHUNK_BYTES):
                            output.write(chunk)
                    if target.suffix.lower() in {".xlsx", ".xls"}:
                        payload = target.read_bytes()
                        if payload.startswith(b"PK") or zipfile.is_zipfile(io.BytesIO(payload)):
                            validate_archive(payload, _budget=budget, _depth=1)
                    elif target.suffix.lower() in {".zip", ".rar", ".7z", ".tar", ".gz", ".bz2"}:
                        raise ArchiveSafetyError("Nested source archives are not supported.")
                archive.members.clear()
        # Account for trailing compressed content, not only yielded TAR members.
        while reader.read(ARCHIVE_CHUNK_BYTES):
            pass
    except ArchiveSafetyError:
        raise
    except (tarfile.TarError, EOFError, OSError, ValueError, zlib.error) as exc:
        raise ArchiveSafetyError("The source archive is invalid or unsupported.") from exc
    finally:
        stream.close()
