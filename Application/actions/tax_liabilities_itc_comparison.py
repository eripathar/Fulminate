"""Tax Liabilities and ITC Comparison portal extraction and Excel export."""

from __future__ import annotations
from Application.excel_metadata import save_export

from Application.sidecar.config import resolve_default_download_dir

import io
import re
import tempfile
import zipfile
from datetime import datetime
from pathlib import Path
from typing import TYPE_CHECKING, Any, Awaitable, Callable, Dict, Optional
from urllib.parse import urlsplit

import pandas as pd
from loguru import logger
from openpyxl import Workbook
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter
from Application.browser_core.login_detection import is_authenticated_page
from Application.browser_core.popup import dismiss_portal_popups
from Application.processing.download_io import save_playwright_download

if TYPE_CHECKING:
    from playwright.async_api import Locator, Page


TAX_LIAB_ITC_RETURN_TYPE = "Tax Liabilities & ITC"
PORTAL_COMPARISON_DIR = Path("Downloads") / "others" / "Portal Comparison reports"

SEL_NAV_SERVICES = 'a.dropdown-toggle:has-text("Services")'
SEL_NAV_RETURNS = 'li.has-sub:has(ul.isubmenu.ret)'
SEL_NAV_TAX_LIAB = (
    'a:has-text("Tax liabilities and ITC comparison"), '
    'a:has-text("Tax Liabilities and ITC")'
)
SEL_DATA_TABLE = "table"

HEADER_FILL = PatternFill(start_color="4472C4", end_color="4472C4", fill_type="solid")
HEADER_FONT = Font(bold=True, color="FFFFFF", size=11)
ALT_ROW_FILL = PatternFill(start_color="F2F2F2", end_color="F2F2F2", fill_type="solid")
BORDER = Border(
    left=Side(style="thin", color="000000"),
    right=Side(style="thin", color="000000"),
    top=Side(style="thin", color="000000"),
    bottom=Side(style="thin", color="000000"),
)


