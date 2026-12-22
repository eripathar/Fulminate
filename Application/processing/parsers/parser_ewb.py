"""E-Way Bill (EWB) parser — single-file parser for all EWB portal download formats.

Supported input formats:
  1. Folder with individual section files:
       b2b.csv / b2cl.csv / exp.csv / hsn.csv / b2cs.csv
       (or .xlsx equivalents — CSV preferred when both present)
  2. Single .xlsx / .xls workbook (multi-sheet combined EWB export)
  3. Single .csv file (section auto-detected from filename)
  4. Portal .tar.gz archive (>500 invoices download):
       Portal downloads a EWBReport.tar.gz → extract → find Excel inside → parse

This file is intentionally MONOLITHIC.
  Parser files are exempt when all content is cohesive (alias table + section parsers
  + public API) and splitting would add import complexity without structural benefit.
  Also: "surgical edits only; no broad refactors unless asked"

Import path for consumers:
  from Application.processing.parsers.parser_ewb import parse_ewb

File location convention (wired later):
  Downloads/<GSTIN_TradeName>/<FY>/EWB/
  # TODO: Replace hard-coded path resolution with Application/path_layout.py
  #       once ewb_dir() is added to path_layout.py.
  # Original files remain authoritative; SQLite stores metadata only.
"""

from __future__ import annotations

import math
import tarfile
import tempfile
import warnings
from Application.processing.source_files.read_files import ArchiveSafetyError, extract_source_tar, read_source_bytes, validated_source_bytes
import io
from pathlib import Path
from typing import Dict, List, Optional, Union

import pandas as pd

from Application.processing.parsers.parser_ewaybill_portal import parse_ewaybill_portal_file


# ===========================================================================
# SECTION 1: Column alias table
# canonical_name -> list of known aliases (case-insensitive match)
# ===========================================================================

COL_ALIASES: Dict[str, List[str]] = {
    "recipient_gstin": [
        "gstin/uin of recipient", "gstin of recipient", "recipient gstin",
        "ctin", "gstin/uin",
    ],
    "trade_name": [
        "receiver name", "trade name", "recipient name", "legal name",
    ],
    "document_no": [
        "invoice number", "invoice no", "invoice no.", "inv no", "inv. no.",
        "note number", "note no", "document number", "doc no",
    ],
    "document_date": [
        "invoice date", "invoice dt", "inv date", "inv dt",
        "note date", "note dt", "document date",
    ],
    "document_value": [
        "invoice value", "note value", "document value", "total value",
    ],
    "place_of_supply": [
        "place of supply", "pos", "place of supply (name of state/ut)",
    ],
    "reverse_charge": [
        "reverse charge", "rchrg", "reverse charge applicable",
    ],
    "invoice_type": [
        "invoice type", "supply type", "inv type",
    ],
    "ecommerce_gstin": [
        "e-commerce gstin", "ecommerce gstin", "eco gstin", "etin",
    ],
    "rate": [
        "rate", "gst rate", "tax rate", "rate of tax",
    ],
    "applicable_tax_rate_pct": [
        "applicable % of tax rate", "applicable % tax rate",
        "differential % of tax rate", "applicable percentage of tax rate",
    ],
    "taxable_value": [
        "taxable value", "taxable val", "taxable amount",
    ],
    "cess": [
        "cess amount", "cess", "cess amt",
    ],
    "sale_from_bonded_wh": [
        "sale from bonded wh", "sale from bonded warehouse",
        "bonded warehouse", "bonded wh",
    ],
    "export_type": [
        "export type", "exp type",
    ],
    "port_code": [
        "port code", "port",
    ],
    "shipping_bill_no": [
        "shipping bill number", "shipping bill no", "sb no", "sb number",
    ],
    "shipping_bill_date": [
        "shipping bill date", "sb date", "sb dt",
    ],
    "hsn_code": [
        "hsn", "hsn code", "hsn/sac", "hsn_sc",
    ],
    "description": [
        "description", "desc", "goods description", "item description",
    ],
    "uqc": [
        "uqc", "unit", "unit quantity code",
    ],
    "quantity": [
        "total quantity", "qty", "quantity",
    ],
    "igst": [
        "integrated tax amount", "integrated tax", "igst", "iamt",
    ],
    "cgst": [
        "central tax amount", "central tax", "cgst", "camt",
    ],
    "sgst": [
        "state/ut tax amount", "state/ut tax", "sgst", "state tax", "samt",
    ],
    "ur_type": [
        "ur type", "type", "supply type to ur",
    ],
}

