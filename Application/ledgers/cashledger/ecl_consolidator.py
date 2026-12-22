"""Electronic Cash Ledger — CSV chunk consolidator.

Reads all ECL chunk CSVs from a client's ELECTRONIC_CASH_LEDGER folder,
validates continuity between chunks (Opening/Closing balance matching),
merges them into a single clean DataFrame, and exports to Excel.

Column naming convention (56 columns):
  8 base cols + 4 tax heads × 6 sub-cols × 2 groups (transaction + balance)
  Transaction cols: IGST.Tax, IGST.Interest, … CESS.Total
  Balance cols:     IGST.Cl. Bal.Tax, IGST.Cl. Bal.Interest, … CESS.Cl. Bal.Total
"""

from __future__ import annotations
from Application.excel_metadata import excel_writer

import re
import warnings as _warnings_mod
from datetime import date, datetime
from pathlib import Path
from typing import Dict, List, Optional, Tuple

import pandas as pd
from loguru import logger

from Application.ledgers.shared.file_discovery import (
    latest_monthly_ledger_end_date,
    monthly_ledger_coverage_labels,
    monthly_ledger_csv_files,
)
from Application.processing.clients.identity import resolve_client_legal_name

# ── Column schema ─────────────────────────────────────────────────────

BASE_COLS = [
    "Sr No",
    "Date",
    "Time",
    "Reporting Date",
    "Reference No",
    "Tax Period",
    "Description",
    "Transaction Type",
]

_TAX_HEADS = ["IGST", "CGST", "SGST", "CESS"]
_SUB_COLS = ["Tax", "Interest", "Penalty", "Fee", "Others", "Total"]

# Transaction amount columns (Debit/Credit)
TXN_COLS = [f"{h} {s}" for h in _TAX_HEADS for s in _SUB_COLS]

# Closing balance columns
BAL_COLS = [f"{h} Cl. Bal {s}" for h in _TAX_HEADS for s in _SUB_COLS]

ALL_COLS = BASE_COLS + TXN_COLS + BAL_COLS  # 56 total

# Balance column indices within a data row (0-indexed from first balance col)
_BAL_START_IDX = len(BASE_COLS) + len(TXN_COLS)  # col 32 in 0-indexed


# ── CSV parsing ───────────────────────────────────────────────────────

def _clean_numeric(val) -> Optional[float]:
    """Parse Indian-comma-formatted numbers like '2,58,028.00' to float."""
    # Handle numeric types directly
    if isinstance(val, (int, float)):
        return float(val)
    # Handle string types
    if not val:
        return None
    val_str = str(val)
    if val_str.strip() in ("-", ""):
        return None
    # Strip quotes, commas, whitespace
    cleaned = val_str.strip().strip('"').replace(",", "").strip()
    if not cleaned or cleaned == "-":
        return None
    try:
        return float(cleaned)
    except ValueError:
        return None


def _clean_date_str(val) -> Optional[str]:
    """Clean date string: remove stray quotes, return DD/MM/YYYY or None for '-'."""
    if not val:
        return None
    # Convert to string if not already
    val_str = str(val) if not isinstance(val, str) else val
    cleaned = val_str.strip().strip('"').strip()
    if not cleaned or cleaned == "-":
        return None
    # Remove double-quote artifacts like ""02/04/2025
    cleaned = cleaned.lstrip('"')
    return cleaned if cleaned else None


def _parse_date(val: str) -> Optional[date]:
    """Parse DD/MM/YYYY string to date object."""
    s = _clean_date_str(val)
    if not s:
        return None
    try:
        return datetime.strptime(s, "%d/%m/%Y").date()
    except ValueError:
        return None


def _extract_metadata(lines: List[str]) -> Dict[str, str]:
    """Extract GSTIN, Legal Name, From, To from the CSV header lines."""
    meta = {}
    for line in lines[:6]:
        if "GSTIN" in line:
            parts = line.split(",")
            for i, p in enumerate(parts):
                if p.strip() == "GSTIN" and i + 1 < len(parts):
                    meta["gstin"] = parts[i + 1].strip().strip('"')
        if "Name(Legal)" in line:
            parts = line.split(",")
            for i, p in enumerate(parts):
                if "Name(Legal)" in p and i + 1 < len(parts):
                    meta["legal_name"] = parts[i + 1].strip().strip('"')
        if ",From," in line:
            parts = line.split(",")
            for i, p in enumerate(parts):
                if p.strip() == "From" and i + 1 < len(parts):
                    meta["from"] = parts[i + 1].strip().strip('"')
        if ",To," in line or line.strip().endswith(",To,"):
            parts = line.split(",")
            for i, p in enumerate(parts):
                if p.strip() == "To" and i + 1 < len(parts):
                    val = parts[i + 1].strip().strip('"')
                    if val:
                        meta["to"] = val
    return meta


