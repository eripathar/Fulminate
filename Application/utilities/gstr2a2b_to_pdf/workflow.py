"""Source-safe batch workflow for GSTR Excel section PDF exports."""

from __future__ import annotations

from dataclasses import dataclass
from io import BytesIO
from pathlib import Path
import re
import tempfile
from typing import Callable, Iterable, Sequence
import zipfile

from openpyxl import load_workbook
from Application.processing.source_files.read_files import validate_archive, validated_source_bytes

from .excel_export import export_section_pdf
from .pdf_merge import merge_pdfs, validate_pdf


DEFAULT_SECTIONS = ("B2B", "CDNR")
DEFAULT_OUTPUT_FOLDER = "Print Ready PDFs"
DATA_START_ROW = 7
_PERIOD_PATTERN = re.compile(r"(?<!\d)(0[1-9]|1[0-2])(\d{4})(?!\d)")
_MONTH_NAMES = {
    1: "January",
    2: "February",
    3: "March",
    4: "April",
    5: "May",
    6: "June",
    7: "July",
    8: "August",
    9: "September",
    10: "October",
    11: "November",
    12: "December",
}


class DuplicatePeriodError(ValueError):
    """Raised when more than one source workbook represents one tax period."""


@dataclass(frozen=True)
class WorkbookSource:
    period: str
    path: Path
    archive_member: str | None = None


@dataclass(frozen=True)
class SheetBounds:
    name: str
    last_row: int
    last_column: int
    has_transaction_rows: bool


@dataclass(frozen=True)
class SectionArtifact:
    period: str
    section: str
    path: Path
    pages: int


@dataclass(frozen=True)
class ConversionResult:
    output_dir: Path
    sections: tuple[SectionArtifact, ...]
    merged_path: Path | None
    skipped: tuple[str, ...]


def fiscal_period_key(period: str) -> tuple[int, int]:
    """Sort MMYYYY periods by fiscal year, April through March."""

    month, year = _parse_period(period)
    fiscal_year_start = year if month >= 4 else year - 1
    fiscal_month_index = (month - 4) % 12
    return fiscal_year_start, fiscal_month_index


def _parse_period(period: str) -> tuple[int, int]:
    value = str(period or "").strip()
    match = re.fullmatch(r"(0[1-9]|1[0-2])(\d{4})", value)
    if not match:
        raise ValueError(f"Invalid tax period: {period!r}. Expected MMYYYY.")
    return int(match.group(1)), int(match.group(2))


def _period_from_name(name: str) -> str | None:
    match = _PERIOD_PATTERN.search(name)
    return match.group(0) if match else None


def _period_from_workbook_bytes(data: bytes) -> str | None:
    validate_archive(data)
    workbook = load_workbook(BytesIO(data), read_only=True, data_only=True)
    try:
        sheet = workbook["Read me"] if "Read me" in workbook.sheetnames else workbook.worksheets[0]
        for row in sheet.iter_rows(min_row=1, max_row=20, max_col=10, values_only=True):
            for value in row:
                text = str(value or "").strip()
                if re.fullmatch(r"(0[1-9]|1[0-2])\d{4}", text):
                    return text
        return None
    finally:
        workbook.close()


def _source_from_path(path: Path) -> WorkbookSource:
    suffix = path.suffix.lower()
    period = _period_from_name(path.name)
    raw = validated_source_bytes(path) if suffix in {".xlsx", ".zip"} else b""
    if suffix == ".xlsx":
        if period is None:
            period = _period_from_workbook_bytes(raw)
        if period is None:
            raise ValueError(f"Could not determine tax period from {path.name}")
        return WorkbookSource(period=period, path=path)
    if suffix == ".zip":
        with zipfile.ZipFile(BytesIO(raw)) as archive:
            members = [
                info for info in archive.infolist()
                if not info.is_dir() and info.filename.lower().endswith(".xlsx")
            ]
            if len(members) != 1:
                raise ValueError(
                    f"Expected exactly one Excel workbook in {path.name}; found {len(members)}."
                )
            member = members[0]
            if period is None:
                period = _period_from_name(Path(member.filename).name)
            if period is None:
                period = _period_from_workbook_bytes(archive.read(member))
            if period is None:
                raise ValueError(f"Could not determine tax period from {path.name}")
            return WorkbookSource(
                period=period,
                path=path,
                archive_member=member.filename,
            )
    raise ValueError(f"Unsupported input file type: {path.suffix}")


