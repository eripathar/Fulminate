"""Best-effort SysGen GSTR-3B validation for Purchase vs 2B exports."""

from __future__ import annotations

from pathlib import Path
from typing import Any, Callable
from datetime import datetime

from Application.processing.exporters.returns.gstr2b_rows import sum_conso_rows_by_doctype
from Application.processing.exporters.returns.shared import find_gstr2b_json_sets, find_pdf_files, load_gstr2b_json_set
from Application.processing.parsers import extract_gstr3b_pdf_metadata
from Application.processing.ingestion.periods import extract_period_from_name
from Application.processing.validation.two_b_vs_three_b import (
    build_validation_rows,
    extract_2b_all_other_itc_components_from_itcsumm,
    extract_sysgen_3b_all_other_itc_breakup,
)

_ZERO_TAXES = {"IGST": 0.0, "CGST": 0.0, "SGST": 0.0, "Cess": 0.0}


def build_purchase_sysgen_validation(
    *,
    base_dir: Path,
    gstin_folder: str,
    periods: list[str],
    two_b_rows: list[dict[str, object]],
    gstr2b_paths: list[Path],
    gstr3b_paths: list[Path],
    progress_callback: Callable[[str], None] | None = None,
) -> tuple[list[dict[str, object]], dict[str, object]]:
    """Build Conso-compatible 2B validation rows without affecting reco results.

    Imported files win over discovered files.  A SysGen PDF parse problem is
    represented in the sheet; it is deliberately never replaced with GSTR-3B JSON.
    """
    two_b_by_period = _index_two_b_paths(gstr2b_paths, periods)
    for period, paths in find_gstr2b_json_sets(base_dir, gstin_folder, periods, complete_only=True).items():
        two_b_by_period.setdefault(period, list(paths))

    three_b_by_period = _index_sysgen_paths(gstr3b_paths, periods)
    for period, path in find_pdf_files(base_dir, gstin_folder, periods, "GSTR3B", sysgen_only=True, progress_callback=progress_callback).items():
        three_b_by_period.setdefault(period, Path(path))

    rows: list[dict[str, object]] = []
    status_by_period: dict[str, str] = {}
    resolved_rows_by_period = _group_rows_by_period(two_b_rows, periods)
    for period in periods:
        raw_two_b = _load_two_b(two_b_by_period.get(period, []), period)
        components = extract_2b_all_other_itc_components_from_itcsumm(raw_two_b) if raw_two_b else None
        resolved_rows = resolved_rows_by_period.get(period, [])
        line_totals = sum_conso_rows_by_doctype(resolved_rows) if resolved_rows else None
        pdf_path = three_b_by_period.get(period)
        source = "missing"
        three_b_net = dict(_ZERO_TAXES)
        if pdf_path is not None:
            if progress_callback:
                progress_callback(f"Preparing {datetime.strptime(period, '%m%Y').strftime('%b %Y')} validation...")
            try:
                breakup = extract_sysgen_3b_all_other_itc_breakup(pdf_path)
                if breakup.row_d is None:
                    raise ValueError("SysGen 4A(5) row was not found")
                three_b_net = dict(breakup.row_d)
                source = "sysgen_pdf"
                if progress_callback:
                    progress_callback(f"{datetime.strptime(period, '%m%Y').strftime('%b %Y')} — validation ready")
            except Exception:
                source = "sysgen_pdf_parse_error"
                if progress_callback:
                    progress_callback(f"{datetime.strptime(period, '%m%Y').strftime('%b %Y')} file could not be read")
        elif progress_callback:
            progress_callback(f"{datetime.strptime(period, '%m%Y').strftime('%b %Y')} file missing")
        if not resolved_rows:
            status_by_period[period] = "2B source unavailable"
        elif source == "missing":
            status_by_period[period] = "SysGen PDF unavailable"
        elif source == "sysgen_pdf_parse_error":
            status_by_period[period] = "SysGen PDF parse error"
        else:
            total = build_validation_rows(period, components, three_b_net, source, two_b_line_totals=line_totals)[-1]
            status_by_period[period] = "Mismatch" if any(abs(float(total.get(f"diff_{head}") or 0.0)) > 0.01 for head in ("igst", "cgst", "sgst", "cess")) else "Match"
        rows.extend(build_validation_rows(period, components, three_b_net, source, two_b_line_totals=line_totals))
    return rows, {"period_status": status_by_period, "validated_period_count": sum(value in {"Match", "Mismatch"} for value in status_by_period.values())}


def _group_rows_by_period(
    rows: list[dict[str, object]],
    periods: list[str],
) -> dict[str, list[dict[str, object]]]:
    selected = set(periods)
    grouped: dict[str, list[dict[str, object]]] = {}
    for row in rows:
        period = str(row.get("Period") or row.get("period") or "").strip()
        if period in selected:
            grouped.setdefault(period, []).append(row)
    return grouped


def _index_two_b_paths(paths: list[Path], periods: list[str]) -> dict[str, list[Path]]:
    from Application.processing.ingestion.gstr2b_files import inspect_gstr2b_json_file

    result: dict[str, list[Path]] = {}
    for path in paths:
        try:
            period = str(inspect_gstr2b_json_file(Path(path)).get("period") or "")
        except Exception:
            continue
        if period in periods:
            result.setdefault(period, []).append(Path(path))
    return result


def _index_sysgen_paths(paths: list[Path], periods: list[str]) -> dict[str, Path]:
    result: dict[str, Path] = {}
    for path in paths:
        path = Path(path)
        if path.suffix.lower() != ".pdf":
            continue
        try:
            period = str(extract_gstr3b_pdf_metadata(path).period or "")
        except Exception:
            period = str(extract_period_from_name(path.name) or "")
        if period in periods:
            result[period] = path
    return result


def _load_two_b(paths: list[Path], period: str) -> dict[str, Any] | None:
    if not paths:
        return None
    try:
        return load_gstr2b_json_set(list(paths), period=period)
    except Exception:
        return None
