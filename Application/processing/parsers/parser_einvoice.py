"""E-Invoice (IRN) data parser for GSTR-1 × EWB × E-Invoice reconciliation.

Parses the E-Invoice Excel downloaded from the GST portal:
  "E-invoice details auto-populated for Form GSTR-1"

Source file: Downloaded from GST portal → Returns → GSTR-1 → E-Invoice tab
File format: Multi-sheet Excel (.xlsx)
Sheets:      b2b, sez, de | cdnr | cdnur | exp | hsn(b2b) | hsn(b2c) | Read me

File location convention (wired later):
  Downloads/<GSTIN_TradeName>/<FY>/EINV/
    einv_<MMYYYY>.xlsx   (or whatever the portal names it)
  # TODO: Wire to Application/path_layout.py once einv_dir() is added.
  # Original files remain authoritative; SQLite stores metadata only.

Output schema per row:
  source               : "EINV"
  section              : "B2B" / "CDNR" / "CDNUR" / "EXP" / "HSN" / "HSN_B2C"
  recipient_gstin      : str
  trade_name           : str
  document_no          : str   — Invoice / Note number
  document_date        : str   — raw string (parsed by reco engine)
  document_value       : float
  place_of_supply      : str
  reverse_charge       : str
  invoice_type         : str   — R / SEZWP / SEZWOP / DE / CBW
  note_type            : str   — C / D (for CDN sections)
  note_supply_type     : str   — supply type for CDN
  ur_type              : str   — UR type for CDNUR
  export_type          : str   — WPAY / WOPAY
  port_code            : str
  shipping_bill_no     : str
  shipping_bill_date   : str
  ecommerce_gstin      : str
  applicable_tax_rate_pct : str
  rate                 : float
  taxable_value        : float
  igst                 : float
  cgst                 : float
  sgst                 : float
  cess                 : float
  -- E-Invoice specific fields (not in GSTR-1 or EWB) --
  irn                  : str   — Invoice Reference Number (64-char hash)
  irn_date             : str   — IRN generation date
  einv_status          : str   — "Valid" / "Cancelled"
  autopop_date         : str   — Date auto-populated / deleted in GSTR-1
  autopop_status       : str   — "Auto-populated" / "Deleted" /
                                  "Auto-population failed" / "Deletion failed"
  autopop_error        : str   — Error description if autopop failed
  -- HSN specific --
  hsn_code             : str
  description          : str
  uqc                  : str
  quantity             : float

Key reco flags derived from E-Invoice data:
  - einv_status == "Cancelled" + autopop_status == "Deletion failed"
    → Cancelled IRN still in GSTR-1 (critical flag)
  - einv_status == "Valid" + autopop_status == "Auto-population failed"
    → Valid IRN not in GSTR-1 (manual entry needed or missed)
  - einv_status == "Valid" + autopop_status == "Auto-populated"
    → Normal flow; compare values against GSTR-1
"""

from __future__ import annotations

import warnings
from Application.processing.source_files.read_files import ArchiveSafetyError, read_source_bytes, validated_source_bytes
import io
from pathlib import Path
from typing import Dict, List, Optional, Union

import pandas as pd


# ---------------------------------------------------------------------------
# Column alias table (E-Invoice portal uses slightly different names)
# ---------------------------------------------------------------------------