def discover_sources(input_path: Path) -> list[WorkbookSource]:
    """Discover non-recursive ZIP/XLSX sources and order them April-March."""

    input_path = Path(input_path).resolve()
    if input_path.is_file():
        candidates = [input_path]
    elif input_path.is_dir():
        candidates = sorted(
            path for path in input_path.iterdir()
            if path.is_file()
            and path.suffix.lower() in {".zip", ".xlsx"}
            and not path.name.lower().endswith("_formatted.xlsx")
        )
    else:
        raise FileNotFoundError("Input folder or workbook does not exist.")
    if not candidates:
        raise ValueError("No GSTR Excel workbooks or ZIP files were found.")

    sources = [_source_from_path(path) for path in candidates]
    by_period: dict[str, list[WorkbookSource]] = {}
    for source in sources:
        by_period.setdefault(source.period, []).append(source)
    duplicates = [period for period, items in by_period.items() if len(items) > 1]
    if duplicates:
        joined = ", ".join(sorted(duplicates, key=fiscal_period_key))
        raise DuplicatePeriodError(
            f"Multiple source workbooks found for period(s): {joined}. "
            "Pass one specific ZIP/XLSX or remove the duplicate source."
        )
    return sorted(sources, key=lambda item: fiscal_period_key(item.period))


def _materialize_source(source: WorkbookSource, temp_root: Path) -> Path:
    raw = validated_source_bytes(source.path)
    period_dir = temp_root / source.period
    period_dir.mkdir(parents=True, exist_ok=True)
    output_path = period_dir / f"GSTR_{source.period}.xlsx"
    if source.archive_member is None:
        output_path.write_bytes(raw)
    else:
        with zipfile.ZipFile(BytesIO(raw)) as archive:
            output_path.write_bytes(archive.read(source.archive_member))
    return output_path



def inspect_sections(workbook_path: Path, sections: Sequence[str]) -> list[SheetBounds]:
    """Return exact printable bounds and transactional-data state per sheet."""

    # GST portal workbooks contain merged/shared-cell structures that openpyxl's
    # read-only iterator can truncate. Normal mode is required for exact bounds.
    workbook = load_workbook(workbook_path, read_only=False, data_only=False)
    try:
        sheet_lookup = {name.casefold(): name for name in workbook.sheetnames}
        result: list[SheetBounds] = []
        for requested in sections:
            actual_name = sheet_lookup.get(requested.casefold())
            if actual_name is None:
                raise ValueError(f"Workbook is missing required sheet: {requested}")
            sheet = workbook[actual_name]
            last_row = 0
            last_column = 0
            has_transactions = False
            row_seven = {str(cell.value or "").strip().lower() for cell in sheet[7]}
            second_header = bool(row_seven & {"invoice number", "note number", "document number", "integrated tax(₹)"})
            for row_number, row in enumerate(sheet.iter_rows(), start=1):
                populated_columns = [
                    cell.column for cell in row if cell.value not in (None, "")
                ]
                if not populated_columns:
                    continue
                last_row = row_number
                last_column = max(last_column, max(populated_columns))
                if row_number >= DATA_START_ROW + int(second_header):
                    has_transactions = True
            result.append(
                SheetBounds(
                    name=actual_name,
                    last_row=last_row,
                    last_column=last_column,
                    has_transaction_rows=has_transactions,
                )
            )
        return result
    finally:
        workbook.close()


def _period_label(period: str) -> str:
    month, year = _parse_period(period)
    return f"{_MONTH_NAMES[month]}{year}"


def _run_suffix(output_dir: Path, expected_names: Iterable[str]) -> str:
    names = tuple(expected_names)
    if not any((output_dir / name).exists() for name in names):
        return ""
    sequence = 2
    while True:
        suffix = f"_{sequence:03d}"
        if not any(
            (output_dir / f"{Path(name).stem}{suffix}{Path(name).suffix}").exists()
            for name in names
        ):
            return suffix
        sequence += 1