class PortalTableExtractor:
    """Extract tables from the GST portal Tax Liabilities & ITC page."""

    def __init__(self, page: Page, gstin: str = "", legal_name: str = ""):
        self.page = page
        self.gstin = gstin
        self.legal_name = legal_name
        self.extracted_tables: Dict[str, pd.DataFrame] = {}

    async def navigate_to_tax_liab_itc(self) -> bool:
        """Navigate to Tax Liabilities and ITC Comparison via the Services menu."""
        try:
            logger.info("Navigating to Tax Liabilities and ITC Comparison page")
            if not await is_authenticated_page(self.page):
                raise RuntimeError("GST portal login needs attention.")
            await dismiss_portal_popups(self.page)
            portal_url = urlsplit(self.page.url)
            if (portal_url.scheme == "https" and portal_url.hostname == "return.gst.gov.in"
                    and portal_url.path == "/returns/auth/comparison"
                    and await self.page.locator('select[name="fin"]').count()):
                return True
            await self.page.locator(SEL_NAV_SERVICES).first.click(timeout=10000)
            if not await is_authenticated_page(self.page):
                raise RuntimeError("GST portal login needs attention.")
            await self.page.locator(SEL_NAV_RETURNS).first.hover(timeout=10000)
            await self.page.locator(SEL_NAV_TAX_LIAB).first.click(timeout=10000)
            try:
                await self.page.wait_for_load_state("networkidle", timeout=15000)
            except Exception:
                pass
            await self.page.locator('select[name="fin"]').wait_for(state="visible", timeout=10000)
            portal_url = urlsplit(self.page.url)
            if portal_url.hostname != "return.gst.gov.in" or portal_url.path != "/returns/auth/comparison":
                raise RuntimeError("The GST comparison page did not open.")
            if not await is_authenticated_page(self.page):
                raise RuntimeError("GST portal login needs attention.")
            return True
        except Exception:
            logger.error("Could not open the GST portal comparison page.")
            return False

    async def extract_all_tables(self) -> Dict[str, pd.DataFrame]:
        """Extract every visible HTML table into a DataFrame."""
        try:
            await self.page.wait_for_load_state("networkidle", timeout=15000)
            tables = await self.page.locator(SEL_DATA_TABLE).all()
            logger.info(f"Found {len(tables)} table(s) on page")

            for idx, table in enumerate(tables):
                try:
                    df = await self._extract_table_dataframe(table)
                    if df.empty:
                        continue
                    table_name = f"Table_{idx + 1}"
                    heading = await self._find_preceding_heading(table)
                    if heading:
                        table_name = heading
                    self.extracted_tables[table_name] = df
                    logger.debug(
                        f"Extracted {table_name}: {len(df)} rows, {len(df.columns)} columns"
                    )
                except Exception as exc:
                    logger.warning(f"Failed to extract table {idx}: {exc}")

            return self.extracted_tables
        except Exception as exc:
            logger.error(f"Table extraction failed: {exc}")
            return {}

    async def _extract_table_dataframe(self, table_element: Locator) -> pd.DataFrame:
        """Convert a single HTML table to a DataFrame."""
        try:
            table_html = await table_element.inner_html()
            dfs = pd.read_html(io.StringIO(table_html))
            if dfs:
                return dfs[0]
        except Exception as exc:
            logger.debug(f"Failed to extract table as HTML: {exc}")

        try:
            headers = []
            rows = []

            header_cells = await table_element.locator("thead tr th, thead tr td").all()
            for cell in header_cells:
                headers.append((await cell.text_content() or "").strip())

            body_rows = await table_element.locator("tbody tr").all()
            for row in body_rows:
                row_data = []
                cells = await row.locator("td, th").all()
                for cell in cells:
                    row_data.append((await cell.text_content() or "").strip())
                if row_data:
                    rows.append(row_data)

            if headers and rows:
                max_cols = max(len(headers), *(len(row) for row in rows))
                padded_headers = headers + [""] * (max_cols - len(headers))
                padded_rows = [row + [""] * (max_cols - len(row)) for row in rows]
                return pd.DataFrame(padded_rows, columns=padded_headers[:max_cols])
            return pd.DataFrame()
        except Exception as exc:
            logger.error(f"Fallback table extraction also failed: {exc}")
            return pd.DataFrame()

    async def _find_preceding_heading(self, element: Locator) -> Optional[str]:
        """Find the nearest preceding heading for naming the extracted sheet."""
        try:
            heading = await element.locator(
                "xpath=preceding::h1[1] | preceding::h2[1] | preceding::h3[1] | preceding::h4[1]"
            ).first.text_content()
            if heading:
                return heading.strip()[:50]
        except Exception:
            pass
        return None

    async def extract_to_excel(self, output_dir: Optional[Path] = None) -> Optional[Path]:
        """Export extracted tables to a multi-sheet Excel workbook."""
        if not self.extracted_tables:
            logger.warning("No tables to export")
            return None

        target_dir = Path(output_dir) if output_dir is not None else resolve_default_download_dir() / "Tax Liabilities ITC Comparison"
        target_dir.mkdir(parents=True, exist_ok=True)

        timestamp = datetime.now().strftime("%d%m%Y_%H%M%S")
        gstin_str = (self.gstin.replace(" ", "") if self.gstin else "UNKNOWN")[:20]
        legal_name_str = (self.legal_name.replace(" ", "_") if self.legal_name else "Report")[:30]
        output_path = target_dir / f"TaxLiab_ITC_{gstin_str}_{legal_name_str}_{timestamp}.xlsx"

        try:
            wb = Workbook()
            wb.remove(wb.active)

            ws_meta = wb.create_sheet(title="Metadata", index=0)
            ws_meta["A1"] = "GSTIN"
            ws_meta["B1"] = self.gstin
            ws_meta["A2"] = "Legal Name"
            ws_meta["B2"] = self.legal_name
            ws_meta["A3"] = "Extracted Date"
            ws_meta["B3"] = datetime.now().isoformat()
            ws_meta["A4"] = "Total Tables"
            ws_meta["B4"] = len(self.extracted_tables)

            for row in ws_meta.iter_rows(min_row=1, max_row=4, min_col=1, max_col=2):
                for cell in row:
                    cell.border = BORDER
                    cell.alignment = Alignment(horizontal="left", vertical="center")
                if row[0].row == 1:
                    row[0].fill = HEADER_FILL
                    row[0].font = HEADER_FONT
                    row[1].fill = HEADER_FILL
                    row[1].font = HEADER_FONT

            ws_meta.column_dimensions["A"].width = 20
            ws_meta.column_dimensions["B"].width = 50

            used_titles = {"Metadata"}
            for table_name, df in self.extracted_tables.items():
                if df.empty:
                    continue

                sheet_name = self._unique_sheet_title(str(table_name)[:30] or "Table", used_titles)
                ws = wb.create_sheet(title=sheet_name)

                for col_idx, col_name in enumerate(df.columns, 1):
                    cell = ws.cell(row=1, column=col_idx, value=str(col_name))
                    cell.fill = HEADER_FILL
                    cell.font = HEADER_FONT
                    cell.border = BORDER
                    cell.alignment = Alignment(
                        horizontal="center",
                        vertical="center",
                        wrap_text=True,
                    )

                for row_idx, row in enumerate(df.itertuples(index=False), 2):
                    for col_idx, value in enumerate(row, 1):
                        cell = ws.cell(row=row_idx, column=col_idx, value=value)
                        if row_idx % 2 == 0:
                            cell.fill = ALT_ROW_FILL
                        cell.border = BORDER
                        cell.alignment = Alignment(
                            horizontal="left",
                            vertical="top",
                            wrap_text=True,
                        )

                for col_idx, col_name in enumerate(df.columns, 1):
                    col_letter = get_column_letter(col_idx)
                    max_length = max(
                        len(str(col_name)),
                        max((len(str(val)) for val in df.iloc[:, col_idx - 1].astype(str)), default=0),
                    )
                    ws.column_dimensions[col_letter].width = min(max_length + 2, 50)

            save_export(wb, output_path, 'tax_comparison', names=(self.legal_name,))
            logger.info(f"Exported Tax Liabilities & ITC comparison to {output_path}")
            return output_path
        except Exception as exc:
            logger.error(f"Excel export failed: {exc}")
            return None

    @staticmethod
    def _unique_sheet_title(base_name: str, used_titles: set[str]) -> str:
        """Return a workbook-safe unique sheet title."""
        candidate = base_name[:31] or "Table"
        suffix = 1
        while candidate in used_titles:
            stem = base_name[: max(0, 28 - len(str(suffix)))]
            candidate = f"{stem}_{suffix}"[:31]
            suffix += 1
        used_titles.add(candidate)
        return candidate


