"""Core enums for the reshaped processing backend."""

from __future__ import annotations

from enum import Enum


class SourceType(str, Enum):
    """Canonical processing source types observed in the current backend."""

    GSTR1 = "gstr1"
    GSTR2B = "gstr2b"
    GSTR3B = "gstr3b"
    EWB = "ewb"
    EINVOICE = "einvoice"
    PURCHASE_REGISTER = "purchase_register"
    UNKNOWN = "unknown"


class StageEnum(str, Enum):
    """Top-level processing stages locked by the reshape plan."""

    INGESTION = "ingestion"
    PARSE = "parse"
    CONSO = "conso"
    VALIDATION = "validation"
    RECO = "reco"
    EXPORT = "export"


class StatusEnum(str, Enum):
    """Generic service and stage execution status."""

    PENDING = "pending"
    RUNNING = "running"
    AWAITING_INPUT = "awaiting_input"
    SUCCESS = "success"
    FAILED = "failed"
    PARTIAL = "partial"
    SKIPPED = "skipped"


class DocType(str, Enum):
    """Document identity types shared across comparison-oriented stages."""

    INVOICE = "invoice"
    CREDIT_NOTE = "credit_note"
    DEBIT_NOTE = "debit_note"
    ADVANCE = "advance"
    AMENDMENT = "amendment"
    SUMMARY = "summary"
    UNKNOWN = "unknown"
