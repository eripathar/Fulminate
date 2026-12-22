from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Dict, List, Tuple


@dataclass
class LoadedData:
    g1_rows: List[dict]
    ewb_rows: List[dict]
    einv_rows: List[dict]
    g1_source: str
    ewb_source: str
    einv_source: str


@dataclass
class RecoOutput:
    full_reco_rows: List[dict]
    g1_raw_rows: List[dict]
    ewb_raw_rows: List[dict]
    einv_raw_rows: List[dict]
    hsn_reco_rows: List[dict]
    counts_by_status: Dict[str, int] = field(default_factory=dict)
    g1_count: int = 0
    ewb_count: int = 0
    einv_count: int = 0
    matched_count: int = 0
    ewb_missing_count: int = 0
    ewb_below_threshold_count: int = 0
    ewb_voluntary_count: int = 0
    g1_only_count: int = 0
    ewb_only_count: int = 0
    einv_only_count: int = 0


@dataclass(frozen=True)
class ResolvedRecoSources:
    g1_source: Path | tuple[Path, ...] | None
    ewb_source: Path | tuple[Path, ...] | None
    einv_source: Path | tuple[Path, ...] | None
    present_sources: Tuple[str, ...]
    missing_sources: Tuple[str, ...]


class MissingRecoSourcesError(RuntimeError):
    def __init__(self, resolved: ResolvedRecoSources) -> None:
        self.resolved = resolved
        missing = ", ".join(resolved.missing_sources) or "unknown"
        super().__init__(f"Missing required reconciliation sources: {missing}")

    @property
    def resolved_sources(self) -> ResolvedRecoSources:
        return self.resolved


class RecoInputError(RuntimeError):
    """A reconciliation source could not be read without losing data."""

    def __init__(self, *, source_type: str, filename: str, reason: str, row_number: int | None = None) -> None:
        self.source_type = str(source_type)
        self.filename = str(filename)
        self.reason = str(reason)
        self.row_number = row_number
        location = f", row {row_number}" if row_number is not None else ""
        super().__init__(f"{self.source_type} input '{self.filename}' could not be used{location}: {self.reason}")

    def diagnostic(self) -> dict[str, object]:
        return {"source_type": self.source_type, "filename": self.filename, "row_number": self.row_number, "reason": self.reason}


@dataclass(frozen=True)
class GSTR1EwbEInvRecoRunResult:
    out_path: Path
    reco: RecoOutput
    present_sources: Tuple[str, ...]
    missing_sources: Tuple[str, ...]


_SOURCE_G1 = "GSTR1"
_SOURCE_EWB = "EWB"
_SOURCE_EINV = "EINV"
