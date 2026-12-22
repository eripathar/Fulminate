from __future__ import annotations
from Application.excel_metadata import excel_writer, save_export

import json
from dataclasses import dataclass, field
from datetime import datetime
from decimal import Decimal, ROUND_HALF_UP
from pathlib import Path
from typing import Callable, Dict, List, Optional, Sequence, Tuple

import pandas as pd
from loguru import logger
from openpyxl import load_workbook
from openpyxl.styles import Alignment
from openpyxl.utils import get_column_letter

from Application.processing.clients.folders import extract_gstin_from_folder
from Application.processing.exporters.returns.shared import find_json_files, load_json
from Application.processing.parsers import (
    load_gstr1_json_from_zip,
    load_gstr1_json_from_zip_bytes,
)
from Application.processing.ingestion.periods import period_to_fy
from Application.path_layout import recos_dir
from Application.processing.source_files.read_files import raw_file_run


FIELDS = ("txval", "iamt", "camt", "samt", "csamt")


@dataclass(frozen=True)
class RecoMetricRow:
    period: str
    reco_row: str
    metric: str
    value_3b: Optional[float]
    value_gstr1: Optional[float]
    diff: Optional[float]
    status: str
    notes: str = ""


@dataclass(frozen=True)
class RecoPeriodResult:
    period: str
    source_gstr1: str
    source_3b: str
    missing_flags: str
    mismatch_count: int
    overall_status: str
    metrics: List[RecoMetricRow] = field(default_factory=list)


@dataclass(frozen=True)
class RecoRunResult:
    out_path: Optional[Path]
    period_results: List[RecoPeriodResult]
    source_mode: str
    tolerance: float

    @property
    def mismatch_periods(self) -> List[str]:
        return [r.period for r in self.period_results if r.overall_status == "Mismatch"]

    @property
    def missing_periods(self) -> List[str]:
        return [r.period for r in self.period_results if r.overall_status == "Missing"]


@dataclass(frozen=True)
class _LoadedPayload:
    payload: Optional[dict]
    source_kind: str
    source_ref: str
    file_name: str
    source_path: str


def _report(progress_callback: Optional[Callable[[str], None]], message: str) -> None:
    logger.info(message)
    log_md("info", message)
    if progress_callback:
        progress_callback(message)


def _to_float(value: object) -> float:
    if value is None:
        return 0.0
    try:
        if isinstance(value, (int, float)):
            return float(value)
        text = str(value).replace(",", "").strip()
        if not text:
            return 0.0
        return float(text)
    except Exception:
        return 0.0


def _round2(value: object) -> float:
    try:
        d = Decimal(str(_to_float(value)))
    except Exception:
        return 0.0
    return float(d.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP))


def _period_sort_key(period: str) -> Tuple[int, int]:
    month = int(period[:2])
    year = int(period[2:])
    fy_year = year if month >= 4 else year - 1
    fy_month = month - 4 if month >= 4 else month + 8
    return (fy_year, fy_month)


def _filename_fy_tag(periods: Sequence[str]) -> str:
    fys = sorted({period_to_fy(p) for p in periods})
    if len(fys) == 1:
        return fys[0]
    return "MULTI"


def _next_reco_export_path(output_dir: Path, fy_tag: str, date_tag: str) -> Path:
    seq = 1
    while True:
        name = f"GSTR1_3B_Reco {fy_tag} {date_tag} {seq:03d}.xlsx"
        candidate = output_dir / name
        if not candidate.exists():
            return candidate
        seq += 1


def _sum_fields_recursive(node: object) -> Dict[str, float]:
    totals = {k: 0.0 for k in FIELDS}
    if isinstance(node, dict):
        for key, value in node.items():
            if key in totals:
                totals[key] += _to_float(value)
            child = _sum_fields_recursive(value)
            for field in FIELDS:
                totals[field] += child[field]
    elif isinstance(node, list):
        for item in node:
            child = _sum_fields_recursive(item)
            for field in FIELDS:
                totals[field] += child[field]
    return totals