# Reverse lookup: lowercased alias → canonical
ALIAS_TO_CANONICAL: Dict[str, str] = {
    alias.lower().strip(): canonical
    for canonical, aliases in COL_ALIASES.items()
    for alias in aliases
}


# ===========================================================================
# SECTION 2: DataFrame helpers
# ===========================================================================

def _normalise_columns(df: pd.DataFrame) -> pd.DataFrame:
    """Rename DataFrame columns to canonical names using alias table."""
    rename = {
        col: ALIAS_TO_CANONICAL[str(col).lower().strip()]
        for col in df.columns
        if str(col).lower().strip() in ALIAS_TO_CANONICAL
    }
    return df.rename(columns=rename)


def _tuple_rows(df: pd.DataFrame):
    columns = tuple(df.columns)
    for values in df.itertuples(index=False, name=None):
        yield dict(zip(columns, values))


def _safe_str(val) -> str:
    """Convert cell value to clean string; NaN/None → ''."""
    if val is None:
        return ""
    try:
        if isinstance(val, float) and math.isnan(val):
            return ""
    except Exception:
        pass
    return str(val).strip()


def _safe_float(val) -> float:
    """Convert cell value to float; NaN/None/blank → 0.0."""
    if val is None:
        return 0.0
    try:
        if isinstance(val, float) and math.isnan(val):
            return 0.0
    except Exception:
        pass
    try:
        cleaned = str(val).replace(",", "").strip()
        return float(cleaned) if cleaned else 0.0
    except (ValueError, TypeError):
        return 0.0


def _skip_header_rows(df: pd.DataFrame) -> pd.DataFrame:
    """Skip non-data metadata rows at the top of EWB Excel/CSV sheets.

    EWB Excel portal downloads often have 1-3 metadata rows before the real
    column header (e.g., "Summary Report", "Period: Apr-2024"). This function
    scans the first 10 rows, finds the real header row by checking how many
    known aliases it contains, and re-slices the DataFrame accordingly.
    """
    known_aliases = set(ALIAS_TO_CANONICAL.keys())
    for idx in range(min(10, len(df))):
        row_values = {
            str(v).lower().strip()
            for v in df.iloc[idx].values
            if pd.notna(v) and str(v).strip()
        }
        if len(row_values & known_aliases) >= 2:
            new_df = df.iloc[idx + 1:].copy()
            new_df.columns = list(df.iloc[idx])
            return new_df.reset_index(drop=True)
    return df


def _base_row(section: str) -> dict:
    """Return a zeroed canonical base row dict for the given section."""
    return {
        "source": "EWB",
        "section": section,
        "recipient_gstin": "",
        "trade_name": "",
        "document_no": "",
        "document_date": "",
        "document_value": 0.0,
        "place_of_supply": "",
        "reverse_charge": "",
        "invoice_type": "",
        "ecommerce_gstin": "",
        "rate": 0.0,
        "applicable_tax_rate_pct": "",
        "taxable_value": 0.0,
        "cess": 0.0,
        "export_type": "",
        "port_code": "",
        "shipping_bill_no": "",
        "shipping_bill_date": "",
        "hsn_code": "",
        "description": "",
        "uqc": "",
        "quantity": 0.0,
        "igst": 0.0,
        "cgst": 0.0,
        "sgst": 0.0,
        "sale_from_bonded_wh": "",
        "ur_type": "",
        "note_type": "",
    }