_EINV_COL_ALIASES: Dict[str, List[str]] = {
    "recipient_gstin": [
        "gstin/uin of recipient", "gstin of recipient", "recipient gstin",
    ],
    "trade_name": [
        "receiver name", "trade name", "recipient name",
    ],
    "document_no": [
        "invoice number", "invoice no", "note number", "note no",
        "document number",
    ],
    "document_date": [
        "invoice date", "note date", "document date",
    ],
    "document_value": [
        "invoice value", "note value",
    ],
    "place_of_supply": [
        "place of supply",
    ],
    "reverse_charge": [
        "reverse charge",
    ],
    "invoice_type": [
        "invoice type",
    ],
    "note_type": [
        "note type",
    ],
    "note_supply_type": [
        "note supply type",
    ],
    "ur_type": [
        "ur type",
    ],
    "export_type": [
        "export type",
    ],
    "port_code": [
        "port code",
    ],
    "shipping_bill_no": [
        "shipping bill number", "shipping bill no",
    ],
    "shipping_bill_date": [
        "shipping bill date",
    ],
    "ecommerce_gstin": [
        "e-commerce gstin", "ecommerce gstin",
    ],
    "applicable_tax_rate_pct": [
        "applicable % of tax rate", "applicable % tax rate",
    ],
    "rate": [
        "rate",
    ],
    "taxable_value": [
        "taxable value",
    ],
    "igst": [
        "integrated tax", "igst",
    ],
    "cgst": [
        "central tax", "cgst",
    ],
    "sgst": [
        "state/ut tax", "sgst",
    ],
    "cess": [
        "cess amount", "cess",
    ],
    "irn": [
        "irn", "invoice reference number",
    ],
    "irn_date": [
        "irn date", "irn generation date",
    ],
    "einv_status": [
        "e-invoice status", "einvoice status", "invoice status",
    ],
    "autopop_date": [
        "gstr-1 auto-population/ deletion upon cancellation date",
        "gstr-1 auto-population/deletion upon cancellation date",
        "auto-population date", "autopop date",
        "gstr-1 auto-population/ deletion date",
        "auto population date",
    ],
    "autopop_status": [
        "gstr-1 auto-population/ deletion status",
        "gstr-1 auto-population/deletion status",
        "auto-population status", "autopop status",
        "gstr-1 auto population/ deletion status",
        "auto population status",
    ],
    "autopop_error": [
        "error in auto-population/ deletion",
        "error in auto-population/deletion",
        "error in auto population/ deletion",
        "autopop error", "error description",
    ],
    # HSN section
    "hsn_code": ["hsn", "hsn code"],
    "description": ["description", "desc"],
    "uqc": ["uqc", "unit quantity code"],
    "quantity": ["total quantity", "qty"],
    "document_value_hsn": ["total taxable value", "total value"],
}

_EINV_ALIAS_TO_CANONICAL: Dict[str, str] = {
    alias.lower().strip(): canonical
    for canonical, aliases in _EINV_COL_ALIASES.items()
    for alias in aliases
}


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _normalise_cols(df: pd.DataFrame) -> pd.DataFrame:
    rename = {
        col: _EINV_ALIAS_TO_CANONICAL[str(col).lower().strip()]
        for col in df.columns
        if str(col).lower().strip() in _EINV_ALIAS_TO_CANONICAL
    }
    return df.rename(columns=rename)


def _tuple_rows(df: pd.DataFrame):
    columns = tuple(df.columns)
    for values in df.itertuples(index=False, name=None):
        yield dict(zip(columns, values))


def _s(val) -> str:
    if val is None:
        return ""
    try:
        import math
        if isinstance(val, float) and math.isnan(val):
            return ""
    except Exception:
        pass
    return str(val).strip()


def _f(val) -> float:
    if val is None:
        return 0.0
    try:
        import math
        if isinstance(val, float) and math.isnan(val):
            return 0.0
    except Exception:
        pass
    try:
        cleaned = str(val).replace(",", "").strip()
        return float(cleaned) if cleaned else 0.0
    except (ValueError, TypeError):
        return 0.0


def _skip_meta_rows(df: pd.DataFrame) -> pd.DataFrame:
    """Skip portal metadata rows (title rows, blank rows) above the header.

    E-Invoice Excel: row 1 = title, row 2 = blank, row 3 = section heading,
    row 4 = actual column headers. Detect the real header.
    """
    known = set(_EINV_ALIAS_TO_CANONICAL.keys())
    for idx in range(min(8, len(df))):
        row_vals = {
            str(v).lower().strip()
            for v in df.iloc[idx].values
            if pd.notna(v) and str(v).strip()
        }
        if len(row_vals & known) >= 2:
            new_df = df.iloc[idx + 1:].copy()
            new_df.columns = list(df.iloc[idx])
            return new_df.reset_index(drop=True)
    return df


def _base_row(section: str) -> dict:
    return {
        "source": "EINV",
        "section": section,
        "recipient_gstin": "",
        "trade_name": "",
        "document_no": "",
        "document_date": "",
        "document_value": 0.0,
        "place_of_supply": "",
        "reverse_charge": "",
        "invoice_type": "",
        "note_type": "",
        "note_supply_type": "",
        "ur_type": "",
        "export_type": "",
        "port_code": "",
        "shipping_bill_no": "",
        "shipping_bill_date": "",
        "ecommerce_gstin": "",
        "applicable_tax_rate_pct": "",
        "rate": 0.0,
        "taxable_value": 0.0,
        "igst": 0.0,
        "cgst": 0.0,
        "sgst": 0.0,
        "cess": 0.0,
        # E-Invoice specific
        "irn": "",
        "irn_date": "",
        "einv_status": "",
        "autopop_date": "",
        "autopop_status": "",
        "autopop_error": "",
        # HSN specific
        "hsn_code": "",
        "description": "",
        "uqc": "",
        "quantity": 0.0,
    }


