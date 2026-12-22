"""GSTR-3B vs GSTR-1 reconciliation with embedded GSTR-1 PDF validation."""

from __future__ import annotations
from Application.excel_metadata import excel_writer, save_export

import json
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Callable

import pandas as pd
from openpyxl import load_workbook
from openpyxl.styles import Alignment, Font

from Application.path_layout import recos_dir
from Application.processing.exporters.returns.shared import _load_gstr1_json_from_zip
from Application.processing.parsers import gstr1_row_totals, parse_filed_gstr3b_pdf, parse_gstr3b_file
from Application.processing.reco.common.gstr1_files import flatten_gstr1_file
from Application.processing.reco.three_b_sources import ResolvedReturnFile, ThreeBRecoSources
from Application.processing.validation.gstr1_pdf.artifacts import (
    extract_gstr1_pdf_validation_artifacts,
    extract_gstr1_zip_validation_artifacts,
)
from Application.processing.validation.gstr1_pdf.rows import build_gstr1_validation_rows


@dataclass(frozen=True)
class Gstr3bGstr1RunResult:
    output_path: Path
    mismatch_periods: list[str]
    source_rows: list[dict]


_SECTIONS = (
    ("3.1(a) Outward taxable", "osup_det", "t31a"),
    ("3.1(b) Zero rated", "osup_zero", "t31b"),
    ("3.1(c) Nil/exempt", "osup_nil_exmp", "t31c"),
    ("3.1(e) Non-GST", "osup_nongst", "t31e"),
)
_FIELDS = (("Taxable value", "txval", "txval"), ("IGST", "iamt", "igst"), ("CGST", "camt", "cgst"), ("SGST", "samt", "sgst"), ("Cess", "csamt", "cess"))


def run_gstr3b_vs_gstr1(
    *,
    base_dir: Path,
    gstin_folder: str,
    periods: list[str],
    sources: ThreeBRecoSources,
    tolerance: float = 0.05,
    progress_callback: Callable[[str], None] | None = None,
    output_path_callback: Callable[[Path], None] | None = None,
) -> Gstr3bGstr1RunResult:
    detail_rows: list[dict] = []
    validation_rows: list[dict] = []
    source_rows: list[dict] = []
    line_rows: list[dict] = []
    mismatch_periods: list[str] = []

    for period in periods:
        if progress_callback:
            progress_callback(f"GSTR3B vs GSTR1: {period} | loading sources...")
        gstr1_source = sources.gstr1_lines[period]
        raw_gstr1 = _load_gstr1(gstr1_source.path)
        line_rows.extend({**row, "source_file": gstr1_source.path.name} for row in flatten_gstr1_file(gstr1_source.path))
        gstr1_totals = gstr1_row_totals(raw_gstr1)
        three_b_record, effective_three_b = _load_three_b(sources.gstr3b[period], sources.gstr3b_json_fallback.get(period))
        period_mismatch = False
        for label, gstr1_key, three_b_prefix in _SECTIONS:
            values = gstr1_totals.get(gstr1_key, {})
            for metric, gstr1_field, three_b_field in _FIELDS:
                left = round(float(getattr(three_b_record, f"{three_b_prefix}_{three_b_field}", 0.0) or 0.0), 2)
                right = round(float(values.get(gstr1_field, 0.0) or 0.0), 2)
                difference = round(left - right, 2)
                status = "Match" if abs(difference) <= tolerance else "Mismatch"
                period_mismatch = period_mismatch or status == "Mismatch"
                detail_rows.append({"period": period, "reco_row": label, "metric": metric, "gstr3b": left, "gstr1": right, "difference": difference, "status": status})
        if period_mismatch:
            mismatch_periods.append(period)
        validation_rows.extend(_gstr1_validation(period, raw_gstr1, sources.gstr1_pdfs.get(period)))
        source_rows.extend((
            {"period": period, "return_type": "GSTR1 Lines", "format": gstr1_source.file_format, "origin": gstr1_source.origin, "path": str(gstr1_source.path)},
            {"period": period, "return_type": "GSTR1 PDF", "format": "pdf" if period in sources.gstr1_pdfs else "missing", "origin": sources.gstr1_pdfs[period].origin if period in sources.gstr1_pdfs else "missing", "path": str(sources.gstr1_pdfs[period].path) if period in sources.gstr1_pdfs else ""},
            {"period": period, "return_type": "GSTR3B", "format": effective_three_b.file_format, "origin": effective_three_b.origin, "path": str(effective_three_b.path)},
        ))

    output_path = _next_output(recos_dir(base_dir, gstin_folder), periods, "GSTR3B_GSTR1_Reco")
    if output_path_callback:
        output_path_callback(output_path)
    summary_rows = [{"period": period, "status": "Mismatch" if period in mismatch_periods else "Match"} for period in periods]
    with excel_writer(output_path, 'reco', metadata=dict(periods=periods, folder=gstin_folder, base_dir=base_dir), engine="openpyxl") as writer:
        pd.DataFrame(summary_rows).to_excel(writer, sheet_name="Reco_Summary", index=False)
        pd.DataFrame(detail_rows).to_excel(writer, sheet_name="Reco_Detail", index=False)
        pd.DataFrame(line_rows).to_excel(writer, sheet_name="GSTR1_Line_Items", index=False)
        pd.DataFrame(validation_rows).to_excel(writer, sheet_name="GSTR1_Validation", index=False)
        pd.DataFrame(source_rows).to_excel(writer, sheet_name="Source_Files", index=False)
    _style(output_path)
    return Gstr3bGstr1RunResult(output_path, mismatch_periods, source_rows)


