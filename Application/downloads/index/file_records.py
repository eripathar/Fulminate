from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
import secrets
import time
from uuid import UUID


class StaleAvailabilityIndexError(RuntimeError):
    pass


class IndexUnavailableError(RuntimeError):
    def __init__(self, message: str, *, rebuild_required: bool = False) -> None:
        super().__init__(message)
        self.rebuild_required = rebuild_required


@dataclass(frozen=True)
class ClientIndexSnapshot:
    rows: list[tuple]
    revision: str
    sync_state: tuple[bool, datetime | None, str]
    full_scan_complete: bool = False


@dataclass(frozen=True)
class SourceFileRecord:
    file_path: str
    period: str
    column_key: str
    artifact_id: str
    sha256: str
    file_size_bytes: int
    group_complete: bool


@dataclass(frozen=True)
class AvailabilityFileRow:
    file_path: str
    gstin: str
    gstin_folder: str
    fy: str
    period: str
    column_key: str
    return_type: str
    file_format: str
    file_name: str
    file_size_bytes: int
    health_state: str
    is_multipart: bool = False
    part_number: int | None = None
    total_parts: int | None = None
    legacy_file_path: str = ""
    sha256: str = ""
    source: str = "filesystem"


def new_file_id() -> str:
    """UUIDv7 without a dependency (48-bit milliseconds, version, variant, randomness)."""
    milliseconds = time.time_ns() // 1_000_000
    random_bits = secrets.randbits(74)
    value = ((milliseconds & ((1 << 48) - 1)) << 80) | (7 << 76)
    value |= (random_bits >> 62) << 64
    value |= (2 << 62) | (random_bits & ((1 << 62) - 1))
    return str(UUID(int=value))