def _infer_section_from_portal_row(row: dict) -> str:
    """Infer a canonical EWB section from a raw portal row."""
    supply_type = _safe_str(row.get("Supply Type", "")).lower()
    to_gstin = _safe_str(row.get("TO GSTIN", "")).upper()
    doc_type = _safe_str(row.get("Doc.Type", "")).lower()

    if "export" in supply_type or to_gstin == "URP":
        return "EXP"
    if "credit note" in doc_type:
        return "CDNR"
    if "debit note" in doc_type:
        return "CDNR"
    return "B2B"


def _portal_row_to_canonical(row: dict) -> dict:
    """Convert a raw portal export row into the canonical EWB schema."""
    section = _infer_section_from_portal_row(row)
    canonical = _base_row(section)
    canonical["recipient_gstin"] = _safe_str(row.get("TO GSTIN", ""))
    canonical["trade_name"] = _safe_str(row.get("TO GSTIN Info", ""))
    canonical["document_no"] = _safe_str(row.get("Doc.No", ""))
    canonical["document_date"] = row.get("Doc.Date Parsed") or _safe_str(row.get("Doc.Date", ""))
    canonical["document_value"] = _safe_float(row.get("Total Invoice Value", row.get("Document Value", 0)))
    canonical["place_of_supply"] = _safe_str(row.get("Place Of Supply", row.get("POS", "")))
    canonical["invoice_type"] = _safe_str(row.get("Doc.Type", ""))
    canonical["rate"] = _safe_float(row.get("Rate", row.get("GST Rate", 0)))
    canonical["taxable_value"] = _safe_float(row.get("Assessable Value", 0))
    canonical["cess"] = _safe_float(row.get("CESS Value", 0))
    canonical["hsn_code"] = _safe_str(row.get("Main HSN Code", ""))
    canonical["description"] = _safe_str(row.get("Main HSN Desc", ""))
    canonical["quantity"] = _safe_float(row.get("No of Items", 0))
    canonical["igst"] = _safe_float(row.get("IGST Value", 0))
    canonical["cgst"] = _safe_float(row.get("CGST Value", 0))
    canonical["sgst"] = _safe_float(row.get("SGST Value", 0))
    canonical["ur_type"] = "URP" if canonical["recipient_gstin"].upper() == "URP" else ""
    return canonical


def _looks_like_html(raw: bytes) -> bool:
    sample = raw.lstrip()[:1024].lower()
    return sample.startswith((b"<", b"\xef\xbb\xbf<")) and any(
        marker in sample for marker in (b"<table", b"<style", b"<html", b"<div")
    )


# ===========================================================================
# SECTION 3: Per-section parse functions
# ===========================================================================

def _parse_b2b(df: pd.DataFrame) -> List[dict]:
    """Parse EWB B2B / SEZ / DE section.

    EWB B2B columns (13 — confirmed from live portal download):
      GSTIN/UIN of Recipient | Receiver Name | Invoice Number | Invoice date |
      Invoice Value | Place Of Supply | Reverse Charge | Invoice Type |
      E-Commerce GSTIN | Rate | Applicable % of Tax Rate | Taxable Value | Cess Amount

    Column ORDER differs from GSTR-1 B2B — always matched by name, not position.
    No IGST/CGST/SGST split in EWB B2B (only HSN section has that breakdown).
    """
    df = _normalise_columns(df)
    rows: List[dict] = []
    for r in _tuple_rows(df):
        row = _base_row("B2B")
        row["recipient_gstin"]         = _safe_str(r.get("recipient_gstin", ""))
        row["trade_name"]              = _safe_str(r.get("trade_name", ""))
        row["document_no"]             = _safe_str(r.get("document_no", ""))
        row["document_date"]           = _safe_str(r.get("document_date", ""))
        row["document_value"]          = _safe_float(r.get("document_value", 0))
        row["place_of_supply"]         = _safe_str(r.get("place_of_supply", ""))
        row["reverse_charge"]          = _safe_str(r.get("reverse_charge", ""))
        row["invoice_type"]            = _safe_str(r.get("invoice_type", ""))
        row["ecommerce_gstin"]         = _safe_str(r.get("ecommerce_gstin", ""))
        row["rate"]                    = _safe_float(r.get("rate", 0))
        row["applicable_tax_rate_pct"] = _safe_str(r.get("applicable_tax_rate_pct", ""))
        row["taxable_value"]           = _safe_float(r.get("taxable_value", 0))
        row["cess"]                    = _safe_float(r.get("cess", 0))
        if not row["document_no"]:
            continue  # skip blank/summary rows
        rows.append(row)
    return rows