def _parse_data_rows(lines: List[str]) -> List[List[str]]:
    """Parse CSV data rows (skip header rows 1-8), return raw cell lists."""
    # Data starts at line index 8 (0-based), after:
    #   0: "Electronic Cash Ledger"
    #   1: blank
    #   2: GSTIN line
    #   3: Name line
    #   4: From line
    #   5: To line
    #   6: Header row 1
    #   7: Header row 2 (sub-columns)
    rows = []
    for line in lines[8:]:
        stripped = line.strip()
        if not stripped:
            continue
        # Split by comma, but handle quoted fields
        cells = _split_csv_line(stripped)
        if len(cells) < 10:
            continue
        rows.append(cells)
    return rows


def _split_csv_line(line: str) -> List[str]:
    """Split a CSV line respecting quoted fields. Handles stray double-quotes."""
    import csv
    import io
    try:
        reader = csv.reader(io.StringIO(line))
        return next(reader)
    except Exception:
        return line.split(",")


def parse_ecl_csv(filepath: Path) -> Tuple[Dict[str, str], pd.DataFrame]:
    """Parse a single ECL chunk CSV into metadata dict and DataFrame.

    Returns:
        (metadata, dataframe) where dataframe has columns matching ALL_COLS.
    """
    text = filepath.read_text(encoding="utf-8", errors="replace")
    lines = text.splitlines()

    meta = _extract_metadata(lines)
    raw_rows = _parse_data_rows(lines)

    records = []
    for raw in raw_rows:
        row = {}
        # Pad to 56 cells if needed
        cells = raw + [""] * max(0, 56 - len(raw))

        # Base columns (indices 0-7)
        row["Sr No"] = _clean_numeric(cells[0])
        row["Date"] = _clean_date_str(cells[1])
        row["Time"] = _clean_date_str(cells[2])
        row["Reporting Date"] = _clean_date_str(cells[3])
        row["Reference No"] = (str(cells[4]) if cells[4] else "").strip().strip('"').replace("-", "") or None
        row["Tax Period"] = (str(cells[5]) if cells[5] else "").strip().strip('"').replace("-", "") or None
        row["Description"] = (str(cells[6]) if cells[6] else "").strip().strip('"')
        row["Transaction Type"] = (str(cells[7]) if cells[7] else "").strip().strip('"').replace("-", "") or None

        # Transaction amount columns (indices 8-31)
        for i, col_name in enumerate(TXN_COLS):
            row[col_name] = _clean_numeric(cells[8 + i])

        # Balance columns (indices 32-55)
        for i, col_name in enumerate(BAL_COLS):
            row[col_name] = _clean_numeric(cells[32 + i])

        records.append(row)

    df = pd.DataFrame(records, columns=ALL_COLS)
    return meta, df


# ── Balance extraction and continuity ─────────────────────────────────

def _extract_balance_values(row: pd.Series) -> Dict[str, float]:
    """Extract all 24 balance values from a row as a dict."""
    return {col: float(row.get(col) or 0) for col in BAL_COLS}


def _balances_match(bal1: Dict[str, float], bal2: Dict[str, float]) -> bool:
    """Check if two balance dicts match exactly (all 24 values)."""
    for col in BAL_COLS:
        v1 = bal1.get(col, 0.0)
        v2 = bal2.get(col, 0.0)
        if abs(v1 - v2) > 0.01:
            return False
    return True


def _format_balance_diff(bal1: Dict[str, float], bal2: Dict[str, float]) -> str:
    """Format mismatched balance columns for warning message."""
    diffs = []
    for col in BAL_COLS:
        v1 = bal1.get(col, 0.0)
        v2 = bal2.get(col, 0.0)
        if abs(v1 - v2) > 0.01:
            diffs.append(f"  {col}: prev_closing={v1:,.2f}  next_opening={v2:,.2f}")
    return "\n".join(diffs)


