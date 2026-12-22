"""Run GSTR-1 PDF against filed GSTR-3B for the selected periods."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
import re
from typing import Callable

from Application.processing.reco.common.output_paths import resolve_reco_output_path
from Application.processing.clients.folders import extract_gstin_from_folder
from Application.processing.parsers.gstr3b_filed_pdf import _row, _tables_from_pdf, parse_filed_gstr3b_pdf
from Application.processing.validation.gstr1_pdf.artifacts import extract_gstr1_pdf_validation_metadata
from Application.processing.source_files.read_files import ArchiveSafetyError

from .pdf_detail import PdfDetailRow, extract_pdf_detail
from .pdf_mapping import COMPONENTS, select_components
from .pdf_workbook import HEADS, SECTIONS, write_pdf_reco_workbook


@dataclass(frozen=True)
class PdfRecoResult:
    output_path: Path
    mismatch_periods: list[str]
    source_rows: list[dict]
    unavailable_periods: list[str]


def _check_identity(actual_gstin: str | None, actual_period: str | None, folder: str, period: str) -> None:
    expected = extract_gstin_from_folder(folder)
    if not expected or not actual_gstin or actual_gstin.upper() != expected.upper() or actual_period != period:
        raise ValueError("Return identity or period could not be verified.")


def _filed_fields(path: Path, record) -> dict[str, float]:
    """Keep only fields supported by readable rows in the filed return."""
    tables = _tables_from_pdf(path)
    checks = (
        ("outward taxable supplies (other than zero", "t31a", (1, 2, 3, 4, 5)),
        ("outward taxable supplies (zero rated)", "t31b", (1, 2, 5)),
        ("other outward supplies", "t31c", (1,)),
        ("non-gst outward", "t31e", (1,)),
        ("taxable supplies on which electronic commerce operator pays", "t311i", (1, 2, 3, 4, 5)),
        ("taxable supplies made by registered person through electronic commerce", "t311ii", (1,)),
    )
    fields = ("txval", "igst", "cgst", "sgst", "cess")
    available = {}
    for label, prefix, columns in checks:
        row = _row(tables, label)
        for i in columns:
            if row and i < len(row) and re.fullmatch(r"-?\d[\d,]*(?:\.\d+)?", str(row[i] if row[i] is not None else "").strip()):
                key = f"{prefix}_{fields[i - 1]}"
                available[key] = getattr(record, key)
    return available


def _amounts(rows: list[PdfDetailRow]) -> dict[str, dict[str, float | None]]:
    selected = select_components(rows)
    result: dict[str, dict[str, float | None]] = {}
    for component in COMPONENTS:
        source = selected[component.key]
        result[component.key] = {
            field: getattr(source, field) if source else None
            for field in component.applicable
        }
    # Category rows for amended notes can contain amended amounts while the
    # overall row contains only the net differential. Do not allocate them if
    # the category totals do not prove the differential for that tax head.
    for group, keys in (("registered", ("9C_4A", "9C_6B", "9C_6C")),
                        ("unregistered", ("9C_5", "9C_EXPWP", "9C_EXPWOP"))):
        controls = [r for r in rows if r.heading.lower().startswith("9c -")
                    and ("unregistered" in r.heading.lower()) == (group == "unregistered")
                    and not r.subsection and "net differential" in r.description.lower()]
        for _, field, _ in HEADS:
            applicable = [key for key in keys if field in result[key]]
            if not applicable:
                continue
            parts = [result[key][field] for key in applicable]
            # Reverse-charge notes are excluded from the bridge but included in
            # the registered control, so include their source when checking it.
            if group == "registered":
                reverse = [r for r in rows if r.heading.lower().startswith("9c -")
                           and "reverse charge" in r.subsection.lower() and "net total" in r.description.lower()]
                parts.append(getattr(reverse[0], field) if len(reverse) == 1 else None)
            control = getattr(controls[0], field) if len(controls) == 1 else None
            if control is None or any(v is None for v in parts) or abs(sum(parts) - control) > 0.01:
                for key in applicable:
                    result[key][field] = None
    return result


def run_pdf_reco(*, base_dir: Path, gstin_folder: str, periods: list[str], sources,
                 tolerance: float = 0.05, progress_callback: Callable[[str], None] | None = None,
                 output_path_callback: Callable[[Path], None] | None = None,
                 stop_callback: Callable[[], bool] | None = None) -> PdfRecoResult:
    one: dict = {}
    three_b: dict = {}
    source_rows: list[dict] = []
    unavailable: set[str] = set()
    mismatch: list[str] = []
    for period in periods:
        if progress_callback:
            progress_callback(f"GSTR-1 vs 3B: reading {period}")
        pdf = sources.gstr1_pdfs.get(period)
        if pdf:
            try:
                meta = extract_gstr1_pdf_validation_metadata(pdf.path)
                _check_identity(meta.get("gstin"), meta.get("period"), gstin_folder, period)
                one[period] = _amounts(extract_pdf_detail(pdf.path))
            except ArchiveSafetyError:
                raise
            except Exception:
                unavailable.add(period)
        else:
            unavailable.add(period)
        filed = sources.gstr3b.get(period)
        if filed and filed.file_format == "pdf":
            try:
                parsed = parse_filed_gstr3b_pdf(filed.path)
                _check_identity(parsed.record.gstin, parsed.record.period_code, gstin_folder, period)
                if parsed.clean_pdf is None:
                    raise ValueError("The cleaned GSTR-3B PDF is unavailable.")
                three_b[period] = _filed_fields(parsed.clean_pdf, parsed.record)
                if len(three_b[period]) < 16:
                    unavailable.add(period)
            except ArchiveSafetyError:
                raise
            except Exception:
                unavailable.add(period)
        else:
            unavailable.add(period)
        source_rows.append({"period": period, "gstr1": "available" if period in one else "unavailable",
                            "gstr3b": "available" if period in three_b else "unavailable"})
        if period not in one or period not in three_b:
            continue
        for section, _label, prefix, indexes in SECTIONS:
            for idx in indexes:
                _, field, field_3b = HEADS[idx]
                components = [c for c in COMPONENTS if c.section == section and field in c.applicable]
                values = [one[period][c.key][field] for c in components]
                if any(v is None for v in values):
                    unavailable.add(period)
                    continue
                left = three_b[period].get(f"{prefix}_{field_3b}")
                if left is None:
                    unavailable.add(period)
                    continue
                if abs(left - sum(c.sign * v for c, v in zip(components, values))) > tolerance:
                    if period not in mismatch:
                        mismatch.append(period)
    output = resolve_reco_output_path(base_dir=base_dir, gstin_folder=gstin_folder, periods=periods, prefix="GSTR-1 PDF vs GSTR-3B Reco")
    if output_path_callback:
        output_path_callback(output)
    write_pdf_reco_workbook(output, periods, one, three_b, export_metadata=dict(base_dir=base_dir, folder=gstin_folder), stop_callback=stop_callback)
    return PdfRecoResult(output, mismatch, source_rows, sorted(unavailable))