def _parse_b2cl(df: pd.DataFrame) -> List[dict]:
    """Parse EWB B2CL section.

    EWB B2CL columns (10):
      Invoice Number | Invoice date | Invoice Value | Place Of Supply |
      Applicable % of Tax Rate | Rate | Taxable Value | Cess Amount |
      E-Commerce GSTIN | Sale from Bonded WH

    'Sale from Bonded WH' is unique to EWB B2CL (absent in GSTR-1 B2CL).
    Preserved in output for transparency; flagged in reco notes if Y.
    """
    df = _normalise_columns(df)
    rows: List[dict] = []
    for r in _tuple_rows(df):
        row = _base_row("B2CL")
        row["document_no"]             = _safe_str(r.get("document_no", ""))
        row["document_date"]           = _safe_str(r.get("document_date", ""))
        row["document_value"]          = _safe_float(r.get("document_value", 0))
        row["place_of_supply"]         = _safe_str(r.get("place_of_supply", ""))
        row["applicable_tax_rate_pct"] = _safe_str(r.get("applicable_tax_rate_pct", ""))
        row["rate"]                    = _safe_float(r.get("rate", 0))
        row["taxable_value"]           = _safe_float(r.get("taxable_value", 0))
        row["cess"]                    = _safe_float(r.get("cess", 0))
        row["ecommerce_gstin"]         = _safe_str(r.get("ecommerce_gstin", ""))
        row["sale_from_bonded_wh"]     = _safe_str(r.get("sale_from_bonded_wh", ""))
        if not row["document_no"]:
            continue
        rows.append(row)
    return rows


def _parse_exp(df: pd.DataFrame) -> List[dict]:
    """Parse EWB EXP (Exports) section.

    EWB EXP columns (11):
      Export Type | Invoice Number | Invoice date | Invoice Value |
      Port Code | Shipping Bill Number | Shipping Bill Date |
      Rate | Applicable % of Tax Rate | Taxable Value | Cess Amount

    No IGST/CGST/SGST. No recipient GSTIN (export supply).
    """
    df = _normalise_columns(df)
    rows: List[dict] = []
    for r in _tuple_rows(df):
        row = _base_row("EXP")
        row["export_type"]             = _safe_str(r.get("export_type", ""))
        row["document_no"]             = _safe_str(r.get("document_no", ""))
        row["document_date"]           = _safe_str(r.get("document_date", ""))
        row["document_value"]          = _safe_float(r.get("document_value", 0))
        row["port_code"]               = _safe_str(r.get("port_code", ""))
        row["shipping_bill_no"]        = _safe_str(r.get("shipping_bill_no", ""))
        row["shipping_bill_date"]      = _safe_str(r.get("shipping_bill_date", ""))
        row["rate"]                    = _safe_float(r.get("rate", 0))
        row["applicable_tax_rate_pct"] = _safe_str(r.get("applicable_tax_rate_pct", ""))
        row["taxable_value"]           = _safe_float(r.get("taxable_value", 0))
        row["cess"]                    = _safe_float(r.get("cess", 0))
        if not row["document_no"]:
            continue
        rows.append(row)
    return rows


