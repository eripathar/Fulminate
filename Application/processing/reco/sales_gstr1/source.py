from __future__ import annotations

from dataclasses import dataclass
from Application.processing.source_files.read_files import raw_file_run
from pathlib import Path
from typing import Callable

from Application.path_layout import raw_return_type_dir
from Application.processing.clients.folders import extract_gstin_from_folder
from Application.processing.ingestion.periods import period_to_fy
from Application.processing.reco.common.gstr1_files import flatten_gstr1_file, validate_gstr1_file
from Application.processing.reco.common.missing_periods import MissingPeriodDownloadPlan, build_missing_period_download_plan
from Application.processing.reco.gstr1_ewb_einv.models import RecoInputError

_GSTR1_SECTIONS = {"B2B", "B2CL", "CDNR", "CDNUR", "EXP"}


@dataclass(frozen=True)
class Gstr1SourceResolution:
    rows: list[dict[str, object]]
    raw_rows: list[dict[str, object]]
    source_description: str
    missing_period_plan: MissingPeriodDownloadPlan | None = None


@raw_file_run
def resolve_gstr1_source(
    *,
    base_dir: Path,
    gstin_folder: str,
    periods: list[str],
    progress_callback: Callable[[str], None] | None = None,
    allow_missing_periods: bool = False,
    manual_paths: list[Path] | None = None,
) -> Gstr1SourceResolution:
    expected_gstin = extract_gstin_from_folder(gstin_folder)
    manual_by_period = _index_manual_sources(manual_paths or [], expected_gstin=expected_gstin)
    from Application.processing.source_files.select_files import select_files
    selected = select_files(base_dir, gstin_folder, periods, "GSTR1", "json", progress_callback=progress_callback)
    period_has_source: dict[str, bool] = {}
    section_rows: list[dict[str, object]] = []
    raw_rows: list[dict[str, object]] = []

    for period in periods:
        file_path = manual_by_period.get(period)
        is_manual = file_path is not None
        if file_path is None:
            candidates = selected.files.get(period, [])
            file_path = candidates[0] if candidates else None
        if file_path is None:
            period_has_source[period] = False
            continue
        period_has_source[period] = True
        if progress_callback:
            source_label = "manual override" if is_manual else "downloads"
            progress_callback(f"GSTR1 Sales Reco: Loading validated return from {source_label}...")
        try:
            rows = flatten_gstr1_file(file_path)
        except Exception as exc:
            raise RecoInputError(source_type="GSTR-1", filename=file_path.name, reason=str(exc) or type(exc).__name__) from exc
        current_rows = [row for row in rows if str(row.get("period") or "").strip() == period]
        source_origin = "Manual override" if is_manual else "Downloads"
        raw_rows.extend({**row, "source_file": file_path.name, "source_origin": source_origin} for row in current_rows)
        section_rows.extend(
            {**row, "source_file": file_path.name, "source_origin": source_origin}
            for row in current_rows
            if str(row.get("section") or "").strip().upper() in _GSTR1_SECTIONS
        )

    missing_period_plan = build_missing_period_download_plan(
        selected_periods=periods,
        period_has_source=period_has_source,
        payload_label="GSTR1 ZIP",
        return_label="GSTR1",
    )
    if missing_period_plan is not None and not allow_missing_periods:
        return Gstr1SourceResolution(
            rows=[],
            raw_rows=[],
            source_description=_source_description(manual_by_period),
            missing_period_plan=missing_period_plan,
        )
    return Gstr1SourceResolution(
        rows=section_rows,
        raw_rows=raw_rows,
        source_description=_source_description(manual_by_period),
        missing_period_plan=missing_period_plan,
    )


def _find_latest_gstr1_period_file(*, folder: Path, period: str, expected_gstin: str) -> Path | None:
    """Use validated file metadata, never date-like text in a filename, to resolve GSTR-1."""
    if not folder.exists():
        return None
    candidates: list[Path] = []
    for candidate in folder.iterdir():
        if not candidate.is_file() or candidate.suffix.lower() not in {".zip", ".json"}:
            continue
        try:
            metadata = validate_gstr1_file(candidate)
        except ValueError:
            continue
        if (
            str(metadata.gstin or "").strip().upper() == expected_gstin
            and str(metadata.period or "").strip() == period
        ):
            candidates.append(candidate)
    return max(candidates, key=lambda candidate: candidate.stat().st_mtime) if candidates else None


def _index_manual_sources(paths: list[Path], *, expected_gstin: str) -> dict[str, Path]:
    indexed: dict[str, Path] = {}
    seen_paths: set[Path] = set()
    for raw_path in paths:
        path = Path(raw_path).resolve()
        if path in seen_paths:
            continue
        seen_paths.add(path)
        try:
            metadata = validate_gstr1_file(path)
        except Exception as exc:
            raise RecoInputError(source_type="GSTR-1", filename=path.name, reason=str(exc) or type(exc).__name__) from exc
        file_gstin = str(metadata.gstin or "").strip().upper()
        if file_gstin != expected_gstin:
            raise ValueError(f"{path.name} belongs to GSTIN {file_gstin}, not selected GSTIN {expected_gstin}")
        period = str(metadata.period or "").strip()
        existing = indexed.get(period)
        if existing is None or path.stat().st_mtime > existing.stat().st_mtime:
            indexed[period] = path
    return indexed


def _source_description(manual_by_period: dict[str, Path]) -> str:
    return "manual override + filesystem" if manual_by_period else "filesystem"
