"""Export-related actions.

Handles consolidation export for GSTR1, GSTR2B, GSTR3B.
"""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path
from typing import TYPE_CHECKING, Callable, Dict, List, Optional

from Application.processing.ingestion.periods import period_to_fy

if TYPE_CHECKING:
    pass


@dataclass
class ExportRequest:
    """Request parameters for export/consolidation operation."""
    gstin_folder: str
    output_dir: str
    from_period: str  # MMYYYY format
    to_period: str    # MMYYYY format
    # Selection flags
    export_gstr1: bool = True
    export_gstr2b: bool = True
    export_gstr3b: bool = True
    # Validation flags
    validate_gstr1: bool = False
    validate_gstr2b: bool = False
    validate_gstr3b: bool = False
    # Output options
    colorful: bool = True


@dataclass
class ExportProgress:
    """Progress update for export operation."""
    message: str
    current_return: str = ""
    completed: int = 0
    total: int = 0


@dataclass
class ExportResult:
    """Result of an export operation."""
    success: bool
    message: str = ""
    output_file: str = ""
    validation_results: Dict[str, str] = field(default_factory=dict)
    errors: List[str] = field(default_factory=list)


class ExportActions:
    """Wrapper for export/consolidation operations."""

    def __init__(
        self,
        progress_callback: Optional[Callable[[ExportProgress], None]] = None,
    ):
        self._progress_callback = progress_callback or (lambda _: None)

    @staticmethod
    def _build_period_range(from_period: str, to_period: str) -> List[str]:
        """Return inclusive MMYYYY periods between two MMYYYY inputs."""
        start = str(from_period or "").strip()
        end = str(to_period or "").strip()
        if len(start) != 6 or len(end) != 6 or not start.isdigit() or not end.isdigit():
            return []

        sm, sy = int(start[:2]), int(start[2:])
        em, ey = int(end[:2]), int(end[2:])
        if not (1 <= sm <= 12 and 1 <= em <= 12):
            return []

        periods: List[str] = []
        current_month, current_year = sm, sy
        end_key = (ey, em)

        while (current_year, current_month) <= end_key:
            periods.append(f"{current_month:02d}{current_year}")
            if current_month == 12:
                current_month = 1
                current_year += 1
            else:
                current_month += 1
        return periods

    def run_consolidation(self, request: ExportRequest) -> ExportResult:
        """Run GSTR consolidation export.

        Args:
            request: Export request parameters.

        Returns:
            ExportResult with summary.
        """
        from Application.processing.exporters.returns.returns_export import export_returns

        errors: List[str] = []
        output_files: List[str] = []
        validation_results: Dict[str, str] = {}

        try:
            gstin_path = os.path.join(request.output_dir, request.gstin_folder)
            if not os.path.isdir(gstin_path):
                return ExportResult(
                    success=False,
                    message=f"Client folder not found: {request.gstin_folder}",
                )

            periods = self._build_period_range(request.from_period, request.to_period)
            if not periods:
                return ExportResult(
                    success=False,
                    message="Invalid period range",
                )

            selected_return_types: List[str] = []
            if request.export_gstr1:
                selected_return_types.append("GSTR1")
            if request.export_gstr2b:
                selected_return_types.append("GSTR2B")
            if request.export_gstr3b:
                selected_return_types.append("GSTR3B")

            total = len(selected_return_types)
            self._progress_callback(ExportProgress(
                message="Running consolidation export...",
                current_return=", ".join(selected_return_types),
                completed=0,
                total=total,
            ))

            try:
                created = export_returns(
                    base_dir=Path(request.output_dir),
                    gstin_folder=request.gstin_folder,
                    periods=periods,
                    return_types=selected_return_types,
                    progress_callback=lambda msg: self._progress_callback(ExportProgress(
                        message=msg,
                        current_return=", ".join(selected_return_types),
                        completed=0,
                        total=total,
                    )),
                )
                output_files = [str(path) for path in created]
            except Exception as e:
                errors.append(str(e))

            return ExportResult(
                success=len(errors) == 0,
                message="Export completed" if not errors else f"Export completed with {len(errors)} error(s)",
                output_file=output_files[0] if output_files else "",
                validation_results=validation_results,
                errors=errors,
            )

        except Exception as e:
            return ExportResult(
                success=False,
                message=f"Export error: {str(e)}",
                errors=[str(e)],
            )
