from __future__ import annotations

import json
import re
from Application.processing.source_files.read_files import ArchiveSafetyError, read_source_bytes
from Application.processing.source_files.validate_files import load_gstr1_payload
from pathlib import Path
from typing import Dict, List, Optional

from Application.processing.ingestion.periods import period_to_fy
from Application.path_layout import raw_return_type_dir
from Application.mdlog import log_md, log_md_block

from .artifacts import (
    extract_gstr1_pdf_validation_metadata,
    extract_gstr1_pdf_validation_metrics,
    extract_gstr1_zip_validation_metadata,
    extract_gstr1_zip_validation_metrics,
)
from .models import PeriodValidationResult, ReconciliationSummary

_VALIDATION_SECTIONS = ("B2B", "B2CS", "CDNR")
_NET_SECTION = "Net Total"

def _to_float(value) -> float:
    if value is None:
        return 0.0
    if isinstance(value, (int, float)):
        return float(value)
    if isinstance(value, str):
        cleaned = value.replace(",", "").replace(" ", "").strip()
        if not cleaned:
            return 0.0
        try:
            return float(cleaned)
        except ValueError:
            return 0.0
    return 0.0


def _extract_period_from_name(name: str) -> Optional[str]:
    m = re.search(r"(0[1-9]|1[0-2])(20\d{2})", name)
    return m.group(0) if m else None


def _extract_gstin_from_folder_name(folder_name: str) -> Optional[str]:
    m = re.match(r"^([0-9A-Z]{15})", folder_name.upper())
    return m.group(1) if m else None


def _extract_zip_gstin(zip_file: Path) -> Optional[str]:
    payload = _load_gstr1_zip_payload(zip_file)
    if not isinstance(payload, dict):
        return None
    gstin = str(payload.get("gstin") or "").strip().upper()
    return gstin or None


def _load_gstr1_zip_payload(zip_file: Path) -> Optional[dict]:
    try:
        return load_gstr1_payload(read_source_bytes(zip_file), zipped=True)
    except ArchiveSafetyError:
        raise
    except Exception:
        return None


def _find_latest_file(folder: Path, period: str, suffix: str, expected_gstin: Optional[str] = None) -> Optional[Path]:
    matches = []
    for p in folder.glob(f"*{suffix}"):
        if _extract_period_from_name(p.name) == period:
            matches.append(p)
    if not matches:
        return None

    sorted_matches = sorted(matches, key=lambda x: x.stat().st_mtime, reverse=True)
    if not expected_gstin:
        return sorted_matches[0]

    expected_gstin = expected_gstin.upper()
    for candidate in sorted_matches:
        if suffix.lower() == ".pdf":
            # Prefer PDFs that include expected GSTIN in filename
            if expected_gstin in candidate.name.upper():
                return candidate
        elif suffix.lower() == ".zip":
            # Prefer ZIPs whose internal JSON gstin matches expected GSTIN
            zip_gstin = _extract_zip_gstin(candidate)
            if zip_gstin and zip_gstin.upper() == expected_gstin:
                return candidate

    # For GSTIN-sensitive reconciliation, avoid cross-client fallback
    return None


def _find_period_files(folder: Path, period: str, suffix: str) -> List[Path]:
    files = []
    for p in folder.glob(f"*{suffix}"):
        if _extract_period_from_name(p.name) == period:
            files.append(p)
    return sorted(files, key=lambda x: x.stat().st_mtime, reverse=True)


def _candidate_gstr1_folders(base_dir: Path, gstin_folder: str, fy: str) -> List[Path]:
    return [
        raw_return_type_dir(base_dir, gstin_folder, fy, "GSTR1"),
        Path(base_dir) / gstin_folder / fy / "GSTR1",
    ]


def _sum_key_recursive(node, key: str) -> float:
    total = 0.0
    if isinstance(node, dict):
        for k, value in node.items():
            if k == key:
                total += _to_float(value)
            else:
                total += _sum_key_recursive(value, key)
    elif isinstance(node, list):
        for item in node:
            total += _sum_key_recursive(item, key)
    return total


def _sum_b2cs(entries: list) -> float:
    return _sum_key_recursive(entries, "txval")


def _zip_totals(zip_file: Path, expected_gstin: Optional[str] = None) -> Dict[str, float]:
    data = load_gstr1_payload(read_source_bytes(zip_file), zipped=True)

    if expected_gstin:
        payload_gstin = str(data.get("gstin") or "").strip().upper()
        if payload_gstin and payload_gstin != expected_gstin.upper():
            raise ValueError(
                f"Zip GSTIN mismatch (expected {expected_gstin}, found {payload_gstin})"
            )

    totals = {
        "B2B": _sum_key_recursive(data.get("b2b", []), "txval"),
        "B2CS": _sum_b2cs(data.get("b2cs", [])),
        "CDNR": abs(_sum_key_recursive(data.get("cdnr", []), "txval")),
    }
    return totals


