"""
GSTR Returns Parser Package

Centralized parsers for GSTR-1 ZIP, GSTR-2B JSON, GSTR-3B PDF files.
Each parser flattens data directly to table rows and includes validation.

Usage:
    from Application.processing.parsers import flatten_gstr1, flatten_gstr2b, flatten_gstr3b
    
    # GSTR-1 from ZIP
    rows = flatten_gstr1(zip_bytes)
    
    # GSTR-2B from JSON dict
    rows = flatten_gstr2b(json_data)
    
    # GSTR-3B summary
    summary = flatten_gstr3b(json_data)
    
    # Sysgen 3B PDF breakup
    breakup = extract_sysgen_breakup(Path("sysgen.pdf"))
"""

from __future__ import annotations

from importlib import import_module
from typing import TYPE_CHECKING

# GSTR-1 ZIP
from .gstr1zip import (
    flatten_gstr1,
    flatten_gstr1_payload,
    flatten_gstr1_from_file,
    flatten_for_export as flatten_gstr1_for_export,
    load_json_from_zip as load_gstr1_json_from_zip,
    load_json_from_zip_bytes as load_gstr1_json_from_zip_bytes,
    extract_metadata as extract_gstr1_metadata,
    extract_metadata_from_file as extract_gstr1_metadata_from_file,
    verify_zip as verify_gstr1_zip,
    compute_section_totals as gstr1_section_totals,
    validate_structure as validate_gstr1_structure,
    validate_totals as validate_gstr1_totals,
    sum_fields_recursive,
    gstr1_row_totals,
    GSTR1Row,
    GSTR1Metadata,
    GSTR1ValidationResult,
)

# GSTR-1 PDF

# GSTR-2B JSON
from .gstr2bjson import (
    flatten_gstr2b,
    flatten_gstr2b_with_diagnostics,
    flatten_gstr2b_from_file,
    flatten_gstr2b_conso,
    flatten_for_export as flatten_gstr2b_for_export,
    extract_metadata as extract_gstr2b_metadata,
    extract_metadata_from_file as extract_gstr2b_metadata_from_file,
    extract_itcsumm,
    compute_section_totals as gstr2b_section_totals,
    compute_section_totals_from_file as gstr2b_section_totals_from_file,
    validate_structure as validate_gstr2b_structure,
    validate_totals as validate_gstr2b_totals,
    GSTR2BRow,
    GSTR2BMetadata,
    GSTR2BValidationResult,
    GSTR2BDiagnostic,
    GSTR2BFlattenResult,
    TwoBComponents,
)

# GSTR-3B JSON
from .gstr3bjson import (
    flatten_gstr3b,
    flatten_gstr3b_from_file,
    flatten_for_export as flatten_gstr3b_for_export,
    extract_metadata as extract_gstr3b_metadata,
    extract_metadata_from_file as extract_gstr3b_metadata_from_file,
    extract_supply_totals,
    extract_supply_totals_from_file,
    extract_itc_net,
    extract_itc_net_from_file,
    extract_itc_available,
    extract_tax_paid,
    extract_tax_paid_from_file,
    extract_refund_inputs,
    extract_refund_inputs_from_file,
    validate_structure as validate_gstr3b_structure,
    validate_totals as validate_gstr3b_totals,
    gstr3b_row_totals,
    gstr3b_row_totals_from_file,
    to_summary_dataclass as gstr3b_to_summary,
    GSTR3BSummary,
    GSTR3BMetadata,
    GSTR3BValidationResult,
    GSTR3BInputs,
)
from .gstr3b_filing_status import derive_gstr3b_filing_status

# GSTR-3B full parser (rich dataclass — used by new conso exporter)
from .gstr3bjson_full import (
    GSTR3BRecord,
    parse_dict as parse_gstr3b_full,
    parse_file as parse_gstr3b_file,
)

# GSTR-3B PDF (sysgen)

# GSTR-3B filed PDF

# GSTR-3B PDF all sections (new API for comprehensive ITC breakup)

# Exceptions
from .exceptions import (
    GSTRParseError,
    InvalidGSTR1ZipError,
    InvalidGSTR2BJsonError,
    InvalidGSTR3BJsonError,
    GSTINMismatchError,
    PeriodExtractionError,
    InvalidPDFError,
)

