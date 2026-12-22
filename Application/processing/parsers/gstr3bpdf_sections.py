"""
gstr3bpdf_sections.py
---------------------
Full ITC section extraction from GSTR-3B SysGen PDFs.
Parses sections 4A(1), 4A(3), 4A(4), 4A(5) with Row A/B/C/D breakup.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Dict, Optional

from .sysgen_record import ROW_KEYS, SourceSnapshot, SysGenFacts


@dataclass(frozen=True)
class Sysgen3BAllSections:
    """Complete ITC breakup from SysGen PDF for all 4A and 4C sections."""
    itc_4a1:   Optional[Dict[str, float]]  # 4A(1) Import of Goods
    itc_4a3_a: Optional[Dict[str, float]]  # 4A(3) Row A — RCM Gross
    itc_4a3_b: Optional[Dict[str, float]]  # 4A(3) Row B — Credit Notes
    itc_4a3_c: Optional[Dict[str, float]]  # 4A(3) Row C — Not Available
    itc_4a3_d: Optional[Dict[str, float]]  # 4A(3) Row D — Net
    itc_4a4_a: Optional[Dict[str, float]]  # 4A(4) Row A — ISD Gross
    itc_4a4_b: Optional[Dict[str, float]]  # 4A(4) Row B
    itc_4a4_c: Optional[Dict[str, float]]  # 4A(4) Row C
    itc_4a4_d: Optional[Dict[str, float]]  # 4A(4) Row D — Net
    itc_4a5_a: Optional[Dict[str, float]]  # 4A(5) Row A — OTH Gross
    itc_4a5_b: Optional[Dict[str, float]]  # 4A(5) Row B — Credit Notes
    itc_4a5_c: Optional[Dict[str, float]]  # 4A(5) Row C — Not Available
    itc_4a5_d: Optional[Dict[str, float]]  # 4A(5) Row D — Net


def sections_from_facts(facts: SysGenFacts) -> Sysgen3BAllSections:
    rows = {
        f"itc_{key}": {tax: float(value) for tax, value in amounts.items()} if amounts is not None else None
        for key in ROW_KEYS
        if (amounts := facts.amounts(key)) is not None
    }
    return Sysgen3BAllSections(**{f"itc_{key}": rows.get(f"itc_{key}") for key in ROW_KEYS})


def extract_sysgen_all_sections(pdf_path: Path) -> Sysgen3BAllSections:
    """Compatibility API for callers that do not already carry prepared facts."""
    from .sysgen_preparation import PREPARATION

    return sections_from_facts(PREPARATION.prepare(
        pdf_path, SourceSnapshot.read(pdf_path), action="sysgen_reader",
    ))
