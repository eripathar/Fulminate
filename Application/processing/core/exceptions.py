"""Core exception types for stage-scoped backend failures."""

from __future__ import annotations

from typing import Any, Dict, Optional

from .enums import StageEnum


class BackendBaseError(Exception):
    """Base exception carrying stage and machine-readable metadata."""

    default_stage: Optional[StageEnum] = None

    def __init__(
        self,
        message: str,
        *,
        stage: Optional[StageEnum] = None,
        reason_code: Optional[str] = None,
        details: Optional[Dict[str, Any]] = None,
    ) -> None:
        super().__init__(message)
        self.message = message
        self.stage = stage or self.default_stage
        self.reason_code = reason_code
        self.details = details or {}


class ParseError(BackendBaseError):
    default_stage = StageEnum.PARSE


class ConsoError(BackendBaseError):
    default_stage = StageEnum.CONSO


class ValidationError(BackendBaseError):
    default_stage = StageEnum.VALIDATION


class RecoError(BackendBaseError):
    default_stage = StageEnum.RECO


class ExportError(BackendBaseError):
    default_stage = StageEnum.EXPORT


class IngestionError(BackendBaseError):
    default_stage = StageEnum.INGESTION


class StageIsolationError(BackendBaseError):
    """Raised when a stage crosses a locked boundary in the target design."""

