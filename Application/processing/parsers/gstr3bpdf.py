"""
GSTR-3B PDF Parser

Parses GSTR-3B system-generated (sysgen) PDF files to extract ITC breakup.

Usage:
    from Application.processing.parsers import extract_sysgen_breakup, extract_sysgen_all_sections

    # Old API: 4A5 only
    breakup = extract_sysgen_breakup(Path("path/to/sysgen.pdf"))

    # New API: all sections
    all_sections = extract_sysgen_all_sections(Path("path/to/sysgen.pdf"))
"""

from __future__ import annotations

import re
import calendar
from dataclasses import dataclass
from pathlib import Path
from typing import Dict, List, Optional, Any

from .exceptions import InvalidPDFError
from .gstr3bpdf_helpers import _extract_pdf_text_lines, _extract_row_amounts, _round2, _to_float
from .gstr3bpdf_sections import Sysgen3BAllSections, extract_sysgen_all_sections


# ---------------------------------------------------------------------------
# Dataclasses
# ---------------------------------------------------------------------------

@dataclass(frozen=True)
class Sysgen3BBreakup:
    """Breakup of All Other ITC (4A5) from GSTR-3B sysgen PDF.

    Row A: Gross ITC (Table III Part A)
    Row B: Credit notes deduction (Table III Part B)
    Row D: Net ITC (Table IV Part B = Row A - Row B)
    """
    row_a: Optional[Dict[str, float]]  # Gross
    row_b: Optional[Dict[str, float]]  # Credit notes
    row_d: Optional[Dict[str, float]]  # Net


@dataclass
class GSTR3BPDFMetadata:
    """Metadata extracted from GSTR-3B PDF."""
    gstin: str = ""
    period: str = ""  # MMYYYY format if extractable
    trade_name: str = ""
    arn: str = ""


def pdf_text_lines(pdf_path: Path) -> List[str]:
    """Public function to extract text lines from PDF.
    
    Args:
        pdf_path: Path to PDF file
        
    Returns:
        List of non-empty text lines
        
    Raises:
        InvalidPDFError: If PDF cannot be read
    """
    return _extract_pdf_text_lines(pdf_path)


def pdf_full_text(pdf_path: Path) -> str:
    """Extract full text from PDF as single string.
    
    Args:
        pdf_path: Path to PDF file
        
    Returns:
        Full text content of PDF
        
    Raises:
        InvalidPDFError: If PDF cannot be read
    """
    lines = _extract_pdf_text_lines(pdf_path)
    return "\n".join(lines)


# ---------------------------------------------------------------------------
# Sysgen breakup extraction
# ---------------------------------------------------------------------------

def extract_sysgen_breakup(pdf_path: Path) -> Sysgen3BBreakup:
    """Read gross, credit notes and printed net from the bounded 4A(5) section."""
    sections = extract_sysgen_all_sections(pdf_path)
    net = sections.itc_4a5_d
    return Sysgen3BBreakup(sections.itc_4a5_a, sections.itc_4a5_b, net if net is not None and len(net) == 4 else None)


def extract_all_other_itc_net(pdf_path: Path) -> Dict[str, float]:
    """Extract 'All other ITC' (OTH) net amounts from sysgen PDF.
    
    This is a convenience function that returns just the Net (row D) values.
    
    Args:
        pdf_path: Path to sysgen PDF file
        
    Returns:
        Dict with IGST, CGST, SGST, Cess keys
        
    Raises:
        InvalidPDFError: If PDF cannot be read
        ValueError: If net values cannot be extracted
    """
    breakup = extract_sysgen_breakup(pdf_path)
    row_d = breakup.row_d
    if not row_d:
        raise ValueError("Could not parse All other ITC net values from sysgen PDF")
    return row_d


def extract_breakup_dict(pdf_path: Path) -> Dict[str, Optional[Dict[str, float]]]:
    """Extract sysgen breakup as plain dict (for compatibility).
    
    Args:
        pdf_path: Path to sysgen PDF file
        
    Returns:
        Dict with keys: row_a, row_b, row_d
    """
    breakup = extract_sysgen_breakup(pdf_path)
    return {"row_a": breakup.row_a, "row_b": breakup.row_b, "row_d": breakup.row_d}


# ---------------------------------------------------------------------------
# Metadata extraction
# ---------------------------------------------------------------------------

def extract_metadata(pdf_path: Path) -> GSTR3BPDFMetadata:
    """Extract metadata (GSTIN, period, etc.) from GSTR-3B PDF.
    
    Note: Metadata extraction from PDFs is best-effort as formats vary.
    
    Args:
        pdf_path: Path to PDF file
        
    Returns:
        GSTR3BPDFMetadata with extracted values
    """
    return metadata_from_text("\n".join(_extract_pdf_text_lines(pdf_path)))