def _parse_hsn(df: pd.DataFrame, section_label: str = "HSN") -> List[dict]:
    """Parse EWB HSN summary section.

    EWB HSN columns (10 — note: 'Rate' absent in some portal versions):
      HSN | Description | UQC | Total Quantity | Total Value |
      Taxable Value | Integrated Tax Amount | Central Tax Amount |
      State/UT Tax Amount | Cess Amount

    HSN is the ONLY EWB section that has IGST/CGST/SGST split.
    Used for aggregate HSN-level reco against GSTR-1 HSN and E-Invoice HSN.
    """
    df = _normalise_columns(df)
    rows: List[dict] = []
    for r in _tuple_rows(df):
        row = _base_row(section_label)
        row["hsn_code"]       = _safe_str(r.get("hsn_code", ""))
        row["description"]    = _safe_str(r.get("description", ""))
        row["uqc"]            = _safe_str(r.get("uqc", ""))
        row["quantity"]       = _safe_float(r.get("quantity", 0))
        row["document_value"] = _safe_float(r.get("document_value", 0))  # "Total Value"
        row["taxable_value"]  = _safe_float(r.get("taxable_value", 0))
        row["rate"]           = _safe_float(r.get("rate", 0))
        row["igst"]           = _safe_float(r.get("igst", 0))
        row["cgst"]           = _safe_float(r.get("cgst", 0))
        row["sgst"]           = _safe_float(r.get("sgst", 0))
        row["cess"]           = _safe_float(r.get("cess", 0))
        if not row["hsn_code"]:
            continue
        rows.append(row)
    return rows


def _parse_b2cs(df: pd.DataFrame) -> List[dict]:
    """Parse EWB B2CS (B2C Others/Small) aggregate section.

    B2CS has no invoice-level data — aggregate only (POS + rate + taxable value).
    Included for completeness; reco at POS+Rate aggregate level only.
    # TODO: B2CS reco can be done at POS+Rate aggregate level after
    #   subtracting below-threshold invoices and exempt goods from EWB.
    """
    df = _normalise_columns(df)
    rows: List[dict] = []
    for r in _tuple_rows(df):
        row = _base_row("B2CS")
        row["place_of_supply"] = _safe_str(r.get("place_of_supply", ""))
        row["taxable_value"]   = _safe_float(r.get("taxable_value", 0))
        row["rate"]            = _safe_float(r.get("rate", 0))
        row["cess"]            = _safe_float(r.get("cess", 0))
        rows.append(row)
    return rows


# ---------------------------------------------------------------------------
# Section → parser dispatch map
# ---------------------------------------------------------------------------

_SECTION_PARSER_MAP = {
    "B2B":     _parse_b2b,
    "B2CL":    _parse_b2cl,
    "EXP":     _parse_exp,
    "HSN":     _parse_hsn,
    "HSN_B2C": lambda df: _parse_hsn(df, section_label="HSN_B2C"),
    "B2CS":    _parse_b2cs,
}

# Sheet name (lowercased) → section label — for multi-sheet Excel detection
_SHEET_SECTION_MAP: Dict[str, str] = {
    "b2b":              "B2B",
    "b2b, sez, de":     "B2B",
    "b2b,sez,de":       "B2B",
    "b2b sez de":       "B2B",
    "sez":              "B2B",
    "de":               "B2B",
    "b2cl":             "B2CL",
    "b2c large":        "B2CL",
    "b2cs":             "B2CS",
    "b2c small":        "B2CS",
    "b2c others":       "B2CS",
    "exp":              "EXP",
    "export":           "EXP",
    "exports":          "EXP",
    "hsn":              "HSN",
    "hsn summary":      "HSN",
    "hsn(b2b)":         "HSN",
    "hsn(b2c)":         "HSN_B2C",
    "hsn b2b":          "HSN",
    "hsn b2c":          "HSN_B2C",
}

# Filename stem → section (for individual CSV/Excel section files in a folder).
# Stems are normalised by lowercasing and stripping spaces, hyphens, underscores
# before the startswith() check in _infer_section_from_filename(), so both
# "b2b.csv" and "ewb_b2b_<gstin>_<period>_<date>.csv" resolve correctly.
_FILENAME_SECTION_MAP = {
    "b2b":    "B2B",
    "ewbb2b": "B2B",
    "b2cl":   "B2CL",
    "ewbb2cl":"B2CL",
    "b2cs":   "B2CS",
    "ewbb2cs":"B2CS",
    "exp":    "EXP",
    "ewbexp": "EXP",
    "hsn":    "HSN",
    "ewbhsn": "HSN",
}

