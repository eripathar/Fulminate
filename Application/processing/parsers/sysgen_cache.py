"""Atomic sidecar storage for original-PDF facts and optional cleaned derivatives."""
from __future__ import annotations

from contextlib import contextmanager
from dataclasses import dataclass
from decimal import Decimal, InvalidOperation
from hashlib import sha256
import json
import os
from pathlib import Path
import stat
from tempfile import NamedTemporaryFile
from threading import RLock
from typing import Callable, Protocol

from .sysgen_extraction import parser_fingerprint, parser_spec
from .sysgen_record import Cell, CellState, SourceSnapshot, SysGenFacts

SCHEMA_VERSION = 2
MAX_METADATA_BYTES = 128 * 1024
# Fixed stripes bound lock memory while serializing all writes for a source.
_locks = tuple(RLock() for _ in range(64))


@dataclass(frozen=True)
class CacheResult:
    status: str
    facts: SysGenFacts | None = None


class SysGenStore(Protocol):
    def lookup(self, source: Path, snapshot: SourceSnapshot) -> CacheResult: ...
    def publish(self, source: Path, snapshot: SourceSnapshot, facts: SysGenFacts) -> None: ...


def cache_paths(source: Path) -> tuple[Path, Path]:
    clean = source.parent / ".cleaned" / f"{source.stem}_clean.pdf"
    return clean, clean.with_suffix(".pdf.json")


def _safe_paths(source: Path) -> tuple[Path, Path]:
    clean, sidecar = cache_paths(source.resolve())
    for path in (clean.parent, clean, sidecar):
        try:
            info = path.lstat()
        except FileNotFoundError:
            continue
        if stat.S_ISLNK(info.st_mode) or getattr(info, "st_file_attributes", 0) & 0x400:
            raise ValueError("The PDF cache location must be a regular local path.")
    return clean, sidecar


def _lock(source: Path):
    key = str(cache_paths(source.resolve())[1])
    return _locks[hash(os.path.normcase(key)) % len(_locks)]


def _read(path: Path) -> dict:
    with path.open("rb") as stream:
        content = stream.read(MAX_METADATA_BYTES + 1)
    if len(content) > MAX_METADATA_BYTES:
        raise ValueError("The PDF cache record exceeds its size limit.")
    value = json.loads(content)
    if not isinstance(value, dict):
        raise ValueError("Invalid PDF cache record.")
    return value


def _same_source(source: Path, snapshot: SourceSnapshot) -> os.stat_result:
    before = source.stat()
    digest = sha256()
    with source.open("rb") as stream:
        while block := stream.read(1024 * 1024):
            digest.update(block)
    after = source.stat()
    if ((before.st_size, before.st_mtime_ns, before.st_ctime_ns, before.st_ino)
            != (after.st_size, after.st_mtime_ns, after.st_ctime_ns, after.st_ino)
            or digest.hexdigest() != snapshot.sha256):
        raise ValueError("The original PDF changed during preparation.")
    return after


def _metadata(source: Path, snapshot: SourceSnapshot, stamp: os.stat_result) -> dict:
    _, sidecar = cache_paths(source)
    try:
        existing = _read(sidecar)
    except (FileNotFoundError, ValueError):
        existing = {}
    if existing.get("source_sha256") != snapshot.sha256:
        existing = {}
    if existing.get("schema_version") != SCHEMA_VERSION:
        existing.pop("sysgen", None)
    return {**existing, "schema_version": SCHEMA_VERSION, "source_sha256": snapshot.sha256,
            "source_name": source.name, "source_size": stamp.st_size, "source_mtime_ns": stamp.st_mtime_ns}


@contextmanager
def _staged(path: Path):
    path.parent.mkdir(parents=True, exist_ok=True)
    with NamedTemporaryFile(dir=path.parent, prefix=f".{path.name}.", suffix=".tmp", delete=False) as stream:
        temp = Path(stream.name)
    try:
        yield temp
    finally:
        temp.unlink(missing_ok=True)


def _write_json(path: Path, payload: dict, verify: Callable[[], object]) -> None:
    with _staged(path) as temp:
        with temp.open("w", encoding="utf-8") as stream:
            json.dump(payload, stream, indent=2, allow_nan=False)
            stream.write("\n")
            stream.flush()
            os.fsync(stream.fileno())
        verify()
        os.replace(temp, path)


