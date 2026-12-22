"""Phase 1 processing core package.

This package is intentionally additive. It defines the locked backend enums,
exceptions, models, and contracts without changing any existing processing
entrypoint imports yet.
"""

from .contracts import (
    ArtifactRef,
    ConsoRequest,
    ConsoResult,
    ExportRequest,
    ExportResult,
    ParseRequest,
    ParseResult,
    RecoRequest,
    RecoResult,
    ServiceResult,
    ValidationRequest,
    ValidationResult,
)
from .enums import DocType, SourceType, StageEnum, StatusEnum
from .exceptions import (
    BackendBaseError,
    ConsoError,
    ExportError,
    IngestionError,
    ParseError,
    RecoError,
    StageIsolationError,
    ValidationError,
)
from .models import ExecutionMode, FileRecord, ParseMetadata, RunCard

__all__ = [
    "ArtifactRef",
    "BackendBaseError",
    "ConsoError",
    "ConsoRequest",
    "ConsoResult",
    "DocType",
    "ExecutionMode",
    "ExportError",
    "ExportRequest",
    "ExportResult",
    "FileRecord",
    "IngestionError",
    "ParseError",
    "ParseMetadata",
    "ParseRequest",
    "ParseResult",
    "RecoError",
    "RecoRequest",
    "RecoResult",
    "RunCard",
    "ServiceResult",
    "SourceType",
    "StageEnum",
    "StageIsolationError",
    "StatusEnum",
    "ValidationError",
    "ValidationRequest",
    "ValidationResult",
]