# Exact-name fallback candidates used in Pass 2 of parse_ewb_csv_folder().
# CSV is listed before xlsx so it is preferred when both are present.
# HSN is intentionally excluded — EWB portal does not produce an HSN section
# file in folder downloads. HSN is still parsed when encountered inside
# multi-sheet Excel workbooks (parse_ewb_excel) or tar archives (parse_ewb_tar).
_EXACT_CANDIDATES: Dict[str, List[str]] = {
    "B2B":  ["b2b.csv",  "b2b.xlsx"],
    "B2CL": ["b2cl.csv", "b2cl.xlsx"],
    "EXP":  ["exp.csv",  "exp.xlsx"],
    "B2CS": ["b2cs.csv", "b2cs.xlsx"],
}


# ===========================================================================
# SECTION 4: File reading helpers
# ===========================================================================

def _read_csv(path: Path) -> pd.DataFrame:
    """Read CSV into DataFrame (all columns as strings). Tries multiple encodings."""
    for enc in ("utf-8-sig", "cp1252", "latin-1"):
        try:
            return pd.read_csv(io.BytesIO(read_source_bytes(path)), encoding=enc, dtype=str, keep_default_na=False)
        except UnicodeDecodeError:
            continue
    raise ValueError(f"Cannot decode CSV (tried utf-8-sig, cp1252, latin-1): {path}")


def _read_excel_sheet(path: Path, sheet_name=0) -> pd.DataFrame:
    """Read a single Excel sheet into DataFrame (all columns as strings)."""
    return pd.read_excel(io.BytesIO(validated_source_bytes(path)), sheet_name=sheet_name,
                         dtype=str, keep_default_na=False)


def _infer_section_from_filename(name: str) -> Optional[str]:
    """Infer EWB section from a filename stem (b2b.csv, B2CL.xlsx, ewb_b2b_*.csv, etc.).

    Normalises the stem by lowercasing and stripping spaces, hyphens, and
    underscores before checking against _FILENAME_SECTION_MAP keys with
    startswith(), so both bare names ("b2b") and portal-style names
    ("ewb_b2b_<gstin>_<period>_<date>") resolve to the correct section.
    """
    stem = Path(name).stem.lower().replace(" ", "").replace("-", "").replace("_", "")
    for key, section in _FILENAME_SECTION_MAP.items():
        if stem.startswith(key):
            return section
    return None


# ===========================================================================
# SECTION 5: Public parse functions
# ===========================================================================

