"""
gstr3bjson_full.py
------------------
Robust GSTR-3B JSON parser that handles all known portal envelope variants and
extracts every section of the return into a typed GSTR3BRecord dataclass.

Sections extracted:
  3.1   Outward supplies & inward RCM
  3.1.1 ECO supplies (list and dict eco_dtls variants)
  3.2   Inter-state supplies breakdown (unreg / comp / UIN)
  4(A)  ITC Available by category (IMPG / IMPS / ISRC / ISD / OTH)
  4(B)  ITC Reversed (RUL / OTH)
  4(C)  Net ITC
  4(D)  Ineligible ITC (RUL / OTH)
  5     Inward supplies (exempt/nil + non-GST, inter & intra)
  5.1   Interest & late fee
  6.1   Payment of tax — payable, ITC cross-util, cash, interest, late fee
        for both (A) other-than-RCM and (B) RCM / u/s 9(5)

Public API:
    parse_dict(raw: dict) -> GSTR3BRecord
    parse_file(filepath: Path) -> GSTR3BRecord
    parse_folder(folder: Path, pattern="*.json") -> List[GSTR3BRecord]  (standalone use)

Module layout:
    gstr3bjson_full_helpers.py    — value utilities, constants, _unwrap()
    gstr3bjson_full_extractors.py — per-section extractors called by parse_dict()
    gstr3bjson_full.py            — GSTR3BRecord dataclass + public API  (this file)
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import List

from loguru import logger

from .gstr3bjson_full_helpers import _f, _parse_period, _period_label, _unwrap
from .gstr3b_filing_status import derive_gstr3b_filing_status
from .gstr3bjson_full_extractors import (
    _extract_31, _extract_311, _extract_32,
    _extract_4, _extract_5, _extract_51, _extract_61,
)


# ---------------------------------------------------------------------------
# Output dataclass
# ---------------------------------------------------------------------------

@dataclass
class GSTR3BRecord:
    """Fully-parsed GSTR-3B data for one return period."""

    # Metadata
    period_code:  str
    period_label: str
    gstin:        str
    filing_status: str = ""

    # 3.1 Outward & RCM supplies
    t31a_txval: float = 0.0; t31a_igst: float = 0.0; t31a_cgst: float = 0.0
    t31a_sgst:  float = 0.0; t31a_cess: float = 0.0
    t31b_txval: float = 0.0; t31b_igst: float = 0.0; t31b_cess: float = 0.0
    t31c_txval: float = 0.0
    t31d_txval: float = 0.0; t31d_igst: float = 0.0; t31d_cgst: float = 0.0
    t31d_sgst:  float = 0.0; t31d_cess: float = 0.0
    t31e_txval: float = 0.0

    # 3.1.1 ECO supplies
    t311i_txval:  float = 0.0; t311i_igst: float = 0.0; t311i_cgst: float = 0.0
    t311i_sgst:   float = 0.0; t311i_cess: float = 0.0
    t311ii_txval: float = 0.0

    # 3.2 Inter-state supplies
    t32_unreg_txval: float = 0.0; t32_unreg_igst: float = 0.0
    t32_comp_txval:  float = 0.0; t32_comp_igst:  float = 0.0
    t32_uin_txval:   float = 0.0; t32_uin_igst:   float = 0.0

    # 4(A) ITC Available
    t4a1_igst: float = 0.0; t4a1_cgst: float = 0.0; t4a1_sgst: float = 0.0; t4a1_cess: float = 0.0
    t4a2_igst: float = 0.0; t4a2_cgst: float = 0.0; t4a2_sgst: float = 0.0; t4a2_cess: float = 0.0
    t4a3_igst: float = 0.0; t4a3_cgst: float = 0.0; t4a3_sgst: float = 0.0; t4a3_cess: float = 0.0
    t4a4_igst: float = 0.0; t4a4_cgst: float = 0.0; t4a4_sgst: float = 0.0; t4a4_cess: float = 0.0
    t4a5_igst: float = 0.0; t4a5_cgst: float = 0.0; t4a5_sgst: float = 0.0; t4a5_cess: float = 0.0
    t4a_tot_igst: float = 0.0; t4a_tot_cgst: float = 0.0
    t4a_tot_sgst: float = 0.0; t4a_tot_cess: float = 0.0

    # 4(B) ITC Reversed
    t4b1_igst: float = 0.0; t4b1_cgst: float = 0.0; t4b1_sgst: float = 0.0; t4b1_cess: float = 0.0
    t4b2_igst: float = 0.0; t4b2_cgst: float = 0.0; t4b2_sgst: float = 0.0; t4b2_cess: float = 0.0
    t4b_tot_igst: float = 0.0; t4b_tot_cgst: float = 0.0
    t4b_tot_sgst: float = 0.0; t4b_tot_cess: float = 0.0

    # 4(C) Net ITC
    t4c_igst: float = 0.0; t4c_cgst: float = 0.0; t4c_sgst: float = 0.0; t4c_cess: float = 0.0

    # 4(D) Ineligible ITC
    t4d1_igst: float = 0.0; t4d1_cgst: float = 0.0; t4d1_sgst: float = 0.0; t4d1_cess: float = 0.0
    t4d2_igst: float = 0.0; t4d2_cgst: float = 0.0; t4d2_sgst: float = 0.0; t4d2_cess: float = 0.0

    # 5 Inward supplies (exempt/nil + non-GST)
    t5_exempt_inter: float = 0.0; t5_exempt_intra: float = 0.0
    t5_nongst_inter: float = 0.0; t5_nongst_intra: float = 0.0

    # 5.1 Interest & late fee
    t51_intr_igst:  float = 0.0; t51_intr_cgst:  float = 0.0
    t51_intr_sgst:  float = 0.0; t51_intr_cess:  float = 0.0
    t51_ltfee_cgst: float = 0.0; t51_ltfee_sgst: float = 0.0

    # 6.1(A) Payment — other than RCM
    t61a_igst_payable: float = 0.0; t61a_cgst_payable: float = 0.0
    t61a_sgst_payable: float = 0.0; t61a_cess_payable: float = 0.0
    t61a_igst_negliab: float = 0.0; t61a_cgst_negliab: float = 0.0
    t61a_sgst_negliab: float = 0.0; t61a_cess_negliab: float = 0.0
    t61a_igst_by_igst: float = 0.0; t61a_igst_by_cgst: float = 0.0
    t61a_igst_by_sgst: float = 0.0; t61a_cgst_by_igst: float = 0.0
    t61a_cgst_by_cgst: float = 0.0; t61a_sgst_by_igst: float = 0.0
    t61a_sgst_by_sgst: float = 0.0; t61a_cess_by_cess: float = 0.0
    t61a_igst_cash: float = 0.0; t61a_cgst_cash: float = 0.0
    t61a_sgst_cash: float = 0.0; t61a_cess_cash: float = 0.0
    t61a_igst_intr: float = 0.0; t61a_cgst_intr: float = 0.0; t61a_sgst_intr: float = 0.0
    t61a_cgst_ltfee: float = 0.0; t61a_sgst_ltfee: float = 0.0

    # 6.1(B) Payment — RCM & u/s 9(5)
    t61b_igst_payable: float = 0.0; t61b_cgst_payable: float = 0.0
    t61b_sgst_payable: float = 0.0; t61b_cess_payable: float = 0.0
    t61b_igst_negliab: float = 0.0; t61b_cgst_negliab: float = 0.0
    t61b_sgst_negliab: float = 0.0; t61b_cess_negliab: float = 0.0
    t61b_igst_by_igst: float = 0.0; t61b_cgst_by_igst: float = 0.0
    t61b_cgst_by_cgst: float = 0.0; t61b_sgst_by_igst: float = 0.0
    t61b_sgst_by_sgst: float = 0.0; t61b_cess_by_cess: float = 0.0
    t61b_igst_cash: float = 0.0; t61b_cgst_cash: float = 0.0
    t61b_sgst_cash: float = 0.0; t61b_cess_cash: float = 0.0
    t61b_igst_intr: float = 0.0; t61b_cgst_intr: float = 0.0; t61b_sgst_intr: float = 0.0

    warnings: List[str] = field(default_factory=list)


# ---------------------------------------------------------------------------
# Public API
# ---------------------------------------------------------------------------

def parse_dict(raw: dict) -> GSTR3BRecord:
    """Parse GSTR-3B from an already-loaded dict (any portal envelope variant)."""
    sdata, tdata = _unwrap(raw)
    warnings: List[str] = []

    period_raw = (
        sdata.get("ret_period") or sdata.get("rtnprd") or sdata.get("fp")
        or raw.get("ret_period") or raw.get("rtnprd") or raw.get("fp")
        or raw.get("period") or ""
    )
    period_code = _parse_period(str(period_raw))
    if not period_code:
        warnings.append("Could not determine return period")

    gstin = str(
        sdata.get("gstin") or raw.get("gstin")
        or (raw.get("summary") or {}).get("gstin") or ""
    ).strip().upper()

    rec = GSTR3BRecord(
        period_code  = period_code,
        period_label = _period_label(period_code),
        gstin        = gstin,
        filing_status=derive_gstr3b_filing_status(raw),
        warnings     = warnings,
    )

    sup       = sdata.get("sup_details") or {}
    inter_sup = sdata.get("inter_sup") or {}
    itc_elg   = sdata.get("itc_elg") or {}
    eco_raw   = sdata.get("eco_dtls")
    intr_blk  = sdata.get("intr_ltfee") or {}

    _extract_31(sup, rec)
    if eco_raw is not None:
        _extract_311(eco_raw, rec)
    _extract_32(inter_sup, rec)
    _extract_4(itc_elg, rec)
    _extract_5(sdata, rec)
    _extract_51(intr_blk, rec)
    _extract_61(tdata, rec)

    if not sdata:
        msg = "sup_details not found in JSON envelope — supply/ITC fields will be zero"
        warnings.append(msg)
        logger.warning(f"GSTR3B parse [{gstin} {period_code}]: {msg}")

    return rec


def parse_file(filepath: Path) -> GSTR3BRecord:
    """Parse GSTR-3B from a JSON file at the given path."""
    path = Path(filepath)
    from Application.processing.source_files.read_files import load_source_json
    raw = load_source_json(path)
    return parse_dict(raw)


def parse_folder(folder: Path, pattern: str = "*.json") -> List[GSTR3BRecord]:
    """
    Parse all GSTR-3B JSON files in a folder, sorted in FY order (Apr→Mar).
    Not exported from __init__ — the app delivers payloads individually via DB
    or find_json_files(); this helper is available for standalone/testing use.
    """
    records = []
    for fp in sorted(Path(folder).glob(pattern)):
        try:
            records.append(parse_file(fp))
        except Exception as exc:
            logger.warning(f"GSTR3B parse_folder: skipping {fp.name}: {exc}")

    def _fy_key(r: GSTR3BRecord) -> int:
        mm = int(r.period_code[:2]) if r.period_code[:2].isdigit() else 0
        return mm - 3 if mm >= 4 else mm + 9

    return sorted(records, key=_fy_key)