# ---------------------------------------------------------------------------
# Section parsers
# ---------------------------------------------------------------------------

def _parse_b2b(df: pd.DataFrame) -> List[dict]:
    """Parse E-Invoice B2B/SEZ/DE sheet (22 columns).

    E-Invoice B2B columns 1-16 match GSTR-1 B2B exactly.
    Columns 17-22 are E-Invoice specific: IRN, IRN date, status, autopop.

    Unlike EWB, E-Invoice B2B HAS IGST/CGST/SGST split.
    """
    df = _normalise_cols(df)
    rows: List[dict] = []
    for r in _tuple_rows(df):
        row = _base_row("B2B")
        row["recipient_gstin"]         = _s(r.get("recipient_gstin", ""))
        row["trade_name"]              = _s(r.get("trade_name", ""))
        row["document_no"]             = _s(r.get("document_no", ""))
        row["document_date"]           = _s(r.get("document_date", ""))
        row["document_value"]          = _f(r.get("document_value", 0))
        row["place_of_supply"]         = _s(r.get("place_of_supply", ""))
        row["reverse_charge"]          = _s(r.get("reverse_charge", ""))
        row["applicable_tax_rate_pct"] = _s(r.get("applicable_tax_rate_pct", ""))
        row["invoice_type"]            = _s(r.get("invoice_type", ""))
        row["ecommerce_gstin"]         = _s(r.get("ecommerce_gstin", ""))
        row["rate"]                    = _f(r.get("rate", 0))
        row["taxable_value"]           = _f(r.get("taxable_value", 0))
        row["igst"]                    = _f(r.get("igst", 0))
        row["cgst"]                    = _f(r.get("cgst", 0))
        row["sgst"]                    = _f(r.get("sgst", 0))
        row["cess"]                    = _f(r.get("cess", 0))
        row["irn"]                     = _s(r.get("irn", ""))
        row["irn_date"]                = _s(r.get("irn_date", ""))
        row["einv_status"]             = _s(r.get("einv_status", ""))
        row["autopop_date"]            = _s(r.get("autopop_date", ""))
        row["autopop_status"]          = _s(r.get("autopop_status", ""))
        row["autopop_error"]           = _s(r.get("autopop_error", ""))
        if not row["document_no"] and not row["irn"]:
            continue
        rows.append(row)
    return rows


def _parse_cdnr(df: pd.DataFrame) -> List[dict]:
    """Parse E-Invoice CDNR sheet (22 columns).

    Same structure as B2B but with Note fields instead of Invoice fields.
    Has IGST/CGST/SGST split.
    """
    df = _normalise_cols(df)
    rows: List[dict] = []
    for r in _tuple_rows(df):
        row = _base_row("CDNR")
        row["recipient_gstin"]         = _s(r.get("recipient_gstin", ""))
        row["trade_name"]              = _s(r.get("trade_name", ""))
        row["document_no"]             = _s(r.get("document_no", ""))
        row["document_date"]           = _s(r.get("document_date", ""))
        row["note_type"]               = _s(r.get("note_type", ""))
        row["place_of_supply"]         = _s(r.get("place_of_supply", ""))
        row["reverse_charge"]          = _s(r.get("reverse_charge", ""))
        row["note_supply_type"]        = _s(r.get("note_supply_type", ""))
        row["document_value"]          = _f(r.get("document_value", 0))
        row["applicable_tax_rate_pct"] = _s(r.get("applicable_tax_rate_pct", ""))
        row["rate"]                    = _f(r.get("rate", 0))
        row["taxable_value"]           = _f(r.get("taxable_value", 0))
        row["igst"]                    = _f(r.get("igst", 0))
        row["cgst"]                    = _f(r.get("cgst", 0))
        row["sgst"]                    = _f(r.get("sgst", 0))
        row["cess"]                    = _f(r.get("cess", 0))
        row["irn"]                     = _s(r.get("irn", ""))
        row["irn_date"]                = _s(r.get("irn_date", ""))
        row["einv_status"]             = _s(r.get("einv_status", ""))
        row["autopop_date"]            = _s(r.get("autopop_date", ""))
        row["autopop_status"]          = _s(r.get("autopop_status", ""))
        row["autopop_error"]           = _s(r.get("autopop_error", ""))
        if not row["document_no"] and not row["irn"]:
            continue
        rows.append(row)
    return rows


