"""PDF merge helpers for downloaded GST return PDFs."""

from __future__ import annotations

from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Sequence

from Application.business_rules.period_rules import format_period_segments
from Application.path_layout import consos_dir
from Application.processing.pdf_merge_support import (
    combined_output_path as _combined_output_path,
    combined_return_priority as _combined_return_priority,
    find_latest_pdf_files as _find_latest_pdf_files,
    merge_config as _merge_config,
    merge_output_path as _merge_output_path,
    normalize_periods as _normalize_periods,
)


@dataclass(frozen=True)
class PdfMergeFile:
    period: str
    path: str
    size_bytes: int
    modified_at: float
    page_count: int = 0


@dataclass(frozen=True)
class PdfMergeMissingPlan:
    missing_periods: list[str]
    labels: str
    payload: dict[str, list[str]]
    return_label: str
    browser_downloads: list[tuple[str, str]]


@dataclass(frozen=True)
class PdfMergeResult:
    status: str
    return_type: str
    format_type: str
    requested_periods: list[str]
    merged_periods: list[str]
    missing_periods: list[str]
    output_path: str | None
    included_files: list[PdfMergeFile]
    page_count: int
    message: str
    missing_period_plan: PdfMergeMissingPlan | None = None
    error: str | None = None

    def to_dict(self) -> dict[str, object]:
        return asdict(self)


@dataclass(frozen=True)
class PdfMergeGroup:
    return_type: str
    format_type: str
    periods: list[str]


@dataclass(frozen=True)
class CombinedPdfMergeResult:
    status: str
    output_path: str | None
    requested_periods: list[str]
    merged_groups: list[PdfMergeResult]
    included_files: list[PdfMergeFile]
    page_count: int
    message: str
    error: str | None = None

    def to_dict(self) -> dict[str, object]:
        return {
            "status": self.status,
            "output_path": self.output_path,
            "requested_periods": list(self.requested_periods),
            "merged_groups": [group.to_dict() for group in self.merged_groups],
            "included_files": [asdict(item) for item in self.included_files],
            "page_count": self.page_count,
            "message": self.message,
            "error": self.error,
        }


def prepare_pdf_merge(
    *,
    base_dir: Path | str,
    gstin_folder: str,
    periods: Sequence[str],
    return_type: str,
    format_type: str = "pdf",
) -> PdfMergeResult:
    config = _merge_config(return_type, format_type)
    sorted_periods = _normalize_periods(periods)
    files = _find_latest_pdf_files(
        base_dir=Path(base_dir),
        gstin_folder=gstin_folder,
        periods=sorted_periods,
        return_type=str(return_type).upper(),
        format_type=str(format_type).lower(),
    )
    missing = [period for period in sorted_periods if period not in files]
    included = [_file_record(period, files[period]) for period in sorted_periods if period in files]
    plan = _missing_plan(config, missing)

    if missing:
        return _result(
            status="missing_periods",
            return_type=str(return_type).upper(),
            format_type=str(format_type).lower(),
            requested_periods=sorted_periods,
            merged_periods=[item.period for item in included],
            missing_periods=missing,
            included_files=included,
            message=f"Missing {config['return_label']} for {format_period_segments(missing)}",
            missing_period_plan=plan,
        )

    return _result(
        status="ready",
        return_type=str(return_type).upper(),
        format_type=str(format_type).lower(),
        requested_periods=sorted_periods,
        merged_periods=[item.period for item in included],
        included_files=included,
        message=f"Ready to merge {len(included)} {config['return_label']} PDF(s)",
    )


def merge_return_pdfs(
    *,
    base_dir: Path | str,
    gstin_folder: str,
    periods: Sequence[str],
    return_type: str,
    format_type: str = "pdf",
    allow_missing_periods: bool = False,
    overwrite: bool = False,
) -> PdfMergeResult:
    config = _merge_config(return_type, format_type)
    prepared = prepare_pdf_merge(
        base_dir=base_dir,
        gstin_folder=gstin_folder,
        periods=periods,
        return_type=return_type,
        format_type=format_type,
    )
    if prepared.missing_periods and not allow_missing_periods:
        return prepared
    if not prepared.included_files:
        return _result(
            status="failed",
            return_type=prepared.return_type,
            format_type=prepared.format_type,
            requested_periods=prepared.requested_periods,
            missing_periods=prepared.missing_periods,
            message=f"No {config['return_label']} PDF files available to merge",
            missing_period_plan=prepared.missing_period_plan,
            error="No source PDFs found",
        )

    output_path = _merge_output_path(
        output_dir=consos_dir(Path(base_dir), gstin_folder),
        periods=prepared.requested_periods,
        return_type=prepared.return_type,
        format_type=prepared.format_type,
        overwrite=overwrite,
    )

    from pypdf import PdfReader, PdfWriter

    writer = PdfWriter()
    included: list[PdfMergeFile] = []
    total_pages = 0

    try:
        for item in prepared.included_files:
            path = Path(item.path)
            reader = PdfReader(str(path), strict=False)
            page_count = len(reader.pages)
            if page_count <= 0:
                raise ValueError(f"{path.name} has no pages")
            writer.append(reader, import_outline=False)
            total_pages += page_count
            included.append(
                PdfMergeFile(
                    period=item.period,
                    path=item.path,
                    size_bytes=item.size_bytes,
                    modified_at=item.modified_at,
                    page_count=page_count,
                )
            )
    except Exception as exc:
        return _result(
            status="failed",
            return_type=prepared.return_type,
            format_type=prepared.format_type,
            requested_periods=prepared.requested_periods,
            merged_periods=[item.period for item in included],
            missing_periods=prepared.missing_periods,
            included_files=included,
            page_count=total_pages,
            message=f"{config['return_label']} PDF merge failed before writing output",
            missing_period_plan=prepared.missing_period_plan,
            error=str(exc),
        )

    output_path.parent.mkdir(parents=True, exist_ok=True)
    with output_path.open("wb") as handle:
        writer.write(handle)

    return _result(
        status="success",
        return_type=prepared.return_type,
        format_type=prepared.format_type,
        requested_periods=prepared.requested_periods,
        merged_periods=[item.period for item in included],
        missing_periods=prepared.missing_periods,
        output_path=str(output_path),
        included_files=included,
        page_count=total_pages,
        message=f"Merged {len(included)} PDF(s) into {output_path.name}",
        missing_period_plan=prepared.missing_period_plan,
    )