def _encode(snapshot: SourceSnapshot, facts: SysGenFacts) -> dict:
    return {
        "parser": parser_spec(), "parser_fingerprint": parser_fingerprint(),
        "input_kind": "original", "input_sha256": snapshot.sha256, "outcome": facts.outcome,
        "metadata": {"kind": facts.kind, "gstin": facts.gstin, "period": facts.period,
                     "trade_name": facts.trade_name, "arn": facts.arn},
        "rows": {key: [{"state": cell.state.value, "amount": str(cell.amount) if cell.amount is not None else None,
                        "page": cell.page} for cell in row] for key, row in facts.rows.items()},
        "issues": list(facts.issues),
    }


def _decode_cell(raw: dict) -> Cell:
    amount = raw["amount"]
    if amount is not None and not isinstance(amount, str):
        raise ValueError("The cache amount must be a decimal string.")
    return Cell(CellState(raw["state"]), Decimal(amount) if amount is not None else None, raw["page"])


def _decode(payload: dict) -> SysGenFacts:
    metadata = payload["metadata"]
    fields = [metadata[key] for key in ("kind", "gstin", "period", "trade_name", "arn")]
    issues = payload["issues"]
    if not all(isinstance(value, str) for value in fields) or not isinstance(issues, list) or not all(
        isinstance(issue, str) for issue in issues
    ):
        raise ValueError("Invalid extraction metadata.")
    rows = {key: tuple(_decode_cell(cell) for cell in row) for key, row in payload["rows"].items()}
    facts = SysGenFacts(*fields, rows, tuple(issues))
    if facts.kind != "sysgen" or payload["outcome"] != facts.outcome:
        raise ValueError("Invalid extraction outcome.")
    return facts


class JsonSysGenStore:
    def lookup(self, source: Path, snapshot: SourceSnapshot) -> CacheResult:
        try:
            record = _read(_safe_paths(source)[1])
            if record.get("schema_version") != SCHEMA_VERSION or record.get("source_sha256") != snapshot.sha256:
                return CacheResult("stale")
            payload = record.get("sysgen")
            if payload is None:
                return CacheResult("missing")
            if (payload.get("parser_fingerprint") != parser_fingerprint() or payload.get("parser") != parser_spec()
                    or payload.get("input_kind") != "original" or payload.get("input_sha256") != snapshot.sha256):
                return CacheResult("stale")
            return CacheResult("reused", _decode(payload))
        except FileNotFoundError:
            return CacheResult("missing")
        except (AttributeError, KeyError, OSError, TypeError, ValueError, InvalidOperation):
            return CacheResult("invalid")

    def publish(self, source: Path, snapshot: SourceSnapshot, facts: SysGenFacts) -> None:
        if facts.kind != "sysgen":
            raise ValueError("Only SysGen facts can be stored in this cache.")
        source = source.resolve()
        with _lock(source):
            _, sidecar = _safe_paths(source)
            stamp = _same_source(source, snapshot)
            record = _metadata(source, snapshot, stamp)
            record["sysgen"] = _encode(snapshot, facts)
            _write_json(sidecar, record, lambda: _same_source(source, snapshot))


def get_cleaned(
    source: Path, cleaner_fingerprint: str, clean: Callable[[bytes, Path], dict],
) -> tuple[Path, dict]:
    source = source.resolve()
    with _lock(source):
        target, sidecar = _safe_paths(source)
        snapshot = SourceSnapshot.read(source)
        stamp = _same_source(source, snapshot)
        meta = _metadata(source, snapshot, stamp)
        if meta.get("cleaner_fingerprint") == cleaner_fingerprint:
            try:
                if SourceSnapshot.read(target).sha256 == meta.get("cleaned_sha256"):
                    return target, {**meta, "cache": "hit"}
            except FileNotFoundError:
                pass
        with _staged(target) as temp:
            stats = clean(snapshot.content, temp)
            digest = SourceSnapshot.read(temp).sha256
            _same_source(source, snapshot)
            os.replace(temp, target)
        meta.update(stats, cleaner_fingerprint=cleaner_fingerprint, cleaned_sha256=digest, cache="rebuilt")
        _write_json(sidecar, meta, lambda: _same_source(source, snapshot))
        return target, meta


def read_cleaned(source: Path, cleaner_fingerprint: str, clean: Callable[[bytes, Path], dict]) -> tuple[Path, bytes]:
    with _lock(source):
        target, meta = get_cleaned(source, cleaner_fingerprint, clean)
        snapshot = SourceSnapshot.read(target)
        if snapshot.sha256 != meta["cleaned_sha256"]:
            raise ValueError("The cleaned PDF changed while being read.")
        return target, snapshot.content