def _parse_cdnur(df: pd.DataFrame) -> List[dict]:
    """Parse E-Invoice CDNUR sheet (17 columns).

    CDNUR has UR Type instead of GSTIN. No CGST (IGST only for unregistered).
    """
    df = _normalise_cols(df)
    rows: List[dict] = []
    for r in _tuple_rows(df):
        row = _base_row("CDNUR")
        row["ur_type"]                 = _s(r.get("ur_type", ""))
        row["document_no"]             = _s(r.get("document_no", ""))
        row["document_date"]           = _s(r.get("document_date", ""))
        row["note_type"]               = _s(r.get("note_type", ""))
        row["place_of_supply"]         = _s(r.get("place_of_supply", ""))
        row["document_value"]          = _f(r.get("document_value", 0))
        row["applicable_tax_rate_pct"] = _s(r.get("applicable_tax_rate_pct", ""))
        row["rate"]                    = _f(r.get("rate", 0))
        row["taxable_value"]           = _f(r.get("taxable_value", 0))
        row["igst"]                    = _f(r.get("igst", 0))
        row["cess"]                    = _f(r.get("cess", 0))
        row["irn"]                     = _s(r.get("irn", ""))
        row["irn_date"]                = _s(r.get("irn_date", ""))
        row["einv_status"]             = _s(r.get("einv_status", ""))
        row["autopop_date"]            = _s(r.get("autopop_date", ""))
        row["autopop_status"]          = _s(r.get("autopop_status", ""))
        row["autopop_error"]           = _s(r.get("autopop_error", ""))
        if not row["document_no"] and not row["irn"]:
            continue
        rows.append(row)
    return rows


def _parse_exp(df: pd.DataFrame) -> List[dict]:
    """Parse E-Invoice EXP sheet (17 columns).

    Exports: Export Type, Invoice details, Port/Shipping Bill, IGST only.
    """
    df = _normalise_cols(df)
    rows: List[dict] = []
    for r in _tuple_rows(df):
        row = _base_row("EXP")
        row["export_type"]             = _s(r.get("export_type", ""))
        row["document_no"]             = _s(r.get("document_no", ""))
        row["document_date"]           = _s(r.get("document_date", ""))
        row["document_value"]          = _f(r.get("document_value", 0))
        row["port_code"]               = _s(r.get("port_code", ""))
        row["shipping_bill_no"]        = _s(r.get("shipping_bill_no", ""))
        row["shipping_bill_date"]      = _s(r.get("shipping_bill_date", ""))
        row["rate"]                    = _f(r.get("rate", 0))
        row["taxable_value"]           = _f(r.get("taxable_value", 0))
        row["igst"]                    = _f(r.get("igst", 0))
        row["cess"]                    = _f(r.get("cess", 0))
        row["irn"]                     = _s(r.get("irn", ""))
        row["irn_date"]                = _s(r.get("irn_date", ""))
        row["einv_status"]             = _s(r.get("einv_status", ""))
        row["autopop_date"]            = _s(r.get("autopop_date", ""))
        row["autopop_status"]          = _s(r.get("autopop_status", ""))
        row["autopop_error"]           = _s(r.get("autopop_error", ""))
        if not row["document_no"] and not row["irn"]:
            continue
        rows.append(row)
    return rows


def _parse_hsn(df: pd.DataFrame, section_label: str = "HSN") -> List[dict]:
    """Parse E-Invoice HSN(B2B) or HSN(B2C) sheet (10 columns).

    HSN: HSN | Description | UQC | Total Quantity | Total taxable value |
         Rate (%) | Integrated tax | Central tax | State/UT tax | Cess
    No IRN fields — this is an aggregate summary, not invoice-level.
    """
    df = _normalise_cols(df)
    rows: List[dict] = []
    for r in _tuple_rows(df):
        row = _base_row(section_label)
        row["hsn_code"]        = _s(r.get("hsn_code", ""))
        row["description"]     = _s(r.get("description", ""))
        row["uqc"]             = _s(r.get("uqc", ""))
        row["quantity"]        = _f(r.get("quantity", 0))
        row["taxable_value"]   = _f(r.get("document_value_hsn") or r.get("taxable_value", 0))
        row["rate"]            = _f(r.get("rate", 0))
        row["igst"]            = _f(r.get("igst", 0))
        row["cgst"]            = _f(r.get("cgst", 0))
        row["sgst"]            = _f(r.get("sgst", 0))
        row["cess"]            = _f(r.get("cess", 0))
        if not row["hsn_code"]:
            continue
        rows.append(row)
    return rows


