"""Electronic Credit Reversal and Re-claimed Statement (ECRR) consolidator."""

from __future__ import annotations
from Application.excel_metadata import excel_writer

import csv
import io
import re
from datetime import date, datetime
from pathlib import Path
from typing import Dict, List, Optional, Tuple

import pandas as pd
from loguru import logger
from openpyxl.styles import Alignment, Font, PatternFill

from Application.ledgers.shared.file_discovery import (
    latest_monthly_ledger_end_date,
    monthly_ledger_coverage_labels,
    monthly_ledger_csv_files,
)

BASE_COLS = [
    "Sr No",
    "Date",
    "Reference No",
    "Return Period",
    "Description",
]

GROUPS = [
    "ITC Claimed",
    "ITC Reversal",
    "ITC Reclaimed",
    "Closing Balance",
]
TAX_HEADS = ["IGST", "CGST", "SGST", "CESS"]
NUMERIC_COLS = [f"{group} {head}" for group in GROUPS for head in TAX_HEADS]
ALL_COLS = BASE_COLS + NUMERIC_COLS
CLOSING_COLS = [f"Closing Balance {head}" for head in TAX_HEADS]


def _clean_numeric(val) -> Optional[float]:
    if isinstance(val, (int, float)):
        return float(val)
    if val is None:
        return None
    text = str(val).strip().strip('"').replace(",", "")
    if not text or text == "-":
        return None
    try:
        return float(text)
    except ValueError:
        return None


def _clean_text(val) -> Optional[str]:
    if val is None:
        return None
    text = str(val).strip().strip('"')
    return text or None


def _split_csv_line(line: str) -> List[str]:
    try:
        return next(csv.reader(io.StringIO(line)))
    except Exception:
        return line.split(",")


def _extract_metadata(lines: List[str]) -> Dict[str, str]:
    meta: Dict[str, str] = {}
    for line in lines[:10]:
        parts = [part.strip().strip('"') for part in line.split(",")]
        lowered = [part.lower() for part in parts]
        for key, label in (("gstin", "gstin"), ("legal_name", "name(legal)"), ("from", "from"), ("to", "to")):
            if label in lowered:
                idx = lowered.index(label)
                if idx + 1 < len(parts) and parts[idx + 1]:
                    meta[key] = parts[idx + 1]
    return meta


def _find_header_start(lines: List[str]) -> Optional[int]:
    pattern = re.compile(r"s\.?no\.?", re.IGNORECASE)
    for idx, line in enumerate(lines):
        if pattern.search(line):
            return idx
    return None


def parse_ecrr_csv(filepath: Path) -> Tuple[Dict[str, str], pd.DataFrame]:
    """Parse one ECRR CSV export into metadata and a normalized DataFrame."""
    text = filepath.read_text(encoding="utf-8", errors="replace")
    lines = text.splitlines()
    meta = _extract_metadata(lines)
    header_idx = _find_header_start(lines)
    if header_idx is None:
        return meta, pd.DataFrame(columns=ALL_COLS)

    records: List[Dict[str, object]] = []
    for line in lines[header_idx + 2 :]:
        if not line.strip():
            continue
        raw = _split_csv_line(line)
        if len(raw) < len(ALL_COLS):
            continue
        row: Dict[str, object] = {col: None for col in ALL_COLS}
        row["Sr No"] = _clean_numeric(raw[0])
        row["Date"] = _clean_text(raw[1])
        row["Reference No"] = _clean_text(raw[2])
        row["Return Period"] = _clean_text(raw[3])
        row["Description"] = _clean_text(raw[4])
        offset = len(BASE_COLS)
        for idx, col_name in enumerate(NUMERIC_COLS):
            row[col_name] = _clean_numeric(raw[offset + idx])
        records.append(row)

    return meta, pd.DataFrame(records, columns=ALL_COLS)


def _extract_closing_values(row: pd.Series) -> Dict[str, float]:
    return {col: float(row.get(col) or 0.0) for col in CLOSING_COLS}


def _closing_values_match(prev_vals: Dict[str, float], next_vals: Dict[str, float]) -> bool:
    for col in CLOSING_COLS:
        if abs(prev_vals.get(col, 0.0) - next_vals.get(col, 0.0)) > 0.01:
            return False
    return True


def _chunk_sort_key(filepath: Path) -> Tuple[date, str]:
    match = re.search(r"(\d{2})([A-Za-z]{3})(\d{4})", filepath.stem)
    if match:
        parsed = datetime.strptime("".join(match.groups()), "%d%b%Y").date()
        return parsed, filepath.name
    return date.min, filepath.name