def _fmt_num(value: Optional[float]) -> str:
    if value is None:
        return "-"
    return f"{value:,.2f}"


def _net_total_from_totals(totals: Dict[str, float]) -> Optional[float]:
    b2b = totals.get("B2B")
    b2cs = totals.get("B2CS")
    cdnr = totals.get("CDNR")
    if b2b is None or b2cs is None or cdnr is None:
        return None
    return b2b + b2cs - abs(cdnr)


def _build_validation_markdown(result: PeriodValidationResult, tolerance: float) -> str:
    lines: List[str] = []
    lines.append(f"### Period {result.period} - GSTR1 Validation")
    lines.append("")
    lines.append("____")
    lines.append("")
    lines.append("| Section | Pdf Total | Zip Total | Diff | Status |")
    lines.append("|---|---:|---:|---:|---|")

    for section in _VALIDATION_SECTIONS:
        pdf_value = result.pdf_totals.get(section)
        zip_value = result.zip_totals.get(section)

        if pdf_value is None or zip_value is None:
            diff = None
            status = "N/A"
        else:
            if section == "CDNR":
                pdf_comp = abs(pdf_value)
                zip_comp = abs(zip_value)
            else:
                pdf_comp = pdf_value
                zip_comp = zip_value
            diff = pdf_comp - zip_comp
            status = "Match" if abs(diff) <= tolerance else "Mismatch"

        lines.append(
            f"| {section} | {_fmt_num(pdf_value)} | {_fmt_num(zip_value)} | {_fmt_num(diff)} | {status} |"
        )

    pdf_net = _net_total_from_totals(result.pdf_totals)
    zip_net = _net_total_from_totals(result.zip_totals)
    if pdf_net is None or zip_net is None:
        net_diff = None
        net_status = "N/A"
    else:
        net_diff = pdf_net - zip_net
        net_status = "Match" if abs(net_diff) <= tolerance else "Mismatch"

    lines.append(
        f"| {_NET_SECTION} | {_fmt_num(pdf_net)} | {_fmt_num(zip_net)} | {_fmt_num(net_diff)} | {net_status} |"
    )

    if result.errors:
        lines.append("")
        lines.append("**Errors**")
        for err in result.errors:
            lines.append(f"- {err}")

    return "\n".join(lines)


def _section_status(result: PeriodValidationResult, section: str, tolerance: float) -> str:
    if section == _NET_SECTION:
        pdf_value = _net_total_from_totals(result.pdf_totals)
        zip_value = _net_total_from_totals(result.zip_totals)
    else:
        pdf_value = result.pdf_totals.get(section)
        zip_value = result.zip_totals.get(section)
    if pdf_value is None or zip_value is None:
        return "N/A"

    if section == "CDNR":
        diff = abs(pdf_value) - abs(zip_value)
    else:
        diff = pdf_value - zip_value

    if abs(diff) <= tolerance:
        return "Match"
    return f"Mismatch ({_fmt_num(diff)})"


def _build_aligned_markdown_table(headers: List[str], rows: List[List[str]]) -> List[str]:
    if not headers:
        return []

    col_count = len(headers)
    normalized_rows = []
    for row in rows:
        if len(row) < col_count:
            row = row + [""] * (col_count - len(row))
        elif len(row) > col_count:
            row = row[:col_count]
        normalized_rows.append([str(c) for c in row])

    widths = [len(h) for h in headers]
    for row in normalized_rows:
        for idx, cell in enumerate(row):
            widths[idx] = max(widths[idx], len(cell))

    def render_row(cells: List[str]) -> str:
        padded = [cells[i].ljust(widths[i]) for i in range(col_count)]
        return "| " + " | ".join(padded) + " |"

    sep = "| " + " | ".join("-" * widths[i] for i in range(col_count)) + " |"

    lines = [render_row(headers), sep]
    lines.extend(render_row(row) for row in normalized_rows)
    return lines


