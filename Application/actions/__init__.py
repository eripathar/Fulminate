"""Actions package for GST App.

Business logic orchestration layer. ZERO UI code.
All user interaction goes through UIAdapter callback injection.
"""

from Application.actions.login import (
    LoginActions, LoginResult, ClientListResult,
    get_gstin_folders, parse_gstin_from_folder, get_fy_options_for_gstin,
)
from Application.actions.export import (
    ExportActions, ExportRequest, ExportProgress, ExportResult,
)
from Application.actions.tax_liabilities_itc import (
    TaxLiabilitiesITCComparison, TaxLiabITCRequest, TaxLiabITCProgress, TaxLiabITCResult,
    run_tax_liab_itc_extraction,
)

__all__ = [
    # Login
    "LoginActions", "LoginResult", "ClientListResult",
    "get_gstin_folders", "parse_gstin_from_folder", "get_fy_options_for_gstin",
    # Export
    "ExportActions", "ExportRequest", "ExportProgress", "ExportResult",
    # Tax Liabilities & ITC Comparison
    "TaxLiabilitiesITCComparison", "TaxLiabITCRequest", "TaxLiabITCProgress", "TaxLiabITCResult",
    "run_tax_liab_itc_extraction",
]