def consolidate_ecrr_csvs(ecrr_folder: Path, *, progress_callback=None) -> Tuple[pd.DataFrame, Dict[str, str], List[str]]:
    """Merge all ECRR chunk CSVs into one DataFrame."""
    def _report(msg: str) -> None:
        logger.info(msg)
        if progress_callback:
            try:
                progress_callback(msg)
            except Exception:
                pass

    csv_files = monthly_ledger_csv_files(ecrr_folder, "ECRR")
    if not csv_files:
        raise FileNotFoundError(f"No ECRR monthly CSVs found in {ecrr_folder}")

    _report(f"ECRR Consolidation: Found {len(csv_files)} monthly file(s)")
    all_meta: Dict[str, str] = {}
    warn_msgs: List[str] = []
    chunk_frames: List[Tuple[Dict[str, str], pd.DataFrame]] = []
    for src in csv_files:
        _report(f"ECRR Consolidation: Parsing {src.name}")
        meta, df = parse_ecrr_csv(src)
        chunk_frames.append((meta, df))
        if not all_meta:
            all_meta = dict(meta)
        elif meta.get("to"):
            all_meta["to"] = meta["to"]

    merged_parts: List[pd.DataFrame] = []
    prev_close: Optional[Dict[str, float]] = None
    for chunk_idx, (_meta, df) in enumerate(chunk_frames):
        if df.empty:
            continue
        desc = df["Description"].fillna("").str.strip().str.lower()
        opening_rows = df[desc == "opening balance"]
        closing_rows = df[desc == "closing balance"]
        data_rows = df[(desc != "opening balance") & (desc != "closing balance")]

        if prev_close is not None and not opening_rows.empty:
            current_open = _extract_closing_values(opening_rows.iloc[0])
            if not _closing_values_match(prev_close, current_open):
                warn_msgs.append(
                    f"WARNING: Continuity mismatch between chunk {chunk_idx} and chunk {chunk_idx + 1}"
                )
            else:
                _report(f"ECRR Consolidation: Chunk {chunk_idx + 1} continuity OK")

        if chunk_idx == 0 and not opening_rows.empty:
            merged_parts.append(opening_rows)
        if not data_rows.empty:
            merged_parts.append(data_rows)
        if not closing_rows.empty:
            prev_close = _extract_closing_values(closing_rows.iloc[-1])
        if chunk_idx == len(chunk_frames) - 1 and not closing_rows.empty:
            merged_parts.append(closing_rows)

    if not merged_parts:
        raise ValueError("No ECRR rows found across all chunks")

    merged_df = pd.concat([part for part in merged_parts if not part.empty], ignore_index=True)
    merged_df["Sr No"] = range(1, len(merged_df) + 1)
    if all_meta.get("from"):
        opening_mask = merged_df["Description"].fillna("").str.strip().str.lower() == "opening balance"
        merged_df.loc[opening_mask, "Date"] = all_meta["from"]
    if all_meta.get("to"):
        closing_mask = merged_df["Description"].fillna("").str.strip().str.lower() == "closing balance"
        merged_df.loc[closing_mask, "Date"] = all_meta["to"]
    _report(f"ECRR Consolidation: Merged {len(merged_df)} rows ({len(csv_files)} monthly files)")
    return merged_df, all_meta, warn_msgs


def _detect_fy(ecrr_folder: Path, meta: Dict[str, str]) -> str:
    parent = ecrr_folder.parent.name
    if re.fullmatch(r"\d{4}-\d{2}", parent):
        return parent
    raw_from = meta.get("from")
    if raw_from:
        parsed = datetime.strptime(raw_from, "%d/%m/%Y").date()
        if parsed.month >= 4:
            return f"{parsed.year}-{str(parsed.year + 1)[2:]}"
        return f"{parsed.year - 1}-{str(parsed.year)[2:]}"
    return "UNKNOWN"


def _next_export_path(save_dir: Path, prefix: str, gstin_folder: str, fy_tag: str, date_tag: str) -> Path:
    save_dir.mkdir(parents=True, exist_ok=True)
    stem = f"{prefix} {fy_tag} {date_tag}"
    for idx in range(1, 1000):
        candidate = save_dir / f"{stem} {idx:03d}.xlsx"
        if not candidate.exists():
            return candidate
    raise RuntimeError(f"Could not allocate export filename in {save_dir}")