def _with_suffix(filename: str, suffix: str) -> str:
    path = Path(filename)
    return f"{path.stem}{suffix}{path.suffix}"


def run_conversion(
    input_path: Path,
    *,
    sections: Sequence[str] = DEFAULT_SECTIONS,
    profile_label: str = "GSTR2A",
    output_dir: Path | None = None,
    orientation: str = "portrait",
    skip_empty: bool = True,
    create_merged: bool = True,
    progress_callback: Callable[[str], None] | None = None,
) -> ConversionResult:
    """Create separate section PDFs and one ordered merged PDF."""

    if orientation not in {"portrait", "landscape"}:
        raise ValueError("Orientation must be 'portrait' or 'landscape'.")
    normalized_sections = tuple(dict.fromkeys(str(item).strip() for item in sections if str(item).strip()))
    if not normalized_sections:
        raise ValueError("At least one worksheet section must be selected.")

    input_path = Path(input_path).resolve()
    sources = discover_sources(input_path)
    base_dir = input_path if input_path.is_dir() else input_path.parent
    final_dir = Path(output_dir).resolve() if output_dir else base_dir / DEFAULT_OUTPUT_FOLDER
    final_dir.mkdir(parents=True, exist_ok=True)

    def report(message: str) -> None:
        if progress_callback:
            progress_callback(message)

    created: list[Path] = []
    artifacts: list[SectionArtifact] = []
    skipped: list[str] = []
    with tempfile.TemporaryDirectory(prefix="gstr_excel_pdf_") as temp_dir:
        temp_root = Path(temp_dir)
        plans: list[tuple[WorkbookSource, Path, SheetBounds]] = []
        for source in sources:
            workbook_path = _materialize_source(source, temp_root)
            for bounds in inspect_sections(workbook_path, normalized_sections):
                if skip_empty and not bounds.has_transaction_rows:
                    skipped.append(f"{source.period}:{bounds.name}")
                    report(f"{source.period} {bounds.name}: skipped (no transaction rows)")
                    continue
                plans.append((source, workbook_path, bounds))
        if not plans:
            raise ValueError("No selected worksheets contain transaction rows.")

        base_names = [
            f"{_period_label(source.period)}_{profile_label}_{bounds.name}.pdf"
            for source, _, bounds in plans
        ]
        merged_base = (
            f"{profile_label}_{sources[0].period}_to_{sources[-1].period}_"
            f"{'_'.join(normalized_sections)}_Merged.pdf"
        )
        expected = [*base_names, merged_base] if create_merged else base_names
        suffix = _run_suffix(final_dir, expected)

        try:
            for (source, workbook_path, bounds), base_name in zip(plans, base_names):
                output_path = final_dir / _with_suffix(base_name, suffix)
                report(f"{source.period} {bounds.name}: exporting")
                export_section_pdf(
                    workbook_path,
                    bounds.name,
                    output_path,
                    last_row=bounds.last_row,
                    last_column=bounds.last_column,
                    orientation=orientation,
                )
                created.append(output_path)
                pages = validate_pdf(output_path)
                artifacts.append(
                    SectionArtifact(
                        period=source.period,
                        section=bounds.name,
                        path=output_path,
                        pages=pages,
                    )
                )
                report(f"{source.period} {bounds.name}: complete ({pages} page(s))")

            merged_path: Path | None = None
            if create_merged:
                merged_path = final_dir / _with_suffix(merged_base, suffix)
                merge_pdfs(
                    [
                        (f"{_period_label(item.period)} - {item.section}", item.path)
                        for item in artifacts
                    ],
                    merged_path,
                )
                created.append(merged_path)
                validate_pdf(merged_path)
                report(f"Merged PDF complete ({len(artifacts)} section(s))")
        except Exception:
            for path in reversed(created):
                try:
                    path.unlink(missing_ok=True)
                except OSError:
                    pass
            raise

    return ConversionResult(
        output_dir=final_dir,
        sections=tuple(artifacts),
        merged_path=merged_path,
        skipped=tuple(skipped),
    )