async def extract_and_export_tax_liab_itc(
    page: Page,
    gstin: str = "",
    legal_name: str = "",
    output_dir: Optional[Path] = None,
    financial_year: str = "",
    verify_identity: Optional[Callable[[], Awaitable[None]]] = None,
) -> Optional[Path]:
    """Download the portal's comparison workbook for one financial year."""
    extractor = PortalTableExtractor(page, gstin=gstin, legal_name=legal_name)
    nav_success = await extractor.navigate_to_tax_liab_itc()
    if not nav_success:
        logger.error("Failed to navigate to Tax Liabilities and ITC Comparison page")
        return None

    now = datetime.now()
    start = now.year - (1 if now.month < 4 else 0) - 1
    year = financial_year or f"{start}-{(start + 1) % 100:02d}"
    try:
        if not re.fullmatch(r"20\d{2}-\d{2}", year) or (int(year[:4]) + 1) % 100 != int(year[-2:]):
            raise ValueError("Financial year must use YYYY-YY format.")
        await dismiss_portal_popups(page)
        if not await is_authenticated_page(page):
            raise RuntimeError("GST portal login needs attention.")
        await page.locator('select[name="fin"]').select_option(label=year, timeout=10000)
        await page.locator('button:has-text("SEARCH")').click(timeout=10000)
        try:
            await page.wait_for_load_state("networkidle", timeout=15000)
        except Exception:
            pass
        button = page.locator('button:has-text("Download Comparison reports (Excel)")')
        await button.wait_for(state="visible", timeout=15000)
        if not await is_authenticated_page(page):
            raise RuntimeError("GST portal login needs attention.")
        await dismiss_portal_popups(page)
        if verify_identity is not None:
            await verify_identity()
        async with page.expect_download(timeout=60000) as download_info:
            await button.click(timeout=10000)
        download = await download_info.value
        if verify_identity is not None:
            await verify_identity()
        target_dir = Path(output_dir) if output_dir is not None else resolve_default_download_dir() / "Tax Liabilities ITC Comparison"
        target_dir.mkdir(parents=True, exist_ok=True)
        from Application.browser_core.manual_downloads import find_unique_save_path
        target = find_unique_save_path(target_dir, f"Portal_Comparison_{year}_{now:%Y%m%d_%H%M%S}.xlsx")
        with tempfile.TemporaryDirectory() as temp_dir:
            staged = Path(temp_dir) / "comparison.xlsx"
            await save_playwright_download(download, staged, download_url=download.url, page=page)
            if not staged.is_file() or not zipfile.is_zipfile(staged):
                raise RuntimeError("The portal returned an invalid Excel workbook.")
            from openpyxl import load_workbook
            workbook = load_workbook(staged, read_only=True)
            try:
                if not workbook.sheetnames:
                    raise RuntimeError("The portal workbook has no worksheets.")
            finally:
                workbook.close()
            import shutil
            if verify_identity is not None:
                await verify_identity()
            shutil.copyfile(staged, target)
        return target
    except Exception:
        logger.error("Could not download the portal comparison workbook; check the selected year and portal session.")
        return None