if TYPE_CHECKING:
    from .gstr1pdf import (
        extract_gstr1,
        extract_meta,
        extract_totals as extract_gstr1_pdf_totals,
        extract_totals_extended as extract_gstr1_pdf_totals_extended,
        extract_text as extract_gstr1_pdf_text,
        extract_text_lines as extract_gstr1_pdf_lines,
        compute_net_total as compute_gstr1_pdf_net_total,
    )
    from .gstr3bpdf import (
        extract_sysgen_breakup,
        extract_all_other_itc_net,
        extract_breakup_dict as extract_sysgen_breakup_dict,
        pdf_text_lines as gstr3b_pdf_text_lines,
        pdf_full_text as gstr3b_pdf_full_text,
        extract_metadata as extract_gstr3b_pdf_metadata,
        is_sysgen_pdf,
        validate_sysgen_pdf,
        Sysgen3BBreakup,
        GSTR3BPDFMetadata,
    )
    from .gstr3b_filed_pdf import (
        FiledGSTR3BPDF,
        parse_filed_gstr3b_pdf,
    )
    from .gstr3bpdf_sections import (
        Sysgen3BAllSections,
        extract_sysgen_all_sections,
    )
    from .parser_einvoice import parse_einv
    from .parser_ewb import parse_ewb


_EXPORTS = {
    'extract_gstr1': ('Application.processing.parsers.gstr1pdf', 'extract_gstr1'),
    'extract_meta': ('Application.processing.parsers.gstr1pdf', 'extract_meta'),
    'extract_gstr1_pdf_totals': ('Application.processing.parsers.gstr1pdf', 'extract_totals'),
    'extract_gstr1_pdf_totals_extended': ('Application.processing.parsers.gstr1pdf', 'extract_totals_extended'),
    'extract_gstr1_pdf_text': ('Application.processing.parsers.gstr1pdf', 'extract_text'),
    'extract_gstr1_pdf_lines': ('Application.processing.parsers.gstr1pdf', 'extract_text_lines'),
    'compute_gstr1_pdf_net_total': ('Application.processing.parsers.gstr1pdf', 'compute_net_total'),
    'extract_sysgen_breakup': ('Application.processing.parsers.gstr3bpdf', 'extract_sysgen_breakup'),
    'extract_all_other_itc_net': ('Application.processing.parsers.gstr3bpdf', 'extract_all_other_itc_net'),
    'extract_sysgen_breakup_dict': ('Application.processing.parsers.gstr3bpdf', 'extract_breakup_dict'),
    'gstr3b_pdf_text_lines': ('Application.processing.parsers.gstr3bpdf', 'pdf_text_lines'),
    'gstr3b_pdf_full_text': ('Application.processing.parsers.gstr3bpdf', 'pdf_full_text'),
    'extract_gstr3b_pdf_metadata': ('Application.processing.parsers.gstr3bpdf', 'extract_metadata'),
    'is_sysgen_pdf': ('Application.processing.parsers.gstr3bpdf', 'is_sysgen_pdf'),
    'validate_sysgen_pdf': ('Application.processing.parsers.gstr3bpdf', 'validate_sysgen_pdf'),
    'Sysgen3BBreakup': ('Application.processing.parsers.gstr3bpdf', 'Sysgen3BBreakup'),
    'GSTR3BPDFMetadata': ('Application.processing.parsers.gstr3bpdf', 'GSTR3BPDFMetadata'),
    'FiledGSTR3BPDF': ('Application.processing.parsers.gstr3b_filed_pdf', 'FiledGSTR3BPDF'),
    'parse_filed_gstr3b_pdf': ('Application.processing.parsers.gstr3b_filed_pdf', 'parse_filed_gstr3b_pdf'),
    'Sysgen3BAllSections': ('Application.processing.parsers.gstr3bpdf_sections', 'Sysgen3BAllSections'),
    'extract_sysgen_all_sections': ('Application.processing.parsers.gstr3bpdf_sections', 'extract_sysgen_all_sections'),
    'parse_einv': ('Application.processing.parsers.parser_einvoice', 'parse_einv'),
    'parse_ewb': ('Application.processing.parsers.parser_ewb', 'parse_ewb'),
}