def metadata_from_text(text: str) -> GSTR3BPDFMetadata:
    gstin_match = re.search(r"GSTIN(?:\s+of\s+the\s+supplier)?\s*:?\s*([0-9]{2}[A-Z]{5}[0-9]{4}[A-Z][A-Z0-9]Z[A-Z0-9])", text, re.IGNORECASE)
    period = ""
    numeric = re.search(r"Return\s+Period\s*:?\s*(0[1-9]|1[0-2])/?(20\d{2})", text, re.IGNORECASE)
    if numeric:
        period = f"{numeric.group(1)}{numeric.group(2)}"
    else:
        months = "|".join(calendar.month_name[1:])
        month_match = re.search(rf"(?:Return\s+Period|Tax\s+period|\bPeriod)\s*:?\s*({months})(?:\s+(20\d{{2}}))?", text, re.IGNORECASE)
        fy_match = re.search(r"(?:Financial\s+\w{0,2}year|\bYear)\s*:?\s*(20\d{2})\s*-\s*(\d{2})", text, re.IGNORECASE)
        if month_match and (month_match.group(2) or fy_match):
            month = next(index for index in range(1, 13) if calendar.month_name[index].lower() == month_match.group(1).lower())
            year = int(month_match.group(2)) if month_match.group(2) else int(fy_match.group(1)) + (month < 4)
            period = f"{month:02d}{year}"
    arn_match = re.search(r"(?im)^\s*ARN\s*:?\s*([A-Z0-9]{10,})\b", text)
    trade_name = re.search(r"(?im)^\s*(?:\(b\)\s*)?Trade name(?: of the registered person)?\s*:?\s*([^\r\n]+)", text)
    return GSTR3BPDFMetadata(gstin=gstin_match.group(1).upper() if gstin_match else "", period=period,
                            trade_name=trade_name.group(1).strip() if trade_name else "",
                            arn=arn_match.group(1) if arn_match else "")


# ---------------------------------------------------------------------------
# Validation
# ---------------------------------------------------------------------------

def is_sysgen_pdf(pdf_path: Path) -> bool:
    """Check if PDF appears to be a system-generated GSTR-3B PDF.
    
    Checks for sysgen-specific markers in filename and content.
    
    Args:
        pdf_path: Path to PDF file
        
    Returns:
        True if PDF appears to be sysgen format
    """
    # Check filename
    filename_lower = pdf_path.name.lower()
    if "sysgen" in filename_lower or "systemgenerated" in filename_lower:
        return True
    
    # Check content markers
    try:
        lines = _extract_pdf_text_lines(pdf_path)
        text = "\n".join(lines[:50])  # Check first 50 lines only
        
        # Sysgen PDFs typically have table markers like "3Part AI"
        if re.search(r"3Part\s*[AB]I|4Part\s*BI", text, re.IGNORECASE):
            return True
    except Exception:
        pass
    
    return False


def validate_sysgen_pdf(pdf_path: Path) -> List[str]:
    """Validate sysgen PDF structure and return list of errors.
    
    Args:
        pdf_path: Path to sysgen PDF file
        
    Returns:
        List of error messages (empty if valid)
    """
    errors: List[str] = []
    
    if not pdf_path.exists():
        errors.append(f"File does not exist: {pdf_path}")
        return errors
    
    if pdf_path.suffix.lower() != ".pdf":
        errors.append(f"File is not a PDF: {pdf_path}")
        return errors
    
    try:
        lines = _extract_pdf_text_lines(pdf_path)
    except Exception as e:
        errors.append(f"Cannot read PDF: {e}")
        return errors
    
    if not lines:
        errors.append("PDF contains no extractable text")
        return errors
    
    # Check for expected sysgen markers
    text = " ".join(lines)
    if not re.search(r"GSTR[-\s]?3B|Form\s+GST[-\s]?3B", text, re.IGNORECASE):
        errors.append("PDF does not appear to be a GSTR-3B return")
    
    return errors


# ---------------------------------------------------------------------------
# Summary extraction (for complete PDF parsing)
# ---------------------------------------------------------------------------

def extract_summary_values(pdf_path: Path) -> Dict[str, Dict[str, float]]:
    """Extract summary table values from GSTR-3B PDF.
    
    Attempts to extract common summary values like outward supplies,
    ITC claimed, and tax paid. This is best-effort as PDF formats vary.
    
    Args:
        pdf_path: Path to PDF file
        
    Returns:
        Dict with extracted values organized by section
    """
    lines = _extract_pdf_text_lines(pdf_path)
    result: Dict[str, Dict[str, float]] = {}
    
    # Try to extract outward taxable supplies (Table 3.1a)
    osup = _extract_row_amounts(lines, r"3\.1\s*\(?a\)?.*taxable")
    if osup:
        result["osup_det"] = osup
    
    # Try to extract zero-rated supplies (Table 3.1b)
    ozero = _extract_row_amounts(lines, r"3\.1\s*\(?b\)?.*zero")
    if ozero:
        result["osup_zero"] = ozero
    
    # Try to extract ITC Net (Table 4)
    itc_net = _extract_row_amounts(lines, r"net\s+itc|itc\s+net")
    if itc_net:
        result["itc_net"] = itc_net
    
    return result