def _build_validation_report_markdown(summary: ReconciliationSummary, tolerance: float) -> str:
    lines: List[str] = []
    lines.append("### GSTR1 Validation Summary")
    lines.append("")
    summary_headers = ["Period", "B2B", "B2CS", "CDNR", "Net", "Errors", "Result"]
    summary_rows: List[List[str]] = []

    total_mismatches = 0
    total_errors = 0
    for result in summary.results:
        b2b = _section_status(result, "B2B", tolerance)
        b2cs = _section_status(result, "B2CS", tolerance)
        cdnr = _section_status(result, "CDNR", tolerance)
        net = _section_status(result, _NET_SECTION, tolerance)
        mismatch_count = len(result.mismatches)
        error_count = len(result.errors)
        total_mismatches += mismatch_count
        total_errors += error_count

        if error_count > 0:
            row_result = "Error"
        elif mismatch_count > 0:
            row_result = f"Mismatch ({mismatch_count})"
        else:
            row_result = "Pass"

        summary_rows.append([result.period, b2b, b2cs, cdnr, net, str(error_count), row_result])

    lines.extend(_build_aligned_markdown_table(summary_headers, summary_rows))

    lines.append("")
    lines.append("### Period-wise Reconciliation")
    lines.append("")

    for result in summary.results:
        lines.append("____")
        lines.append("")
        lines.append(f"#### Period {result.period}")
        lines.append("")

        detail_headers = ["Section", "Pdf Total", "Zip Total", "Diff", "Status"]
        detail_rows: List[List[str]] = []

        for section in _VALIDATION_SECTIONS:
            pdf_value = result.pdf_totals.get(section)
            zip_value = result.zip_totals.get(section)

            if pdf_value is None or zip_value is None:
                diff = None
                status = "N/A"
            else:
                if section == "CDNR":
                    pdf_comp = abs(pdf_value)
                    zip_comp = abs(zip_value)
                else:
                    pdf_comp = pdf_value
                    zip_comp = zip_value
                diff = pdf_comp - zip_comp
                status = "Match" if abs(diff) <= tolerance else "Mismatch"

            detail_rows.append([
                section,
                _fmt_num(pdf_value),
                _fmt_num(zip_value),
                _fmt_num(diff),
                status,
            ])

        pdf_net = _net_total_from_totals(result.pdf_totals)
        zip_net = _net_total_from_totals(result.zip_totals)
        if pdf_net is None or zip_net is None:
            net_diff = None
            net_status = "N/A"
        else:
            net_diff = pdf_net - zip_net
            net_status = "Match" if abs(net_diff) <= tolerance else "Mismatch"

        detail_rows.append([
            _NET_SECTION,
            _fmt_num(pdf_net),
            _fmt_num(zip_net),
            _fmt_num(net_diff),
            net_status,
        ])

        lines.extend(_build_aligned_markdown_table(detail_headers, detail_rows))
        lines.append("")

    if any(r.errors for r in summary.results):
        lines.append("")
        lines.append("### Errors")
        lines.append("")
        error_headers = ["Period", "Message"]
        error_rows: List[List[str]] = []
        for result in summary.results:
            for err in result.errors:
                error_rows.append([result.period, err])

        lines.extend(_build_aligned_markdown_table(error_headers, error_rows))

    lines.append("")
    lines.append(
        f"**Overall:** periods={len(summary.results)}, mismatches={total_mismatches}, errors={total_errors}"
    )
    return "\n".join(lines)


def _extract_amount_after_keyword(line: str, keyword: str) -> Optional[float]:
    normalized = re.sub(r"(?<=\d)\s+(?=[\d,])", "", line)
    pattern = re.compile(
        rf"\b{re.escape(keyword)}\b\s*([+-]?(?:\d[\d,]*)(?:\.\d+)?)",
        flags=re.IGNORECASE,
    )
    matches = list(pattern.finditer(normalized))
    if not matches:
        return None
    return _to_float(matches[-1].group(1))


def _extract_invoice_taxable_value(line: str) -> Optional[float]:
    m = re.search(r"TOTAL\s+\d+\s+INVOICE\s+([\d,]+(?:\.\d+)?)", line, flags=re.IGNORECASE)
    if m:
        return _to_float(m.group(1))
    return None


def _find_section_total(
    lines: List[str],
    start_pattern: str,
    parser,
    target_line_patterns: Optional[List[str]] = None,
    scan_limit: int = 25,
) -> Optional[float]:
    start_idx = -1
    for idx, line in enumerate(lines):
        if re.search(start_pattern, line, flags=re.IGNORECASE):
            start_idx = idx
            break
    if start_idx < 0:
        return None

    scan_lines = lines[start_idx:start_idx + scan_limit]
    for idx, line in enumerate(scan_lines):
        upper_line = line.upper()
        if "IP ADDRESS" in upper_line or upper_line.strip() == "FINAL":
            continue

        if target_line_patterns and not any(
            re.search(pat, line, flags=re.IGNORECASE) for pat in target_line_patterns
        ):
            continue

        # Try single line first
        value = parser(line)
        if value is not None:
            return value

        # Then try merged line in case amount wraps to next line
        if idx + 1 < len(scan_lines):
            merged = f"{line} {scan_lines[idx + 1]}"
            value = parser(merged)
            if value is not None:
                return value
    return None