def _note_type_sign(note_type: object) -> Optional[int]:
    token = str(note_type or "").strip().upper()
    if not token:
        return None
    if token.startswith("D") or "DEBIT" in token:
        return 1
    if token.startswith("C") or "CREDIT" in token:
        return -1
    return None


def _iter_notes(container: object) -> List[dict]:
    out: List[dict] = []
    if isinstance(container, list):
        for item in container:
            if not isinstance(item, dict):
                continue
            nt_list = item.get("nt")
            if isinstance(nt_list, list) and nt_list:
                for note in nt_list:
                    if isinstance(note, dict):
                        out.append(note)
            else:
                out.append(item)
    return out


def _gstr1_signed_note_totals(gstr1_raw: dict) -> Dict[str, float]:
    totals = {k: 0.0 for k in FIELDS}
    notes = _iter_notes(gstr1_raw.get("cdnr", [])) + _iter_notes(gstr1_raw.get("cdnur", []))

    for note in notes:
        itms = note.get("itms", note)
        note_totals = _sum_fields_recursive(itms)
        sign = _note_type_sign(
            note.get("ntty")
            or note.get("nt_ty")
            or note.get("note_type")
        )
        for field in FIELDS:
            amount = abs(_to_float(note_totals.get(field)))
            if sign is None:
                totals[field] -= amount
            else:
                totals[field] += (sign * amount)

    return totals


def _gstr1_nil_breakup(gstr1_raw: dict) -> Tuple[float, float]:
    nil_obj = gstr1_raw.get("nil")
    if not isinstance(nil_obj, dict):
        return (0.0, 0.0)
    inv_rows = nil_obj.get("inv")
    if not isinstance(inv_rows, list):
        return (0.0, 0.0)

    nil_exempt = 0.0
    non_gst = 0.0
    for row in inv_rows:
        if not isinstance(row, dict):
            continue
        nil_exempt += _to_float(row.get("expt_amt")) + _to_float(row.get("nil_amt"))
        non_gst += _to_float(row.get("ngsup_amt"))
    return (nil_exempt, non_gst)


def _gstr1_row_totals(gstr1_raw: dict) -> Dict[str, Dict[str, float]]:
    b2b = _sum_fields_recursive(gstr1_raw.get("b2b", []))
    b2cl = _sum_fields_recursive(gstr1_raw.get("b2cl", []))
    b2cs = _sum_fields_recursive(gstr1_raw.get("b2cs", []))
    at = _sum_fields_recursive(gstr1_raw.get("at", []))
    ata = _sum_fields_recursive(gstr1_raw.get("ata", []))
    atadj = _sum_fields_recursive(gstr1_raw.get("atadj", []))
    atadja = _sum_fields_recursive(gstr1_raw.get("atadja", []))
    exp = _sum_fields_recursive(gstr1_raw.get("exp", []))
    notes = _gstr1_signed_note_totals(gstr1_raw)

    outward = {k: 0.0 for k in FIELDS}
    for field in FIELDS:
        outward[field] = (
            b2b[field]
            + b2cl[field]
            + b2cs[field]
            + at[field]
            + ata[field]
            - atadj[field]
            - atadja[field]
            + notes[field]
        )

    nil_exempt, non_gst = _gstr1_nil_breakup(gstr1_raw)
    nil_row = {k: 0.0 for k in FIELDS}
    nil_row["txval"] = nil_exempt
    nongst_row = {k: 0.0 for k in FIELDS}
    nongst_row["txval"] = non_gst

    return {
        "osup_det": outward,
        "osup_zero": exp,
        "osup_nil_exmp": nil_row,
        "osup_nongst": nongst_row,
    }


def _gstr3b_row_totals(gstr3b_raw: dict) -> Dict[str, Dict[str, float]]:
    summary = (gstr3b_raw.get("summary") or {}).get("data") or {}
    sup_details = summary.get("sup_details") or {}

    out: Dict[str, Dict[str, float]] = {}
    for key in ("osup_det", "osup_zero", "osup_nil_exmp", "isup_rev", "osup_nongst"):
        row = sup_details.get(key) or {}
        out[key] = {field: _to_float(row.get(field)) for field in FIELDS}
    return out