def _load_gstr1(path: Path) -> dict:
    return _load_gstr1_json_from_zip(path) if path.suffix.lower() == ".zip" else json.loads(path.read_text(encoding="utf-8"))


def _load_three_b(primary: ResolvedReturnFile, fallback: ResolvedReturnFile | None):
    try:
        record = parse_filed_gstr3b_pdf(primary.path).record if primary.file_format == "pdf" else parse_gstr3b_file(primary.path)
        return record, primary
    except Exception:
        if fallback is None or fallback.path == primary.path:
            raise
        return parse_gstr3b_file(fallback.path), fallback


def _gstr1_validation(period: str, raw_gstr1: dict, pdf_source: ResolvedReturnFile | None) -> list[dict]:
    zip_artifacts = extract_gstr1_zip_validation_artifacts(raw_gstr1)
    if pdf_source is None:
        return build_gstr1_validation_rows(period, None, zip_artifacts.metrics, zip_metadata=zip_artifacts.metadata, error="PDF missing")
    try:
        pdf_artifacts = extract_gstr1_pdf_validation_artifacts(pdf_source.path)
        return build_gstr1_validation_rows(period, pdf_artifacts.metrics, zip_artifacts.metrics, pdf_metadata=pdf_artifacts.metadata, zip_metadata=zip_artifacts.metadata, tolerance=1.0)
    except Exception as exc:
        return build_gstr1_validation_rows(period, None, zip_artifacts.metrics, zip_metadata=zip_artifacts.metadata, error=f"PDF validation error: {exc}")


def _next_output(directory: Path, periods: list[str], stem: str) -> Path:
    from Application.processing.ingestion.periods import period_to_fy

    directory.mkdir(parents=True, exist_ok=True)
    fy = period_to_fy(periods[0]) if periods else ""
    date_tag = datetime.now().strftime("%d%m%Y")
    sequence = 1
    while True:
        candidate = directory / f"{stem} {fy} {date_tag} {sequence:03d}.xlsx"
        if not candidate.exists():
            return candidate
        sequence += 1


def _style(path: Path) -> None:
    workbook = load_workbook(path)
    for sheet in workbook.worksheets:
        sheet.freeze_panes = "A2"
        for cell in sheet[1]:
            cell.font = Font(bold=True)
            cell.alignment = Alignment(horizontal="center")
    save_export(workbook, path, 'reco', previous=path)
