"""Direct-path GSTR-3B vs GSTR-2B validation workflow."""

from __future__ import annotations
from Application.excel_metadata import excel_writer, save_export

from dataclasses import dataclass
from pathlib import Path
from typing import Callable

import pandas as pd
from openpyxl import load_workbook
from openpyxl.styles import Alignment, Font

from Application.processing.exporters.common.layout import apply_header_filter
from Application.processing.exporters.reco.summary_header import summary_identity, write_reco_summary_header
from Application.processing.reco.common.output_paths import resolve_reco_output_path
from Application.processing.source_files.xlsx_workbook import staged_export_workbook
from Application.processing.algo.v2.prologue_models import INVOICE_VALUE_PROVENANCE_COLUMN
from Application.processing.exporters.returns.gstr2b_rows import flatten_gstr2b_conso_rows_with_diagnostics, sum_conso_rows_by_doctype
from Application.processing.exporters.returns.shared import load_gstr2b_json_set
from Application.processing.parsers import extract_all_other_itc_net, parse_filed_gstr3b_pdf, parse_gstr3b_file
from Application.processing.reco.three_b_sources import ResolvedReturnFile, ThreeBRecoSources
from Application.processing.validation.two_b_vs_three_b import build_validation_rows, extract_2b_all_other_itc_components_from_itcsumm


@dataclass(frozen=True)
class Gstr3bTwoBRunResult:
    output_path: Path
    mismatch_periods: list[str]
    source_rows: list[dict]


def run_gstr3b_vs_two_b(
    *,
    base_dir: Path,
    gstin_folder: str,
    periods: list[str],
    sources: ThreeBRecoSources,
    progress_callback: Callable[[str], None] | None = None,
    output_path_callback: Callable[[Path], None] | None = None,
    stop_callback: Callable[[], bool] | None = None,
) -> Gstr3bTwoBRunResult:
    conso_rows: list[dict] = []
    validation_rows: list[dict] = []
    source_rows: list[dict] = []
    diagnostics: list[dict] = []
    mismatch_periods: list[str] = []
    summary: list[dict[str, str]] = []
    for period in periods:
        if progress_callback:
            progress_callback(f"GSTR3B vs GSTR2B: {period} | loading sources...")
        raw_two_b = load_gstr2b_json_set(sources.gstr2b_sets[period], period=period)
        flattened = flatten_gstr2b_conso_rows_with_diagnostics(raw_two_b, period)
        period_rows = flattened.rows
        diagnostics.extend(item.__dict__ for item in flattened.diagnostics)
        conso_rows.extend(period_rows)
        components = extract_2b_all_other_itc_components_from_itcsumm(raw_two_b)
        line_totals = sum_conso_rows_by_doctype(period_rows)
        three_b_net, effective_three_b = _three_b_net(sources.gstr3b[period], sources.gstr3b_json_fallback.get(period))
        rows = build_validation_rows(period, components, three_b_net, "sysgen_pdf" if effective_three_b.file_format == "pdf" else "json_fallback", two_b_line_totals=line_totals)
        validation_rows.extend(rows)
        total_row = rows[-1]
        differences = [total_row.get(f"diff_{head}") for head in ("igst", "cgst", "sgst", "cess")]
        status = "Not validated"
        if all(isinstance(value, (int, float)) for value in differences):
            status = "Mismatch" if any(abs(value) > 0.01 for value in differences) else "Match"
        if status == "Mismatch":
            mismatch_periods.append(period)
        summary.append({"period": period, "status": status})
        source_rows.extend((
            {"period": period, "return_type": "GSTR2B", "format": "json", "origin": "resolved", "path": "; ".join(str(path) for path in sources.gstr2b_sets[period])},
            {"period": period, "return_type": "GSTR3B", "format": effective_three_b.file_format, "origin": effective_three_b.origin, "path": str(effective_three_b.path)},
        ))

    output_path = resolve_reco_output_path(base_dir=base_dir, gstin_folder=gstin_folder, periods=periods, prefix="GSTR-3B vs GSTR-2B Reco")
    if output_path_callback:
        output_path_callback(output_path)
    metadata = dict(periods=periods, folder=gstin_folder, base_dir=base_dir)
    expected = {"Reco_Summary", "GSTR2B_Line_Items", "2B_Validation", "Source_Files"}
    if diagnostics:
        expected.add("2B_Diagnostics")
    with staged_export_workbook(output_path, expected_sheets=expected, stop_callback=stop_callback) as staged:
        with excel_writer(staged, 'reco', metadata=metadata, engine="openpyxl") as writer:
            pd.DataFrame(summary).to_excel(writer, sheet_name="Reco_Summary", index=False)
            line_items = pd.DataFrame(conso_rows).drop(columns=INVOICE_VALUE_PROVENANCE_COLUMN, errors="ignore")
            line_items.to_excel(writer, sheet_name="GSTR2B_Line_Items", index=False)
            pd.DataFrame(validation_rows).to_excel(writer, sheet_name="2B_Validation", index=False)
            pd.DataFrame(source_rows).to_excel(writer, sheet_name="Source_Files", index=False)
            if diagnostics:
                diagnostic_frame = pd.DataFrame(diagnostics).reindex(columns=[
                    "period", "section", "field", "code", "source_reference", "affected_rows", "message",
                ])
                diagnostic_frame.columns = ["Period", "Section", "Field", "Code", "Source Reference", "Affected Rows", "Message"]
                diagnostic_frame.to_excel(writer, sheet_name="2B_Diagnostics", index=False)
        _style(staged, metadata)
    return Gstr3bTwoBRunResult(output_path, mismatch_periods, source_rows)


def _three_b_net(primary: ResolvedReturnFile, fallback: ResolvedReturnFile | None) -> tuple[dict[str, float], ResolvedReturnFile]:
    if primary.file_format == "pdf":
        try:
            return extract_all_other_itc_net(primary.path), primary
        except Exception:
            try:
                record = parse_filed_gstr3b_pdf(primary.path).record
                return _record_4a5(record), primary
            except Exception:
                if fallback is None:
                    raise
                return _record_4a5(parse_gstr3b_file(fallback.path)), fallback
    return _record_4a5(parse_gstr3b_file(primary.path)), primary


def _record_4a5(record) -> dict[str, float]:
    return {head: float(getattr(record, f"t4a5_{head.lower()}", 0.0) or 0.0) for head in ("IGST", "CGST", "SGST", "Cess")}


def _style(path: Path, metadata: dict) -> None:
    workbook = load_workbook(path)
    for sheet in workbook.worksheets:
        sheet.freeze_panes = "A2"
        for cell in sheet[1]:
            cell.font = Font(bold=True)
            cell.alignment = Alignment(horizontal="center")
        if sheet.title != "Reco_Summary":
            apply_header_filter(sheet)
    summary = workbook["Reco_Summary"]
    write_reco_summary_header(summary, summary_identity(metadata), metadata["periods"], columns=4, first_column=4)
    save_export(workbook, path, 'reco', previous=path)
    workbook.close()