def _normalize_source_mode(source: str) -> str:
    v = str(source or "auto").strip().lower()
    if v in {"db", "duckdb", "database"}:
        return "filesystem"
    if v in {"filesystem", "files", "file", "json", "fs"}:
        return "filesystem"
    return "auto"




def _fetch_fs_payload(
    *,
    files_by_period: Dict[str, Path],
    return_type: str,
    period: str,
) -> Optional[_LoadedPayload]:
    fp = files_by_period.get(period)
    if not fp:
        return None

    try:
        if return_type == "GSTR1":
            payload = load_gstr1_json_from_zip(fp)
        else:
            payload = load_json(fp)
    except Exception as exc:
        logger.debug(f"Reco filesystem payload parse failed for {return_type} {period}: {exc}")
        payload = None

    return _LoadedPayload(
        payload=payload,
        source_kind="filesystem",
        source_ref=str(fp),
        file_name=fp.name,
        source_path=str(fp),
    )


def _resolve_payload(
    *,
    period: str,
    return_type: str,
    source_mode: str,
    gstin: str,
    db_path: Path,
    fs_files: Dict[str, Path],
) -> _LoadedPayload:

    if source_mode in {"auto", "filesystem"}:
        fs_payload = _fetch_fs_payload(
            files_by_period=fs_files,
            return_type=return_type,
            period=period,
        )
        if fs_payload and fs_payload.payload is not None:
            return fs_payload

    return _LoadedPayload(
        payload=None,
        source_kind="missing",
        source_ref="",
        file_name="",
        source_path="",
    )


def _rows_from_period_payloads(
    *,
    period: str,
    gstr1_loaded: _LoadedPayload,
    gstr3b_loaded: _LoadedPayload,
    tolerance: float,
) -> Tuple[RecoPeriodResult, List[dict]]:
    source_rows: List[dict] = [
        {
            "period": period,
            "return_type": "GSTR1",
            "source_kind": gstr1_loaded.source_kind,
            "source_ref": gstr1_loaded.source_ref,
            "file_name": gstr1_loaded.file_name,
            "source_path": gstr1_loaded.source_path,
        },
        {
            "period": period,
            "return_type": "GSTR3B",
            "source_kind": gstr3b_loaded.source_kind,
            "source_ref": gstr3b_loaded.source_ref,
            "file_name": gstr3b_loaded.file_name,
            "source_path": gstr3b_loaded.source_path,
        },
    ]

    missing_parts: List[str] = []
    if gstr1_loaded.payload is None:
        missing_parts.append("Missing GSTR1")
    if gstr3b_loaded.payload is None:
        missing_parts.append("Missing GSTR3B")

    if missing_parts:
        missing_text = ", ".join(missing_parts)
        metrics = [
            RecoMetricRow(
                period=period,
                reco_row="Period Data",
                metric="availability",
                value_3b=None,
                value_gstr1=None,
                diff=None,
                status="Missing",
                notes=missing_text,
            )
        ]
        period_result = RecoPeriodResult(
            period=period,
            source_gstr1=gstr1_loaded.source_ref or gstr1_loaded.source_kind,
            source_3b=gstr3b_loaded.source_ref or gstr3b_loaded.source_kind,
            missing_flags=missing_text,
            mismatch_count=0,
            overall_status="Missing",
            metrics=metrics,
        )
        return period_result, source_rows

    gstr1_rows = _gstr1_row_totals(gstr1_loaded.payload or {})
    gstr3b_rows = _gstr3b_row_totals(gstr3b_loaded.payload or {})

    row_specs = [
        ("3.1(a) Outward Taxable", "osup_det", "osup_det", True, ""),
        ("3.1(b) Zero Rated", "osup_zero", "osup_zero", True, ""),
        ("3.1(c) Nil/Exempt", "osup_nil_exmp", "osup_nil_exmp", True, ""),
        ("3.1(d) Inward RCM", "isup_rev", "", False, "Not Comparable in GSTR1"),
        ("3.1(e) Non GST", "osup_nongst", "osup_nongst", True, ""),
    ]

    metrics: List[RecoMetricRow] = []
    mismatch_count = 0

    for row_label, key_3b, key_1, is_comparable, default_note in row_specs:
        vals_3b = gstr3b_rows.get(key_3b, {f: 0.0 for f in FIELDS})
        vals_1 = gstr1_rows.get(key_1, {f: 0.0 for f in FIELDS}) if key_1 else None

        for metric in FIELDS:
            value_3b = _round2(vals_3b.get(metric))
            if not is_comparable:
                metrics.append(
                    RecoMetricRow(
                        period=period,
                        reco_row=row_label,
                        metric=metric,
                        value_3b=value_3b,
                        value_gstr1=None,
                        diff=None,
                        status="N/A",
                        notes=default_note,
                    )
                )
                continue

            value_1 = _round2((vals_1 or {}).get(metric))
            diff = _round2(value_3b - value_1)
            status = "Match" if abs(diff) <= tolerance else "Mismatch"
            if status == "Mismatch":
                mismatch_count += 1

            metrics.append(
                RecoMetricRow(
                    period=period,
                    reco_row=row_label,
                    metric=metric,
                    value_3b=value_3b,
                    value_gstr1=value_1,
                    diff=diff,
                    status=status,
                    notes=default_note,
                )
            )

    overall_status = "Mismatch" if mismatch_count > 0 else "Match"
    period_result = RecoPeriodResult(
        period=period,
        source_gstr1=gstr1_loaded.source_ref or gstr1_loaded.source_kind,
        source_3b=gstr3b_loaded.source_ref or gstr3b_loaded.source_kind,
        missing_flags="",
        mismatch_count=mismatch_count,
        overall_status=overall_status,
        metrics=metrics,
    )
    return period_result, source_rows