def export_ecrr_excel(
    ecrr_folder: Path,
    gstin_folder: str,
    *,
    output_dir: Optional[Path] = None,
    fy_tag_override: Optional[str] = None,
    hide_full_zero_columns: bool = False,
    colorful: bool = False,
    progress_callback=None,
) -> Optional[Path]:
    """Consolidate ECRR chunks and export them to Excel."""
    def _report(msg: str) -> None:
        logger.info(msg)
        if progress_callback:
            try:
                progress_callback(msg)
            except Exception:
                pass

    merged_df, meta, warn_msgs = consolidate_ecrr_csvs(ecrr_folder, progress_callback=progress_callback)
    if merged_df.empty:
        _report("ECRR Export: No data to export")
        return None

    export_df = merged_df.copy()
    if hide_full_zero_columns:
        zero_cols = []
        for col in NUMERIC_COLS:
            numeric_series = pd.to_numeric(export_df[col], errors="coerce").fillna(0)
            if (numeric_series == 0).all():
                zero_cols.append(col)
        if zero_cols:
            export_df = export_df.drop(columns=zero_cols)
            _report(f"ECRR Export: Hidden {len(zero_cols)} full-zero column(s)")

    save_dir = output_dir or ecrr_folder
    fy_tag = (str(fy_tag_override).strip() if fy_tag_override else "") or _detect_fy(ecrr_folder, meta)
    date_tag = datetime.now().strftime("%d%m%Y")
    out_path = _next_export_path(save_dir, "ECRR", gstin_folder, fy_tag, date_tag)
    _report(f"ECRR Export: Writing {out_path.name}")

    with excel_writer(out_path, 'ledger', metadata=dict(folder=gstin_folder, fy=fy_tag, names=(meta.get("trade_name"),), legal_name=meta.get("legal_name")), engine="openpyxl") as writer:
        export_df.to_excel(writer, index=False, sheet_name="ecrr")
        workbook = writer.book
        worksheet = writer.sheets["ecrr"]

        header_fill = PatternFill("solid", fgColor=("DCE6F1" if colorful else "D9D9D9"))
        accent_fill = PatternFill("solid", fgColor=("EAF3E2" if colorful else "EFEFEF"))
        header_font = Font(bold=True)

        for cell in worksheet[1]:
            cell.fill = header_fill
            cell.font = header_font
            cell.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)

        for idx, col_name in enumerate(export_df.columns, start=1):
            max_len = max(len(str(col_name)), *(len(str(v)) for v in export_df[col_name].fillna("")))
            worksheet.column_dimensions[worksheet.cell(row=1, column=idx).column_letter].width = min(max(max_len + 2, 12), 28)
            if col_name in NUMERIC_COLS:
                for row in range(2, worksheet.max_row + 1):
                    worksheet.cell(row=row, column=idx).number_format = "0.00"
                if colorful:
                    worksheet.cell(row=1, column=idx).fill = accent_fill

        worksheet.freeze_panes = "A2"

        if warn_msgs:
            warn_sheet = workbook.create_sheet("warnings")
            warn_sheet.append(["Warning"])
            warn_sheet["A1"].font = header_font
            for warning in warn_msgs:
                warn_sheet.append([warning])
            warn_sheet.column_dimensions["A"].width = 120

    _report(f"ECRR Export: Saved to {out_path}")
    return out_path


def _month_labels_between(start_date: date, end_date: date) -> List[str]:
    labels: List[str] = []
    cursor = date(start_date.year, start_date.month, 1)
    last = date(end_date.year, end_date.month, 1)
    while cursor <= last:
        labels.append(cursor.strftime("%b %Y"))
        next_month = cursor.month + 1
        next_year = cursor.year
        if next_month > 12:
            next_month = 1
            next_year += 1
        cursor = date(next_year, next_month, 1)
    return labels


def _parse_chunk_dates(filepath: Path) -> Optional[Tuple[date, date]]:
    match = re.search(
        r"ECRR_(\d{2}[A-Za-z]{3}\d{4})_(\d{2}[A-Za-z]{3}\d{4})",
        filepath.stem,
    )
    if not match:
        return None
    return (
        datetime.strptime(match.group(1), "%d%b%Y").date(),
        datetime.strptime(match.group(2), "%d%b%Y").date(),
    )


def get_last_downloaded_date_ecrr(ecrr_folder: Path) -> Optional[date]:
    return latest_monthly_ledger_end_date(ecrr_folder, "ECRR")


def scan_ecrr_coverage(ecrr_folder: Path) -> Dict[str, bool]:
    return monthly_ledger_coverage_labels(ecrr_folder, "ECRR")


def scan_ecrr_chunks_summary(ecrr_folder: Path) -> List[Dict[str, str]]:
    summary: List[Dict[str, str]] = []
    for src in monthly_ledger_csv_files(ecrr_folder, "ECRR"):
        parsed = _parse_chunk_dates(src)
        if not parsed:
            continue
        start_date, end_date = parsed
        summary.append(
            {
                "file": src.name,
                "from": start_date.strftime("%d/%m/%Y"),
                "to": end_date.strftime("%d/%m/%Y"),
            }
        )
    return summary