# ── Sorting chunks by date ────────────────────────────────────────────

def _chunk_sort_key(filepath: Path) -> Tuple:
    """Sort key for chunk files by embedded date in filename or metadata."""
    name = filepath.stem
    # Try to extract start date from filename like ECL_01Apr2025_23Jun2025
    m = re.search(r"(\d{2})([A-Za-z]{3})(\d{4})", name)
    if m:
        try:
            return (datetime.strptime(f"{m.group(1)}{m.group(2)}{m.group(3)}", "%d%b%Y").date(),)
        except ValueError:
            pass
    # Try chunk number
    m2 = re.search(r"chunk(\d+)", name, re.IGNORECASE)
    if m2:
        return (date.min, int(m2.group(1)))
    return (date.min, 0, name)


# ── Main consolidation ────────────────────────────────────────────────

def consolidate_ecl_csvs(
    ecl_folder: Path,
    *,
    progress_callback=None,
) -> Tuple[pd.DataFrame, Dict[str, str], List[str]]:
    """Consolidate all ECL chunk CSVs from a folder into one DataFrame.

    Args:
        ecl_folder:        Path to the ELECTRONIC_CASH_LEDGER folder.
        progress_callback: Optional callable(msg: str) for status updates.

    Returns:
        (merged_df, metadata, warnings) where:
        - merged_df has single Opening Balance at top, Closing Balance at bottom,
          all intermediate Open/Close rows removed (if continuity passes).
        - metadata has gstin, legal_name, from, to for the full range.
        - warnings is a list of warning messages (continuity mismatches etc).
    """
    def _report(msg: str):
        logger.info(msg)
        if progress_callback:
            try:
                progress_callback(msg)
            except Exception:
                pass

    # Discover chunk CSVs (current naming pattern from downloader)
    csv_files = monthly_ledger_csv_files(ecl_folder, "ECL")
    if not csv_files:
        raise FileNotFoundError(f"No ECL monthly CSVs found in {ecl_folder}")

    _report(f"ECL Consolidation: Found {len(csv_files)} monthly file(s)")

    warn_msgs: List[str] = []
    all_meta: Dict[str, str] = {}
    chunk_frames: List[Tuple[Dict[str, str], pd.DataFrame]] = []

    for f in csv_files:
        _report(f"ECL Consolidation: Parsing {f.name}")
        meta, df = parse_ecl_csv(f)
        chunk_frames.append((meta, df))
        # Accumulate metadata — first chunk's from, last chunk's to
        if not all_meta:
            all_meta = dict(meta)
        else:
            if "to" in meta:
                all_meta["to"] = meta["to"]

    # Validate continuity and merge
    merged_rows: List[pd.DataFrame] = []
    prev_closing_bal: Optional[Dict[str, float]] = None

    for chunk_idx, (meta, df) in enumerate(chunk_frames):
        if df.empty:
            continue

        # Identify Opening/Closing Balance rows
        is_opening = df["Description"].str.strip().str.lower() == "opening balance"
        is_closing = df["Description"].str.strip().str.lower() == "closing balance"
        opening_rows = df[is_opening]
        closing_rows = df[is_closing]
        data_rows = df[~is_opening & ~is_closing]

        # Continuity check: previous chunk's closing == this chunk's opening
        if prev_closing_bal is not None and not opening_rows.empty:
            curr_opening_bal = _extract_balance_values(opening_rows.iloc[0])
            if _balances_match(prev_closing_bal, curr_opening_bal):
                _report(f"ECL Consolidation: Chunk {chunk_idx + 1} continuity OK ✓")
            else:
                diff_msg = _format_balance_diff(prev_closing_bal, curr_opening_bal)
                warn = (
                    f"WARNING: Continuity mismatch between chunk {chunk_idx} closing "
                    f"and chunk {chunk_idx + 1} opening:\n{diff_msg}"
                )
                warn_msgs.append(warn)
                _report(warn)

        # First chunk: keep Opening Balance row
        if chunk_idx == 0 and not opening_rows.empty:
            merged_rows.append(opening_rows)

        # Add data rows (excluding Opening/Closing)
        if not data_rows.empty:
            merged_rows.append(data_rows)

        # Update closing balance for continuity check with next chunk
        if not closing_rows.empty:
            prev_closing_bal = _extract_balance_values(closing_rows.iloc[-1])

        # Last chunk: keep Closing Balance row
        if chunk_idx == len(chunk_frames) - 1 and not closing_rows.empty:
            merged_rows.append(closing_rows)

    if not merged_rows:
        raise ValueError("No data rows found across all chunks")

    # Filter out empty frames to avoid FutureWarning on concat with all-NA frames
    merged_rows = [f for f in merged_rows if not f.empty]
    with _warnings_mod.catch_warnings():
        _warnings_mod.filterwarnings("ignore", category=FutureWarning, message=".*empty or all-NA.*")
        merged_df = pd.concat(merged_rows, ignore_index=True)

    # Re-number Sr No
    merged_df["Sr No"] = range(1, len(merged_df) + 1)

    # Set Opening Balance date to the full range start, Closing to the range end
    if all_meta.get("from"):
        opening_mask = merged_df["Description"].str.strip().str.lower() == "opening balance"
        merged_df.loc[opening_mask, "Date"] = all_meta["from"]

    if all_meta.get("to"):
        closing_mask = merged_df["Description"].str.strip().str.lower() == "closing balance"
        merged_df.loc[closing_mask, "Date"] = all_meta["to"]

    _report(f"ECL Consolidation: Merged {len(merged_df)} rows ({len(csv_files)} monthly files)")

    return merged_df, all_meta, warn_msgs