def _autofit_sheet(ws) -> None:
    for col in range(1, ws.max_column + 1):
        max_len = 0
        for row in range(1, ws.max_row + 1):
            value = ws.cell(row=row, column=col).value
            length = len(str(value)) if value is not None else 0
            if length > max_len:
                max_len = length
        ws.column_dimensions[get_column_letter(col)].width = min(80.0, max(10.0, float(max_len + 2)))


def _style_output(path: Path) -> None:
    wb = load_workbook(path)
    for ws in wb.worksheets:
        if ws.max_row >= 2:
            ws.freeze_panes = "A2"
        for col in range(1, ws.max_column + 1):
            cell = ws.cell(row=1, column=col)
            cell.alignment = Alignment(horizontal="center", vertical="center")
        _autofit_sheet(ws)
    save_export(wb, path, 'reco', previous=path)


@raw_file_run
def reconcile_gstr1_vs_3b(
    base_dir: Path,
    gstin_folder: str,
    periods: Sequence[str],
    progress_callback: Optional[Callable[[str], None]] = None,
    db_path: Optional[Path] = None,
    source: str = "auto",
    tolerance: float = 0.05,
    output_path_callback: Optional[Callable[[Path], None]] = None,
) -> RecoRunResult:
    source_mode = "filesystem"
    tolerance = max(0.0, float(tolerance))

    sorted_periods = sorted({str(p) for p in periods if str(p).strip()}, key=_period_sort_key)
    if not sorted_periods:
        return RecoRunResult(
            out_path=None,
            period_results=[],
            source_mode=source_mode,
            tolerance=tolerance,
        )

    base_dir = Path(base_dir).expanduser().resolve()
    gstin = extract_gstin_from_folder(gstin_folder or "")
    effective_db_path = Path(db_path).expanduser().resolve() if db_path else Path(base_dir)

    files_gstr1: Dict[str, Path] = {}
    files_gstr3b: Dict[str, Path] = {}
    if source_mode in {"auto", "filesystem"}:
        files_gstr1 = find_json_files(base_dir, gstin_folder, sorted_periods, "GSTR1")
        files_gstr3b = find_json_files(base_dir, gstin_folder, sorted_periods, "GSTR3B")

    _report(progress_callback, f"GSTR1 vs 3B Reco: start | periods={len(sorted_periods)} | source={source_mode}")

    period_results: List[RecoPeriodResult] = []
    source_rows: List[dict] = []

    for period in sorted_periods:
        _report(progress_callback, f"GSTR1 vs 3B Reco: {period} | loading...")
        g1_loaded = _resolve_payload(
            period=period,
            return_type="GSTR1",
            source_mode=source_mode,
            gstin=gstin,
            db_path=effective_db_path,
            fs_files=files_gstr1,
        )
        g3_loaded = _resolve_payload(
            period=period,
            return_type="GSTR3B",
            source_mode=source_mode,
            gstin=gstin,
            db_path=effective_db_path,
            fs_files=files_gstr3b,
        )

        period_result, source_detail_rows = _rows_from_period_payloads(
            period=period,
            gstr1_loaded=g1_loaded,
            gstr3b_loaded=g3_loaded,
            tolerance=tolerance,
        )
        period_results.append(period_result)
        source_rows.extend(source_detail_rows)

        _report(
            progress_callback,
            f"GSTR1 vs 3B Reco: {period} | status={period_result.overall_status} | mismatches={period_result.mismatch_count}",
        )

    out_dir = recos_dir(base_dir, gstin_folder)
    out_dir.mkdir(parents=True, exist_ok=True)
    fy_tag = _filename_fy_tag(sorted_periods)
    date_tag = datetime.now().strftime("%d%m%Y")
    out_path = _next_reco_export_path(out_dir, fy_tag, date_tag)
    if output_path_callback:
        output_path_callback(out_path)

    df_summary = pd.DataFrame(
        [
            {
                "period": r.period,
                "source_gstr1": r.source_gstr1,
                "source_3b": r.source_3b,
                "missing_flags": r.missing_flags,
                "mismatch_count": r.mismatch_count,
                "overall_status": r.overall_status,
            }
            for r in period_results
        ]
    )
    df_detail = pd.DataFrame(
        [
            {
                "period": m.period,
                "reco_row": m.reco_row,
                "metric": m.metric,
                "value_3b": m.value_3b,
                "value_gstr1": m.value_gstr1,
                "diff": m.diff,
                "status": m.status,
                "notes": m.notes,
            }
            for r in period_results
            for m in r.metrics
        ]
    )
    df_sources = pd.DataFrame(source_rows)
    df_books = pd.DataFrame([{"status": "Coming Soon"}])

    with excel_writer(out_path, 'reco', metadata=dict(periods=periods, folder=gstin_folder, base_dir=base_dir), engine="openpyxl") as writer:
        df_summary.to_excel(writer, sheet_name="Reco_Summary", index=False)
        df_detail.to_excel(writer, sheet_name="Reco_Detail", index=False)
        df_sources.to_excel(writer, sheet_name="Source_Files", index=False)
        df_books.to_excel(writer, sheet_name="Books", index=False)

    _style_output(out_path)

    total_mismatch_metrics = int(sum(r.mismatch_count for r in period_results))
    mismatch_periods = [r.period for r in period_results if r.overall_status == "Mismatch"]
    missing_periods = [r.period for r in period_results if r.overall_status == "Missing"]

    _report(
        progress_callback,
        f"GSTR1 vs 3B Reco: saved {out_path.name} | mismatch_metrics={total_mismatch_metrics} | "
        f"mismatch_periods={len(mismatch_periods)} | missing_periods={len(missing_periods)}",
    )

    return RecoRunResult(
        out_path=out_path,
        period_results=period_results,
        source_mode=source_mode,
        tolerance=tolerance,
    )
from Application.mdlog import log_md
