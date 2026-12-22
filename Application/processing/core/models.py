"""Shared non-service models for the reshaped processing backend."""

from __future__ import annotations

from datetime import datetime
from enum import Enum
from pathlib import Path
from typing import Dict, List, Optional

from pydantic import BaseModel, ConfigDict, Field

from .enums import SourceType, StageEnum, StatusEnum


class ExecutionMode(str, Enum):
    """Execution source selection modes already present in current flows."""

    ASK = "ask"
    AUTO = "auto"
    FILESYSTEM = "filesystem"
    DUCKDB = "duckdb"


class FileRecord(BaseModel):
    """Portable description of one discovered or supplied file."""

    model_config = ConfigDict(extra="forbid")

    file_id: str
    path: Path
    source_type: SourceType
    period: Optional[str] = None
    fy: Optional[str] = None
    gstin: Optional[str] = None
    gstin_folder: Optional[str] = None
    record_source: str = "filesystem"
    parser_hint: Optional[str] = None
    is_split_part: bool = False
    split_group: Optional[str] = None
    metadata: Dict[str, str] = Field(default_factory=dict)


class ParseMetadata(BaseModel):
    """Metadata describing one parser emission."""

    model_config = ConfigDict(extra="forbid")

    file_id: str
    parser_name: str
    parser_version: str
    source_type: SourceType
    record_source: str
    rows_emitted: int = 0
    sections: List[str] = Field(default_factory=list)
    period: Optional[str] = None
    source_locked: bool = False
    warnings: List[str] = Field(default_factory=list)


class RunCard(BaseModel):
    """Stage execution card carried by typed service results."""

    model_config = ConfigDict(extra="forbid")

    stage: StageEnum
    status: StatusEnum = StatusEnum.PENDING
    execution_mode: ExecutionMode = ExecutionMode.ASK
    started_at: Optional[datetime] = None
    finished_at: Optional[datetime] = None
    elapsed_ms: int = 0
    message: str = ""
    counters: Dict[str, int] = Field(default_factory=dict)
    warnings: List[str] = Field(default_factory=list)