# ── Excel export ──────────────────────────────────────────────────────

def _next_export_path(output_dir: Path, return_type: str, gstin_folder: str, fy_tag: str, date_tag: str) -> Path:
    """Return next available export path with space-separated name and numeric suffix.
    
    Pattern matches GSTR2B_Conso exports: "{type} {gstin} {fy} {date} {seq:03d}.xlsx"
    """
    safe_type = re.sub(r"\s+", " ", str(return_type or "").replace("_", " ").strip())
    safe_gstin = re.sub(r"\s+", " ", str(gstin_folder or "").replace("_", " ").strip())
    safe_fy = re.sub(r"\s+", " ", str(fy_tag or "").replace("_", " ").strip())
    safe_date = re.sub(r"\s+", " ", str(date_tag or "").replace("_", " ").strip())
    seq = 1
    while True:
        filename = f"{safe_type} {safe_gstin} {safe_fy} {safe_date} {seq:03d}.xlsx".strip()
        candidate = output_dir / filename
        if not candidate.exists():
            return candidate
        seq += 1


def export_ecl_excel(
    ecl_folder: Path,
    gstin_folder: str,
    *,
    output_dir: Optional[Path] = None,
    fy_tag_override: Optional[str] = None,
    hide_full_zero_columns: bool = False,
    hide_total_columns: bool = False,
    colorful: bool = False,
    progress_callback=None,
) -> Optional[Path]:
    """Consolidate ECL chunks and export to a formatted Excel file.

    Args:
        ecl_folder:        Path to ELECTRONIC_CASH_LEDGER folder containing chunk CSVs.
        gstin_folder:      GSTIN_TradeName folder name (for filename).
        output_dir:        Where to save the Excel. Defaults to ecl_folder.
        fy_tag_override:   Optional explicit FY label for filename (e.g., "2023-24_to_2025-26").
        hide_full_zero_columns:
                 If True, drop numeric ECL columns whose values are all
                 zero/blank across the full merged dataset.
        hide_total_columns:
             If True, drop all numeric ECL columns that represent
             "Total" amounts.
        colorful:          If True, apply color coding to rows by transaction type
                           (green for Credit, yellow for Debit, blue for Balance rows).
        progress_callback: Optional callable(msg: str).

    Returns:
        Path to the saved Excel file, or None if no data.
    """
    from openpyxl.styles import Alignment, Border, Font, PatternFill, Side, numbers
    from openpyxl.utils import get_column_letter

    def _report(msg: str):
        logger.info(msg)
        if progress_callback:
            try:
                progress_callback(msg)
            except Exception:
                pass

    merged_df, meta, warn_msgs = consolidate_ecl_csvs(
        ecl_folder, progress_callback=progress_callback,
    )

    if merged_df.empty:
        _report("ECL Export: No data to export")
        return None

    # Determine output path
    save_dir = output_dir or ecl_folder
    save_dir = Path(save_dir)
    save_dir.mkdir(parents=True, exist_ok=True)

    date_tag = datetime.now().strftime("%d%m%Y")
    fy_tag = (str(fy_tag_override).strip() if fy_tag_override else "") or _detect_fy(ecl_folder, meta)
    out_path = _next_export_path(save_dir, "ECL", gstin_folder, fy_tag, date_tag)

    # Convert date strings to proper dates for Excel
    _convert_dates_to_excel(merged_df)

    # Convert numeric columns to float type
    for col in TXN_COLS + BAL_COLS:
        merged_df[col] = pd.to_numeric(merged_df[col], errors="coerce")

    if hide_full_zero_columns:
        zero_cols: List[str] = []
        for col in TXN_COLS + BAL_COLS:
            if col not in merged_df.columns:
                continue
            series = merged_df[col].fillna(0)
            try:
                is_all_zero = bool((series.abs() <= 0).all())
            except Exception:
                is_all_zero = False
            if is_all_zero:
                zero_cols.append(col)

        if zero_cols:
            merged_df = merged_df.drop(columns=zero_cols)
            _report(f"ECL Export: Hidden {len(zero_cols)} full-zero column(s)")

    if hide_total_columns:
        total_cols = [col for col in (TXN_COLS + BAL_COLS) if col in merged_df.columns and col.endswith(" Total")]
        if total_cols:
            merged_df = merged_df.drop(columns=total_cols)
            _report(f"ECL Export: Hidden {len(total_cols)} total column(s)")

    # Write to Excel with metadata header rows
    _report(f"ECL Export: Writing {out_path.name}")

    with excel_writer(out_path, 'ledger', metadata=dict(folder=gstin_folder, fy=fy_tag, names=(meta.get("trade_name"),), legal_name=meta.get("legal_name")), engine="openpyxl") as writer:
        # Write data starting at row 4 (rows 1-2 = metadata, row 3 = column headers)
        merged_df.to_excel(writer, sheet_name="Cash Ledger", index=False, startrow=2)

        wb = writer.book
        ws = wb["Cash Ledger"]

        # Insert metadata rows at top
        gstin = meta.get("gstin", "")
        legal_name = _name_from_gstin_folder(gstin_folder, client_root=Path(output_dir or ecl_folder).resolve())
        from_date = meta.get("from", "")
        to_date = meta.get("to", "")

        meta_font = Font(bold=True, size=11)
        ws.cell(row=1, column=1, value="GSTIN").font = meta_font
        ws.cell(row=1, column=2, value=gstin)
        ws.cell(row=1, column=4, value="Legal Name").font = meta_font
        ws.cell(row=1, column=5, value=legal_name)

        ws.cell(row=2, column=1, value="From").font = meta_font
        ws.cell(row=2, column=2, value=from_date)
        ws.cell(row=2, column=4, value="To").font = meta_font
        ws.cell(row=2, column=5, value=to_date)
        ws.cell(row=2, column=7, value="Generated").font = meta_font
        ws.cell(row=2, column=8, value=datetime.now().strftime("%d/%m/%Y %H:%M"))

        # Build visible column groups (some may be dropped by PrettyExport options).
        base_col_idxs: List[int] = []
        txn_col_idxs: List[int] = []
        bal_col_idxs: List[int] = []
        desc_col_idx: Optional[int] = None
        type_col_idx: Optional[int] = None

        for col in range(1, ws.max_column + 1):
            header = str(ws.cell(row=3, column=col).value or "").strip()
            if header in BASE_COLS:
                base_col_idxs.append(col)
            if header in TXN_COLS:
                txn_col_idxs.append(col)
            if header in BAL_COLS:
                bal_col_idxs.append(col)
            if header == "Description":
                desc_col_idx = col
            elif header == "Transaction Type":
                type_col_idx = col

        # Format header row (row 3)
        header_align = Alignment(horizontal="center", vertical="center", wrap_text=True)
        if colorful:
            # Screenshot-style top headers: navy for normal sections, blue for closing balances.
            header_font = Font(bold=True, size=10, color="FFFFFF")
            header_navy_fill = PatternFill(start_color="1F2D40", end_color="1F2D40", fill_type="solid")
            header_blue_fill = PatternFill(start_color="2A58C9", end_color="2A58C9", fill_type="solid")

            for col in range(1, ws.max_column + 1):
                cell = ws.cell(row=3, column=col)
                cell.font = header_font
                cell.fill = header_blue_fill if col in bal_col_idxs else header_navy_fill
                cell.alignment = header_align
        else:
            header_font = Font(bold=True, size=10)
            header_fill = PatternFill(start_color="D9E1F2", end_color="D9E1F2", fill_type="solid")
            for col in range(1, ws.max_column + 1):
                cell = ws.cell(row=3, column=col)
                cell.font = header_font
                cell.fill = header_fill
                cell.alignment = header_align

        # Format numeric columns
        num_fmt = '#,##0.00'
        num_cols_start = len(BASE_COLS) + 1  # 1-indexed
        num_cols_end = ws.max_column

        if num_cols_end >= num_cols_start:
            for row in range(4, ws.max_row + 1):
                for col in range(num_cols_start, num_cols_end + 1):
                    cell = ws.cell(row=row, column=col)
                    if cell.value is not None:
                        cell.number_format = num_fmt

        # Date column formatting
        date_col_indices = []
        for col in range(1, ws.max_column + 1):
            header = str(ws.cell(row=3, column=col).value or "")
            if header in ("Date", "Reporting Date"):
                date_col_indices.append(col)

        for col_idx in date_col_indices:
            for row in range(4, ws.max_row + 1):
                cell = ws.cell(row=row, column=col_idx)
                if isinstance(cell.value, (datetime, date)):
                    cell.number_format = "DD/MM/YYYY"

        # Auto-fit column widths
        for col in range(1, ws.max_column + 1):
            header_val = str(ws.cell(row=3, column=col).value or "")
            max_len = len(header_val)
            # Sample first 50 data rows for width
            for row in range(4, min(ws.max_row + 1, 54)):
                v = ws.cell(row=row, column=col).value
                if v is not None:
                    max_len = max(max_len, len(str(v)))
            width = min(25.0, max(8.0, float(max_len) + 2.0))
            ws.column_dimensions[get_column_letter(col)].width = width

        # Freeze panes below header (row 3) and after base cols
        ws.freeze_panes = "A4"

        # Add auto-filter on the header row
        ws.auto_filter.ref = f"A3:{get_column_letter(ws.max_column)}{ws.max_row}"

        # Add visible borders across exported content area.
        thin_side = Side(style="medium", color="FFFFFF")
        content_border = Border(left=thin_side, right=thin_side, top=thin_side, bottom=thin_side)
        for row in range(1, ws.max_row + 1):
            for col in range(1, ws.max_column + 1):
                ws.cell(row=row, column=col).border = content_border

        # Apply color coding if requested
        if colorful:
            # Match the stronger export/reco palette used in 2B purchase reco.
            opening_closing_fill = PatternFill(start_color="D1ECF1", end_color="D1ECF1", fill_type="solid")  # light blue
            credit_fill = PatternFill(start_color="E9F7EF", end_color="E9F7EF", fill_type="solid")  # light green
            debit_fill = PatternFill(start_color="FFCC99", end_color="FFCC99", fill_type="solid")  # light peach/orange
            closing_bal_fill = PatternFill(start_color="D1ECF1", end_color="D1ECF1", fill_type="solid")  # light blue
            closing_bal_text_color = "1F4E78"

            non_bal_col_idxs = base_col_idxs + txn_col_idxs

            # Closing-balance columns always have blue tint and blue text.
            for row in range(4, ws.max_row + 1):
                for col in bal_col_idxs:
                    cell = ws.cell(row=row, column=col)
                    cell.fill = closing_bal_fill
                    if cell.value is not None and str(cell.value).strip() != "":
                        src_font = cell.font
                        cell.font = Font(
                            name=src_font.name,
                            size=src_font.size,
                            bold=src_font.bold,
                            italic=src_font.italic,
                            vertAlign=src_font.vertAlign,
                            underline=None,
                            strike=src_font.strike,
                            color=closing_bal_text_color,
                        )

            # Apply row bands only on non-closing columns.
            if desc_col_idx and type_col_idx:
                for row in range(4, ws.max_row + 1):
                    desc_val = str(ws.cell(row=row, column=desc_col_idx).value or "").strip().lower()
                    type_val = str(ws.cell(row=row, column=type_col_idx).value or "").strip().lower()

                    fill = None
                    if "opening balance" in desc_val or "closing balance" in desc_val:
                        fill = opening_closing_fill
                    elif "credit" in type_val:
                        fill = credit_fill
                    elif "debit" in type_val:
                        fill = debit_fill

                    if fill is not None:
                        for col in non_bal_col_idxs:
                            ws.cell(row=row, column=col).fill = fill

        # Add warnings sheet if any
        if warn_msgs:
            ws_warn = wb.create_sheet("Warnings")
            ws_warn.cell(row=1, column=1, value="Warning").font = Font(bold=True)
            for i, w in enumerate(warn_msgs, 2):
                ws_warn.cell(row=i, column=1, value=w)
            ws_warn.column_dimensions["A"].width = 100

    _report(f"ECL Export: Saved to {out_path}")
    return out_path