# ---------------------------------------------------------------------------
# Sheet detection
# ---------------------------------------------------------------------------

_EINV_SHEET_MAP: Dict[str, str] = {
    "b2b, sez, de":    "B2B",
    "b2b,sez,de":      "B2B",
    "b2b sez de":      "B2B",
    "b2b":             "B2B",
    "cdnr":            "CDNR",
    "cdnur":           "CDNUR",
    "exp":             "EXP",
    "exports":         "EXP",
    "hsn(b2b)":        "HSN",
    "hsn b2b":         "HSN",
    "hsn(b2c)":        "HSN_B2C",
    "hsn b2c":         "HSN_B2C",
    "hsn":             "HSN",
}

_EINV_SECTION_PARSER_MAP = {
    "B2B":     _parse_b2b,
    "CDNR":    _parse_cdnr,
    "CDNUR":   _parse_cdnur,
    "EXP":     _parse_exp,
    "HSN":     _parse_hsn,
    "HSN_B2C": lambda df: _parse_hsn(df, section_label="HSN_B2C"),
}


# ---------------------------------------------------------------------------
# Public API
# ---------------------------------------------------------------------------

def parse_einv_excel(path: Path) -> List[dict]:
    """Parse an E-Invoice Excel workbook (portal download).

    Args:
        path: Path to .xlsx E-Invoice file.

    Returns:
        List of row dicts with canonical E-Invoice schema.

    Includes both Valid and Cancelled IRNs. The reco engine
    uses einv_status and autopop_status to classify each row.
    """
    try:
        raw = validated_source_bytes(path)
        xl = pd.ExcelFile(io.BytesIO(raw))
    except ArchiveSafetyError:
        raise
    except Exception as e:
        raise ValueError(f"Cannot open E-Invoice Excel '{path}': {e}") from e

    rows: List[dict] = []
    for sheet_name in xl.sheet_names:
        section = _EINV_SHEET_MAP.get(sheet_name.lower().strip())
        if section is None:
            continue  # Skip "Read me" and unknown sheets
        try:
            df = pd.read_excel(io.BytesIO(raw), sheet_name=sheet_name,
                               dtype=str, keep_default_na=False)
            df = _skip_meta_rows(df)
            parser = _EINV_SECTION_PARSER_MAP.get(section)
            if parser:
                rows.extend(parser(df))
        except Exception as e:
            warnings.warn(f"E-Invoice: skipped sheet '{sheet_name}': {e}")
    return rows


def parse_einv(source: Union[Path, str], allow_ambiguous: bool = False) -> List[dict]:
    """Auto-detect and parse E-Invoice data.

    Args:
        source: Path to E-Invoice Excel file or folder containing it.
                If folder: looks for .xlsx file in folder.
        allow_ambiguous: If True, proceed with first file when multiple .xlsx files exist.
                         If False (default), raise ValueError requiring explicit file selection.

    Returns:
        List of E-Invoice row dicts.

    # Original files remain authoritative; SQLite stores metadata only.
    """
    p = Path(source)
    if not p.exists():
        raise ValueError(f"E-Invoice source not found: {p}")

    if p.is_dir():
        # Find xlsx files in folder
        xlsx_files = sorted(p.glob("*.xlsx"))
        if not xlsx_files:
            raise ValueError(f"No .xlsx file found in E-Invoice folder: {p}")
        if len(xlsx_files) > 1:
            file_list = "\n  ".join(str(f) for f in xlsx_files)
            if not allow_ambiguous:
                raise ValueError(
                    f"Multiple .xlsx files found in E-Invoice folder {p}; "
                    f"explicit file selection required.\n  {file_list}\n"
                    f"Pass allow_ambiguous=True to use first file: {xlsx_files[0].name}"
                )
            warnings.warn(
                f"Multiple .xlsx files in E-Invoice folder; using first: {xlsx_files[0].name}\n"
                f"Found files:\n  {file_list}"
            )
        return parse_einv_excel(xlsx_files[0])
    if p.suffix.lower() in (".xlsx", ".xls"):
        return parse_einv_excel(p)

    raise ValueError(f"Unsupported E-Invoice source type: {p.suffix}. Expected .xlsx")