def merge_available_return_pdfs(
    *,
    base_dir: Path | str,
    gstin_folder: str,
    periods: Sequence[str],
    overwrite: bool = False,
) -> CombinedPdfMergeResult:
    """Merge available GSTR1, normal GSTR3B, and TDS/TCS PDFs into one chronological PDF."""
    requested_periods = _normalize_periods(periods)
    groups = (
        PdfMergeGroup("GSTR1", "pdf", list(requested_periods)),
        PdfMergeGroup("GSTR3B", "pdf", list(requested_periods)),
        PdfMergeGroup("GSTR2X", "pdf", list(requested_periods)),
    )
    group_results: list[PdfMergeResult] = []
    all_files: list[PdfMergeFile] = []
    merged_entries: list[tuple[str, str, str, Path]] = []

    for group in groups:
        result = prepare_pdf_merge(
            base_dir=base_dir,
            gstin_folder=gstin_folder,
            periods=group.periods,
            return_type=group.return_type,
            format_type=group.format_type,
        )
        if result.included_files:
            group_results.append(result)
            for item in result.included_files:
                merged_entries.append((item.period, group.return_type, group.format_type, Path(item.path)))
                all_files.append(item)

    if not merged_entries:
        return CombinedPdfMergeResult(
            status="failed",
            output_path=None,
            requested_periods=requested_periods,
            merged_groups=group_results,
            included_files=[],
            page_count=0,
            message="No mergeable GSTR1, GSTR3B, or TDS/TCS PDFs were found",
            error="No available PDFs",
        )

    merged_entries.sort(key=lambda item: (item[0], _combined_return_priority(item[1], item[2]), item[3].name.lower()))
    output_dir = consos_dir(Path(base_dir), gstin_folder)
    output_path = _combined_output_path(output_dir, requested_periods, overwrite=overwrite)

    from pypdf import PdfReader, PdfWriter

    writer = PdfWriter()
    total_pages = 0
    try:
        for _, _, _, path in merged_entries:
            reader = PdfReader(str(path), strict=False)
            page_count = len(reader.pages)
            if page_count <= 0:
                raise ValueError(f"{path.name} has no pages")
            writer.append(reader, import_outline=False)
            total_pages += page_count
    except Exception as exc:
        return CombinedPdfMergeResult(
            status="failed",
            output_path=None,
            requested_periods=requested_periods,
            merged_groups=group_results,
            included_files=all_files,
            page_count=total_pages,
            message="Combined PDF merge failed before writing output",
            error=str(exc),
        )

    output_path.parent.mkdir(parents=True, exist_ok=True)
    with output_path.open("wb") as handle:
        writer.write(handle)

    return CombinedPdfMergeResult(
        status="success",
        output_path=str(output_path),
        requested_periods=requested_periods,
        merged_groups=group_results,
        included_files=all_files,
        page_count=total_pages,
        message=f"Merged {len(merged_entries)} PDFs into {output_path.name}",
    )


def _result(
    *,
    status: str,
    return_type: str,
    format_type: str,
    requested_periods: Sequence[str],
    message: str,
    merged_periods: Sequence[str] = (),
    missing_periods: Sequence[str] = (),
    output_path: str | None = None,
    included_files: Sequence[PdfMergeFile] = (),
    page_count: int = 0,
    missing_period_plan: PdfMergeMissingPlan | None = None,
    error: str | None = None,
) -> PdfMergeResult:
    return PdfMergeResult(
        status=status,
        return_type=return_type,
        format_type=format_type,
        requested_periods=list(requested_periods),
        merged_periods=list(merged_periods),
        missing_periods=list(missing_periods),
        output_path=output_path,
        included_files=list(included_files),
        page_count=int(page_count),
        message=message,
        missing_period_plan=missing_period_plan,
        error=error,
    )


def _file_record(period: str, path: Path) -> PdfMergeFile:
    stat = path.stat()
    return PdfMergeFile(
        period=period,
        path=str(path),
        size_bytes=int(stat.st_size),
        modified_at=float(stat.st_mtime),
    )


def _missing_plan(config: dict[str, object], missing: Sequence[str]) -> PdfMergeMissingPlan | None:
    if not missing:
        return None
    browser_download = tuple(config["browser_download"])
    return PdfMergeMissingPlan(
        missing_periods=list(missing),
        labels=format_period_segments(missing),
        payload={str(config["payload_label"]): list(missing)},
        return_label=str(config["return_label"]),
        browser_downloads=[(str(browser_download[0]), str(browser_download[1]))],
    )