def _detect_fy(ecl_folder: Path, meta: Dict[str, str]) -> str:
    """Detect FY string from folder path or metadata."""
    # Try parent folder name (e.g., "2025-26")
    parent = ecl_folder.parent.name
    if re.match(r"\d{4}-\d{2}$", parent):
        return parent
    # Try from metadata
    from_str = meta.get("from", "")
    if from_str:
        try:
            d = datetime.strptime(from_str, "%d/%m/%Y").date()
            if d.month >= 4:
                return f"{d.year}-{str(d.year + 1)[2:]}"
            return f"{d.year - 1}-{str(d.year)[2:]}"
        except ValueError:
            pass
    return "UNKNOWN"


def _convert_dates_to_excel(df: pd.DataFrame) -> None:
    """Convert date string columns to proper datetime objects for Excel formatting."""
    for col in ("Date", "Reporting Date"):
        if col in df.columns:
            df[col] = df[col].apply(_parse_date)


def _name_from_gstin_folder(gstin_folder: str, client_root: Optional[Path] = None) -> str:
    """Resolve the saved legal/display name for a client folder."""
    if client_root is not None:
        try:
            current = Path(client_root).resolve()
            for candidate in (current, *current.parents):
                if candidate.name == str(gstin_folder or "").strip():
                    return resolve_client_legal_name(candidate.parent, gstin_folder=gstin_folder)
        except Exception:
            pass
    s = str(gstin_folder or "").strip()
    if "_" in s:
        return s.split("_", 1)[1].replace("_", " ").strip()
    return ""


