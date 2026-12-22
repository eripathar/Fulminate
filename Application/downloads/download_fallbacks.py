from __future__ import annotations

from typing import TYPE_CHECKING, Callable, List

from Application.downloads.browser_period_rules import mmyyyy_to_browser_period

if TYPE_CHECKING:
    from Application.main_browser_automation import GSTDownloader
    from Application.orchestrator import DownloadJob


def friendly_return_label(return_type: str, format_type: str) -> str:
    r = str(return_type or "").strip().upper()
    f = str(format_type or "").strip().lower()
    if r == "EINV" and f == "excel":
        return "Einvoice"
    if r == "EWB":
        return "Ewaybill"
    if r == "GSTR1" and f == "pdf":
        return "GSTR-1 PDF"
    if r == "GSTR2B" and f == "excel":
        return "GSTR-2B Excel"
    if r == "GSTR2B" and f == "json":
        return "GSTR-2B JSON"
    if r == "GSTR3B" and f == "pdf":
        return "GSTR-3B PDF"
    if r == "GSTR3B" and f == "sysgen_pdf":
        return "GSTR-3B Sysgen PDF"
    if r == "GSTR2X" and f == "pdf":
        return "TDS and TCS PDF"
    return f"{r} {format_type}".strip()


def flatten_download_output(output) -> List[str]:
    if output is None:
        return []
    if isinstance(output, (list, tuple, set)):
        return [str(item) for item in output if item]
    return [str(output)]


async def run_playwright_gstr2b_json_for_period(
    downloader: "GSTDownloader",
    job: "DownloadJob",
    *,
    period: str,
    io_context,
    report_callback: Callable[[str], None],
) -> List[str]:
    browser_period = mmyyyy_to_browser_period(period)
    if not browser_period:
        raise RuntimeError(f"Could not convert {period} to browser period format")

    fy, quarter, month = browser_period.split("_", 2)
    setattr(downloader, "_current_fy", fy)
    setattr(downloader, "_current_period", downloader._period_from_fy_month(fy, month))

    await downloader.ensure_browser_started()
    current_url = str(getattr(getattr(downloader, "page", None), "url", "") or "")
    if not current_url or "gst.gov.in" not in current_url:
        await downloader.navigate_to_gst_portal()

    report_callback(f"{month} {fy} | GSTR-2B JSON | Switching to Playwright")
    await downloader.navigate_to_returns(force_full=True)
    await downloader.set_period_and_search(fy, quarter, month)

    output = await downloader.download_gstr2b("json", io_context=io_context)
    verified = [
        path for path in flatten_download_output(output)
        if path and downloader._verify_downloaded_file(path)
    ]
    if not verified:
        raise RuntimeError(f"Playwright GSTR-2B JSON download did not produce a verified file set for {period}")
    return verified