def parse_ewb_csv_folder(folder: Path) -> List[dict]:
    """Parse EWB data from a folder of individual section CSV/Excel files.

    Uses a two-pass strategy so both portal-named files
    (e.g. ewb_b2b_<gstin>_<period>_<date>.csv) and plain section files
    (b2b.csv) are handled, with CSV preferred over xlsx in both passes.

    Pass 1 — dynamic discovery via _infer_section_from_filename():
        Scans all files in the folder; the first file whose name resolves to
        a known section wins that slot (CSV beats xlsx via sort order).
        Handles portal-downloaded files with GSTIN/period/date in the name.

    Pass 2 — exact-name fallback:
        For any section not found in Pass 1, falls back to the fixed candidate
        list (b2b.csv / b2b.xlsx, etc.). Covers manually placed or renamed files
        whose stems _infer_section_from_filename() does not recognise.

    Args:
        folder: Path to EWB data folder.
                Convention: Downloads/<GSTIN_TradeName>/<FY>/EWB/

    Returns:
        Combined row list from all found section files.
    """
    rows: List[dict] = []

    # Pass 1 — dynamic discovery (handles portal-named files)
    discovered: Dict[str, Path] = {}
    priority = {".csv": 0, ".xlsx": 1, ".xls": 2}
    for fpath in sorted(
        folder.iterdir(),
        key=lambda p: (priority.get(p.suffix.lower(), 99), p.name.lower()),
    ):
        if not fpath.is_file():
            continue
        section = _infer_section_from_filename(fpath.name)
        if not section or section in discovered:
            continue
        discovered[section] = fpath

    # Pass 2 — exact-name fallback for sections not found dynamically
    for section, filenames in _EXACT_CANDIDATES.items():
        if section in discovered:
            continue  # already resolved in Pass 1
        for fname in filenames:
            fpath = folder / fname
            if fpath.exists():
                discovered[section] = fpath
                break  # prefer csv over xlsx (csv listed first in _EXACT_CANDIDATES)

    # Parse everything discovered across both passes
    for section, fpath in discovered.items():
        try:
            if fpath.suffix.lower() == ".csv":
                df = _read_csv(fpath)
            else:
                df = _read_excel_sheet(fpath)
            df = _skip_header_rows(df)
            parser = _SECTION_PARSER_MAP.get(section)
            if parser:
                rows.extend(parser(df))
        except ArchiveSafetyError:
            raise
        except Exception as e:
            warnings.warn(f"EWB folder: skipped '{fpath.name}': {e}")

    if rows:
        return rows

    # Fallback for legacy portal monthly exports where the filename does not
    # expose the section. Convert raw report rows into the canonical schema.
    for fpath in sorted(folder.iterdir()):
        if not fpath.is_file() or fpath.suffix.lower() not in {".xls", ".xlsx", ".csv"}:
            continue
        try:
            portal_rows = parse_ewaybill_portal_file(fpath)
        except ArchiveSafetyError:
            raise
        except Exception:
            continue
        for portal_row in portal_rows:
            rows.append(_portal_row_to_canonical(portal_row))

    return rows


def parse_ewb_excel(path: Path) -> List[dict]:
    """Parse a multi-sheet EWB Excel workbook.

    Used for:
      - User-uploaded consolidated EWB Excel
      - >500 invoices portal download (extracted from EWBReport.tar.gz)

    Sheets are auto-detected via _SHEET_SECTION_MAP; unknown sheets are skipped.
    """
    try:
        raw = validated_source_bytes(path)
        if _looks_like_html(raw):
            portal_rows = parse_ewaybill_portal_file(path)
            return [_portal_row_to_canonical(row) for row in portal_rows]
        xl = pd.ExcelFile(io.BytesIO(raw))
    except ArchiveSafetyError:
        raise
    except Exception as e:
        try:
            portal_rows = parse_ewaybill_portal_file(path)
            return [_portal_row_to_canonical(row) for row in portal_rows]
        except ArchiveSafetyError:
            raise
        except Exception:
            raise ValueError(f"Cannot open EWB Excel '{path}': {e}") from e

    rows: List[dict] = []
    for sheet_name in xl.sheet_names:
        section = _SHEET_SECTION_MAP.get(sheet_name.lower().strip())
        if section is None:
            continue
        try:
            df = _read_excel_sheet(path, sheet_name=sheet_name)
            df = _skip_header_rows(df)
            parser = _SECTION_PARSER_MAP.get(section)
            if parser:
                rows.extend(parser(df))
        except ArchiveSafetyError:
            raise
        except Exception as e:
            warnings.warn(f"EWB Excel: skipped sheet '{sheet_name}': {e}")
    return rows