# ── Append logic (re-download & extend) ──────────────────────────────

def get_last_downloaded_date(ecl_folder: Path) -> Optional[date]:
    """Get the last 'To' date across all chunk CSVs in the folder.

    Used to determine the overlap date when re-downloading.
    """
    return latest_monthly_ledger_end_date(ecl_folder, "ECL")


# ── ECL status scanning for GUI ──────────────────────────────────────

def scan_ecl_coverage(ecl_folder: Path) -> Dict[str, bool]:
    """Scan ECL chunk CSVs and return per-month coverage as a dict.

    Each key is a month string like "Apr 2025", "May 2025", …, "Mar 2026".
    Value is True if that month is fully covered by downloaded chunks.

    This reads the From/To dates in each chunk CSV's metadata to build
    a set of covered days, then checks each month in the FY.
    """
    return monthly_ledger_coverage_labels(ecl_folder, "ECL")


def scan_ecl_chunks_summary(ecl_folder: Path) -> List[Dict[str, str]]:
    """Return a summary list of chunk CSVs with their date ranges and row counts.

    Each dict has keys: filename, from, to, rows.
    """
    csv_files = monthly_ledger_csv_files(ecl_folder, "ECL")
    summaries = []
    for f in csv_files:
        try:
            text = f.read_text(encoding="utf-8", errors="replace")
            lines = text.splitlines()
            meta = _extract_metadata(lines)
            data_rows = _parse_data_rows(lines)
            summaries.append({
                "filename": f.name,
                "from": meta.get("from", "?"),
                "to": meta.get("to", "?"),
                "rows": str(len(data_rows)),
            })
        except Exception:
            summaries.append({
                "filename": f.name,
                "from": "?",
                "to": "?",
                "rows": "?",
            })
    return summaries