def _pdf_totals(pdf_file: Path) -> Dict[str, float]:
    from Application.processing.parsers.gstr1pdf import extract_totals

    return extract_totals(pdf_file)


def validate_gstr1_for_periods(base_dir: Path, gstin_folder: str, periods: List[str], tolerance: float = 1.0) -> ReconciliationSummary:
    summary = ReconciliationSummary()
    expected_gstin = _extract_gstin_from_folder_name(gstin_folder)
    for period in periods:
        result = PeriodValidationResult(period=period)
        summary.results.append(result)

        fy = period_to_fy(period)
        candidate_dirs = [folder for folder in _candidate_gstr1_folders(base_dir, gstin_folder, fy) if folder.exists()]
        if not candidate_dirs:
            msg = f"{period}: GSTR1 folder not found"
            result.errors.append(msg)
            continue

        for gstr1_dir in candidate_dirs:
            if result.zip_file is None:
                result.zip_file = _find_latest_file(gstr1_dir, period, ".zip", expected_gstin)
            if result.pdf_file is None:
                result.pdf_file = _find_latest_file(gstr1_dir, period, ".pdf", expected_gstin)
            if result.zip_file and result.pdf_file:
                break

        if not result.zip_file:
            zip_candidates: List[Path] = []
            for gstr1_dir in candidate_dirs:
                zip_candidates.extend(_find_period_files(gstr1_dir, period, ".zip"))
            if zip_candidates and expected_gstin:
                seen_gstins = sorted({
                    g for g in (_extract_zip_gstin(z) for z in zip_candidates) if g
                })
                if seen_gstins:
                    msg = (
                        f"{period}: No Zip with matching GSTIN in folder "
                        f"(expected {expected_gstin}, found {', '.join(seen_gstins)})"
                    )
                else:
                    msg = f"{period}: Zip present but GSTIN could not be validated"
            else:
                msg = f"{period}: Zip not found"
            result.errors.append(msg)
            continue
        if not result.pdf_file:
            msg = f"{period}: Pdf not found"
            result.errors.append(msg)
            continue

        try:
            result.zip_totals = _zip_totals(result.zip_file, expected_gstin)
        except Exception as exc:
            msg = f"{period}: Zip parse failed: {exc}"
            result.errors.append(msg)
            continue

        try:
            result.pdf_totals = _pdf_totals(result.pdf_file)
        except Exception as exc:
            msg = f"{period}: Pdf parse failed: {exc}"
            result.errors.append(msg)
            continue

        zip_payload = _load_gstr1_zip_payload(result.zip_file)
        if isinstance(zip_payload, dict):
            zip_meta = extract_gstr1_zip_validation_metadata(zip_payload)
            pdf_meta = extract_gstr1_pdf_validation_metadata(result.pdf_file)
            if zip_meta.get("gstin") and pdf_meta.get("gstin") and zip_meta["gstin"] != pdf_meta["gstin"]:
                result.errors.append(
                    f"{period}: GSTIN mismatch (PDF {pdf_meta['gstin']} vs ZIP {zip_meta['gstin']})"
                )
            if zip_meta.get("period") and pdf_meta.get("period") and zip_meta["period"] != pdf_meta["period"]:
                result.errors.append(
                    f"{period}: Period mismatch (PDF {pdf_meta['period']} vs ZIP {zip_meta['period']})"
                )

        for section, zip_value in result.zip_totals.items():
            pdf_value = result.pdf_totals.get(section)
            if pdf_value is None:
                continue
            if section == "CDNR":
                pdf_comp = abs(pdf_value)
                zip_comp = abs(zip_value)
            else:
                pdf_comp = pdf_value
                zip_comp = zip_value
            if abs(pdf_comp - zip_comp) > tolerance:
                result.mismatches[section] = {
                    "pdf": round(pdf_comp, 2),
                    "zip": round(zip_comp, 2),
                    "diff": round(pdf_comp - zip_comp, 2),
                }

        pdf_net = _net_total_from_totals(result.pdf_totals)
        zip_net = _net_total_from_totals(result.zip_totals)
        if pdf_net is not None and zip_net is not None and abs(pdf_net - zip_net) > tolerance:
            result.mismatches[_NET_SECTION] = {
                "pdf": round(pdf_net, 2),
                "zip": round(zip_net, 2),
                "diff": round(pdf_net - zip_net, 2),
            }

    total_mismatches = sum(len(r.mismatches) for r in summary.results)
    total_errors = sum(len(r.errors) for r in summary.results)
    level = "error" if (total_mismatches or total_errors) else "info"
    log_md_block(level, "GSTR1 Validation Report", _build_validation_report_markdown(summary, tolerance))

    return summary