def __getattr__(name: str):
    try:
        module_name, attribute = _EXPORTS[name]
    except KeyError:
        raise AttributeError(f"module {__name__!r} has no attribute {name!r}") from None
    value = getattr(import_module(module_name), attribute)
    globals()[name] = value
    return value


__all__ = [
    # GSTR-1 ZIP
    "flatten_gstr1",
    "flatten_gstr1_from_file",
    "flatten_gstr1_for_export",
    "load_gstr1_json_from_zip",
    "load_gstr1_json_from_zip_bytes",
    "extract_gstr1_metadata",
    "extract_gstr1_metadata_from_file",
    "verify_gstr1_zip",
    "gstr1_section_totals",
    "validate_gstr1_structure",
    "validate_gstr1_totals",
    "sum_fields_recursive",
    "gstr1_row_totals",
    "GSTR1Row",
    "GSTR1Metadata",
    "GSTR1ValidationResult",
    # GSTR-1 PDF
    "extract_gstr1",
    "extract_meta",
    "extract_gstr1_pdf_totals",
    "extract_gstr1_pdf_totals_extended",
    "extract_gstr1_pdf_text",
    "extract_gstr1_pdf_lines",
    "compute_gstr1_pdf_net_total",
    # GSTR-2B JSON
    "flatten_gstr2b",
    "flatten_gstr2b_with_diagnostics",
    "flatten_gstr2b_from_file",
    "flatten_gstr2b_conso",
    "flatten_gstr2b_for_export",
    "extract_gstr2b_metadata",
    "extract_gstr2b_metadata_from_file",
    "extract_itcsumm",
    "gstr2b_section_totals",
    "gstr2b_section_totals_from_file",
    "validate_gstr2b_structure",
    "validate_gstr2b_totals",
    "GSTR2BRow",
    "GSTR2BMetadata",
    "GSTR2BValidationResult",
    "GSTR2BDiagnostic",
    "GSTR2BFlattenResult",
    "TwoBComponents",
    # GSTR-3B JSON
    "flatten_gstr3b",
    "flatten_gstr3b_from_file",
    "flatten_gstr3b_for_export",
    "extract_gstr3b_metadata",
    "extract_gstr3b_metadata_from_file",
    "extract_supply_totals",
    "extract_supply_totals_from_file",
    "extract_itc_net",
    "extract_itc_net_from_file",
    "extract_itc_available",
    "extract_tax_paid",
    "extract_tax_paid_from_file",
    "extract_refund_inputs",
    "extract_refund_inputs_from_file",
    "validate_gstr3b_structure",
    "validate_gstr3b_totals",
    "gstr3b_row_totals",
    "gstr3b_row_totals_from_file",
    "gstr3b_to_summary",
    "GSTR3BSummary",
    "GSTR3BMetadata",
    "GSTR3BValidationResult",
    "GSTR3BInputs",
    "derive_gstr3b_filing_status",
    # GSTR-3B full parser
    "GSTR3BRecord",
    "parse_gstr3b_full",
    "parse_gstr3b_file",
    # GSTR-3B PDF (sysgen)
    "extract_sysgen_breakup",
    "extract_all_other_itc_net",
    "extract_sysgen_breakup_dict",
    "gstr3b_pdf_text_lines",
    "gstr3b_pdf_full_text",
    "extract_gstr3b_pdf_metadata",
    "is_sysgen_pdf",
    "validate_sysgen_pdf",
    "Sysgen3BBreakup",
    "GSTR3BPDFMetadata",
    # GSTR-3B filed PDF
    "FiledGSTR3BPDF",
    "parse_filed_gstr3b_pdf",
    # GSTR-3B PDF all sections
    "Sysgen3BAllSections",
    "extract_sysgen_all_sections",
    # E-Way Bill and E-Invoice
    "parse_einv",
    "parse_ewb",
    # Exceptions
    "GSTRParseError",
    "InvalidGSTR1ZipError",
    "InvalidGSTR2BJsonError",
    "InvalidGSTR3BJsonError",
    "GSTINMismatchError",
    "PeriodExtractionError",
    "InvalidPDFError",
]
