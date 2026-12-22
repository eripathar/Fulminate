from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Dict, List, Optional, Tuple

@dataclass
class PeriodValidationResult:
    period: str
    pdf_file: Optional[Path] = None
    zip_file: Optional[Path] = None
    pdf_totals: Dict[str, float] = field(default_factory=dict)
    zip_totals: Dict[str, float] = field(default_factory=dict)
    mismatches: Dict[str, Dict[str, float]] = field(default_factory=dict)
    errors: List[str] = field(default_factory=list)

@dataclass
class ReconciliationSummary:
    results: List[PeriodValidationResult] = field(default_factory=list)

    @property
    def has_errors(self) -> bool:
        return any(r.errors for r in self.results)

    @property
    def has_mismatches(self) -> bool:
        return any(r.mismatches for r in self.results)

@dataclass
class GSTR1ValidationWorkbookSummary:
    matched_rows: int = 0
    mismatch_rows: int = 0
    error_rows: int = 0
    periods_with_mismatches: List[str] = field(default_factory=list)
    periods_with_errors: List[str] = field(default_factory=list)
    periods_missing_pdf: List[str] = field(default_factory=list)
    periods_missing_zip: List[str] = field(default_factory=list)
    periods_needing_review: List[str] = field(default_factory=list)

    @property
    def has_mismatches(self) -> bool:
        return self.mismatch_rows > 0

    @property
    def has_errors(self) -> bool:
        return self.error_rows > 0

@dataclass
class GSTR1ValidationArtifacts:
    metrics: Dict[Tuple[str, str], Dict[str, Optional[float]]] = field(default_factory=dict)
    metadata: Dict[str, Optional[str]] = field(default_factory=dict)
