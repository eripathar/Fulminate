"""Tax Liabilities & ITC Comparison portal extraction action.

Provides high-level action interface for extracting Tax Liabilities and ITC
comparison data from the GST portal and saving to Excel reports.
"""

from __future__ import annotations

import asyncio
from dataclasses import dataclass, field
from pathlib import Path
from typing import TYPE_CHECKING, Optional, Callable, Awaitable, Dict, Any, List

from loguru import logger

if TYPE_CHECKING:
    from playwright.async_api import Page

from .tax_liabilities_itc_comparison import (
    extract_and_export_tax_liab_itc,
    PortalTableExtractor,
)


@dataclass
class TaxLiabITCRequest:
    """Request parameters for Tax Liabilities & ITC extraction."""
    gstin: str = ""
    legal_name: str = ""
    output_dir: Optional[str] = None  # Defaults to Downloads/others/Portal Comparison reports
    financial_year: str = ""  # Empty selects the most recently completed financial year.


@dataclass
class TaxLiabITCProgress:
    """Progress update for Tax Liabilities & ITC extraction."""
    message: str
    stage: str = ""  # e.g., "navigation", "extraction", "export"
    completed_tables: int = 0
    total_tables: int = 0


@dataclass
class TaxLiabITCResult:
    """Result of Tax Liabilities & ITC extraction."""
    success: bool
    message: str = ""
    output_file: str = ""
    tables_extracted: int = 0
    errors: List[str] = field(default_factory=list)


class TaxLiabilitiesITCComparison:
    """Action class for Tax Liabilities & ITC Comparison extraction."""

    def __init__(
        self,
        page: Optional[Page] = None,
        progress_callback: Optional[Callable[[TaxLiabITCProgress], None]] = None,
    ):
        self.page = page
        self.progress_callback = progress_callback or (lambda _: None)

    def _report(self, message: str, stage: str = "", completed: int = 0, total: int = 0) -> None:
        """Report progress message."""
        logger.info(message)
        progress = TaxLiabITCProgress(
            message=message,
            stage=stage,
            completed_tables=completed,
            total_tables=total,
        )
        try:
            self.progress_callback(progress)
        except Exception:
            pass

    async def run_extraction(self, request: TaxLiabITCRequest, page: Page, verify_identity: Optional[Callable[[], Awaitable[None]]] = None) -> TaxLiabITCResult:
        """Execute Tax Liabilities & ITC extraction workflow.

        Args:
            request: Extraction request with GSTIN, legal name, output directory
            page: Authenticated Playwright page

        Returns:
            TaxLiabITCResult with success status and output file path
        """
        errors: List[str] = []

        try:
            self._report("Starting Tax Liabilities & ITC Comparison extraction...", stage="init")

            output_dir = Path(request.output_dir) if request.output_dir else None

            self._report("Navigating to Tax Liabilities and ITC Comparison page...", stage="navigation")
            result_path = await extract_and_export_tax_liab_itc(
                page=page,
                gstin=request.gstin,
                legal_name=request.legal_name,
                output_dir=output_dir,
                financial_year=request.financial_year,
                verify_identity=verify_identity,
            )

            if result_path:
                self._report(f"✓ Successfully extracted and saved to: {result_path.name}", stage="export")
                return TaxLiabITCResult(
                    success=True,
                    message="Tax Liabilities & ITC comparison extracted successfully",
                    output_file=str(result_path),
                    errors=errors,
                )
            else:
                msg = "Could not download the comparison workbook. Check the financial year and portal session, then retry."
                errors.append(msg)
                self._report(f"✗ {msg}", stage="export")
                return TaxLiabITCResult(
                    success=False,
                    message=msg,
                    errors=errors,
                )

        except Exception as e:
            error_msg = f"Error during extraction: {str(e)}"
            errors.append(error_msg)
            self._report(f"✗ {error_msg}", stage="error")
            logger.exception("Tax Liabilities & ITC extraction failed")
            return TaxLiabITCResult(
                success=False,
                message=error_msg,
                errors=errors,
            )

    async def extract_specific_tables(
        self,
        page: Page,
        gstin: str = "",
        legal_name: str = "",
    ) -> Dict[str, Any]:
        """Extract specific tables from the portal page without exporting to Excel.

        Args:
            page: Authenticated Playwright page
            gstin: GSTIN identifier
            legal_name: Legal name for metadata

        Returns:
            Dict with extracted tables as dataframes (serialized to dict)
        """
        try:
            self._report("Initializing table extraction...", stage="init")
            extractor = PortalTableExtractor(page, gstin=gstin, legal_name=legal_name)

            self._report("Navigating to Tax Liabilities and ITC Comparison page...", stage="navigation")
            nav_success = await extractor.navigate_to_tax_liab_itc()
            if not nav_success:
                msg = "Failed to navigate to Tax Liabilities and ITC Comparison page"
                self._report(f"✗ {msg}", stage="navigation")
                return {"success": False, "tables": {}, "message": msg}

            self._report("Extracting tables from portal...", stage="extraction")
            tables = await extractor.extract_all_tables()

            if not tables:
                msg = "No tables found on the page"
                self._report(f"✗ {msg}", stage="extraction")
                return {"success": False, "tables": {}, "message": msg}

            self._report(
                f"✓ Successfully extracted {len(tables)} table(s)",
                stage="extraction",
                completed=len(tables),
                total=len(tables),
            )
            return {
                "success": True,
                "tables": {k: v.to_dict() for k, v in tables.items()},
                "message": f"Extracted {len(tables)} tables",
            }

        except Exception as e:
            msg = f"Error extracting tables: {str(e)}"
            self._report(f"✗ {msg}", stage="error")
            logger.exception("Table extraction failed")
            return {
                "success": False,
                "tables": {},
                "message": msg,
            }


# Convenience function for CLI/script usage
async def run_tax_liab_itc_extraction(
    page: Page,
    gstin: str = "",
    legal_name: str = "",
    output_dir: Optional[Path] = None,
    progress_callback: Optional[Callable[[TaxLiabITCProgress], None]] = None,
    financial_year: str = "",
    verify_identity: Optional[Callable[[], Awaitable[None]]] = None,
) -> TaxLiabITCResult:
    """Convenience function for running Tax Liabilities & ITC extraction.

    Args:
        page: Authenticated Playwright page
        gstin: GSTIN identifier
        legal_name: Legal name for report
        output_dir: Output directory
        progress_callback: Optional progress callback function

    Returns:
        TaxLiabITCResult with success status and file path.
    """
    action = TaxLiabilitiesITCComparison(page=page, progress_callback=progress_callback)
    request = TaxLiabITCRequest(
        gstin=gstin,
        legal_name=legal_name,
        output_dir=str(output_dir) if output_dir else None,
        financial_year=financial_year,
    )
    return await action.run_extraction(request, page, verify_identity=verify_identity)