def parse_ewb_tar(path: Path) -> List[dict]:
    """Parse a portal .tar.gz / .tar archive containing EWB Excel files.

    Portal behaviour (>500 invoices):
      - User clicks "Generate File to Download" on portal
      - Portal produces EWBReport.tar.gz
      - Archive typically contains one .xlsx file per section, or a combined workbook
      - File naming inside archive: <GSTIN>_<period>_<section>EWB.xlsx or similar

    Strategy:
      1. Extract to a temp directory
      2. Find all .xlsx / .xls / .csv files inside
      3. Try to infer section from filename; fallback to multi-sheet Excel detection
      4. Parse each found file and merge results

    Args:
        path: Path to the .tar.gz or .tar file.

    Returns:
        Combined row list from all found section files inside the archive.
    """
    rows: List[dict] = []
    try:
        with tempfile.TemporaryDirectory() as tmpdir:
            root = Path(tmpdir).resolve()
            extract_source_tar(path, root)
            tmp_path = Path(tmpdir)                # Walk all extracted files
            for fpath in sorted(tmp_path.rglob("*")):
                if not fpath.is_file():
                    continue
                suffix = fpath.suffix.lower()
                if suffix not in (".xlsx", ".xls", ".csv"):
                    continue
                try:
                    if suffix == ".csv":
                        # Infer section from filename for individual CSVs
                        section = _infer_section_from_filename(fpath.name)
                        if not section:
                            warnings.warn(
                                f"EWB tar: cannot infer section from '{fpath.name}', skipping"
                            )
                            continue
                        df = _read_csv(fpath)
                        df = _skip_header_rows(df)
                        parser = _SECTION_PARSER_MAP.get(section)
                        if parser:
                            rows.extend(parser(df))
                    else:
                        # Try multi-sheet Excel detection first
                        xl_rows = parse_ewb_excel(fpath)
                        if xl_rows:
                            rows.extend(xl_rows)
                        else:
                            # Fallback: single-sheet Excel with section from filename
                            section = _infer_section_from_filename(fpath.name)
                            if section:
                                df = _read_excel_sheet(fpath)
                                df = _skip_header_rows(df)
                                parser = _SECTION_PARSER_MAP.get(section)
                                if parser:
                                    rows.extend(parser(df))
                except ArchiveSafetyError:
                    raise
                except Exception as e:
                    warnings.warn(f"EWB tar: skipped '{fpath.name}': {e}")
    except tarfile.TarError as e:
        raise ValueError(f"Cannot open EWB archive '{path}': {e}") from e
    return rows


def parse_ewb(source: Union[Path, str]) -> List[dict]:
    """Auto-detect format and parse EWB data. Main public entry point.

    Dispatch table:
      folder            → parse_ewb_csv_folder()   (individual section files)
      .tar.gz / .tar    → parse_ewb_tar()           (>500 invoices portal archive)
      .xlsx / .xls      → parse_ewb_excel()         (multi-sheet combined workbook)
      .csv              → single-section parse       (section inferred from filename)

    Args:
        source: Path to EWB folder, archive, Excel, or CSV.

    Returns:
        List of EWB row dicts in canonical schema (see _base_row()).

    Raises:
        ValueError: If source does not exist or format is unsupported.
    """
    p = Path(source)
    if not p.exists():
        raise ValueError(f"EWB source not found: {p}")

    if p.is_dir():
        return parse_ewb_csv_folder(p)

    # Check for tar archive — handle compound extensions (.tar.gz, .tar.bz2)
    name_lower = p.name.lower()
    if name_lower.endswith((".tar.gz", ".tar.bz2", ".tgz")) or p.suffix.lower() == ".tar":
        return parse_ewb_tar(p)

    suffix = p.suffix.lower()
    if suffix in (".xlsx", ".xls"):
        try:
            rows = parse_ewb_excel(p)
            if rows:
                return rows
        except ArchiveSafetyError:
            raise
        except Exception:
            pass
        try:
            return [_portal_row_to_canonical(row) for row in parse_ewaybill_portal_file(p)]
        except ArchiveSafetyError:
            raise
        except Exception:
            return parse_ewb_excel(p)

    if suffix == ".csv":
        section = _infer_section_from_filename(p.name)
        if not section:
            raise ValueError(
                f"Cannot infer EWB section from filename: '{p.name}'. "
                f"Rename to b2b.csv / b2cl.csv / exp.csv / hsn.csv / b2cs.csv"
            )
        df = _read_csv(p)
        df = _skip_header_rows(df)
        return _SECTION_PARSER_MAP[section](df)

    raise ValueError(
        f"Unsupported EWB source type: '{p.suffix}'. "
        f"Expected: folder, .tar.gz, .xlsx, .xls, or .csv"
    )
