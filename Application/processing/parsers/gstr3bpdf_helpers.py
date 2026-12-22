"""
gstr3bpdf_helpers.py
--------------------
Low-level utilities and helper functions for GSTR-3B PDF parsing.
"""

from __future__ import annotations

import re
from decimal import Decimal, ROUND_HALF_UP
import io
from Application.processing.source_files.read_files import read_source_bytes
from pathlib import Path
from typing import Any, List, Optional, Dict

from .exceptions import InvalidPDFError


# ---------------------------------------------------------------------------
# Constants
# ---------------------------------------------------------------------------

_MONEY_RE = re.compile(r"-?(?:\d{1,3}(?:,\d{3})*|\d+)(?:\.\d{1,2})?")


# ---------------------------------------------------------------------------
# Utility functions
# ---------------------------------------------------------------------------

def _to_float(value: Any) -> float:
    """Convert any value to float, handling None, strings, etc."""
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


def _round2(value: float) -> float:
    """Round to 2 decimals using half-up rounding (portal style)."""
    try:
        return float(Decimal(str(value)).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP))
    except Exception:
        return float(value)


# ---------------------------------------------------------------------------
# PDF text extraction
# ---------------------------------------------------------------------------

def _extract_pdf_text_lines(pdf_path: Path) -> List[str]:
    """Extract text lines from PDF using pdfplumber."""
    try:
        import pdfplumber  # type: ignore
    except ImportError:
        raise InvalidPDFError("pdfplumber not installed", path=str(pdf_path))

    try:
        chunks: List[str] = []
        with pdfplumber.open(io.BytesIO(read_source_bytes(pdf_path))) as pdf:
            for page in pdf.pages:
                text = page.extract_text() or ""
                chunks.append(text)
        text = "\n".join(chunks)
        return [ln.strip() for ln in text.splitlines() if ln.strip()]
    except Exception as e:
        raise InvalidPDFError(f"Cannot read PDF: {e}", path=str(pdf_path)) from e


# ---------------------------------------------------------------------------
# Row amount extraction
# ---------------------------------------------------------------------------

def _extract_row_amounts(lines: List[str], needle: str) -> Optional[Dict[str, float]]:
    """Find a sysgen row by regex needle and extract last 4 monetary values (IGST/CGST/SGST/Cess)."""
    needle_re = re.compile(needle, flags=re.IGNORECASE)
    for i, ln in enumerate(lines):
        if not needle_re.search(ln):
            continue
        window = " ".join(lines[i: i + 3])
        nums = _MONEY_RE.findall(window)
        if len(nums) < 4:
            window = " ".join(lines[max(0, i - 1): i + 6])
            nums = _MONEY_RE.findall(window)
        if len(nums) < 4:
            continue
        last4 = nums[-4:]
        igst, cgst, sgst, cess = (_round2(_to_float(v)) for v in last4)
        return {"IGST": igst, "CGST": cgst, "SGST": sgst, "Cess": cess}
    return None


def _extract_row_amounts_flexible(
    lines: List[str],
    needle: str,
    max_nums: int = 4,
) -> Optional[Dict[str, float]]:
    """
    Like _extract_row_amounts but zero-pads if fewer than max_nums values found.
    Useful for 4A1 (Import) which may only have IGST + CGST.
    """
    needle_re = re.compile(needle, flags=re.IGNORECASE)
    for i, ln in enumerate(lines):
        if not needle_re.search(ln):
            continue
        window = " ".join(lines[i: i + 3])
        nums = _MONEY_RE.findall(window)
        if len(nums) < 1:
            window = " ".join(lines[max(0, i - 1): i + 6])
            nums = _MONEY_RE.findall(window)
        if len(nums) < 1:
            continue
        # Take last max_nums; if fewer, zero-pad from left
        last_n = nums[-max_nums:]
        while len(last_n) < max_nums:
            last_n.insert(0, "0.00")
        igst, cgst, sgst, cess = (_round2(_to_float(v)) for v in last_n[-4:])
        return {"IGST": igst, "CGST": cgst, "SGST": sgst, "Cess": cess}
    return None


def _find_section_lines(
    lines: List[str],
    header_pattern: str,
    next_header_pattern: Optional[str] = None,
    window: int = 60,
) -> Optional[List[str]]:
    """
    Find lines between two section headers.
    Returns a window of up to `window` lines starting from header_pattern,
    ending before next_header_pattern if provided, or at end of file.
    """
    header_re = re.compile(header_pattern, flags=re.IGNORECASE)
    next_re = re.compile(next_header_pattern, flags=re.IGNORECASE) if next_header_pattern else None

    start_i = None
    for i, ln in enumerate(lines):
        if header_re.search(ln):
            start_i = i
            break

    if start_i is None:
        return None

    end_i = min(start_i + window, len(lines))
    if next_re:
        for i in range(start_i + 1, min(start_i + window, len(lines))):
            if next_re.search(lines[i]):
                end_i = i
                break

    return lines[start_i:end_i]
