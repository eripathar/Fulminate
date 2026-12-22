"""Shared download IO and validation helpers.

This module owns file-save, file-validation, and period utility helpers that
must remain import-safe.
"""

from __future__ import annotations

import asyncio
import base64
import errno
import json
import re
import shutil
import zipfile
from contextlib import asynccontextmanager
from pathlib import Path
from typing import AsyncIterator, Optional
from urllib.parse import urlsplit

from loguru import logger
from playwright.async_api import Page

from Application.mdlog import log_md
from Application.path_layout import client_dir, ledger_fy_dir, others_dir, raw_return_type_dir


BLOB_READ_TIMEOUT_SECONDS = 15


def _trace_md(message: str) -> None:
    try:
        log_md("info", message)
    except Exception:
        pass


class DownloadStorageFullError(RuntimeError):
    def __init__(self) -> None:
        super().__init__("Download storage is full. Free up space before retrying the unfinished files.")


def require_download_space(directory: Path) -> None:
    if shutil.disk_usage(directory).free == 0:
        raise DownloadStorageFullError()


def _raise_if_disk_full(error: OSError) -> None:
    if error.errno == errno.ENOSPC or getattr(error, "winerror", None) in {39, 112}:
        raise DownloadStorageFullError() from error


def pdf_text_lower(filepath: Path, max_pages: int = 2) -> str:
    """Best-effort PDF text extraction for identity checks."""
    try:
        import pdfplumber  # type: ignore
    except Exception:
        return ""

    try:
        with pdfplumber.open(str(filepath)) as pdf:
            chunks = []
            for page in pdf.pages[: max(1, int(max_pages))]:
                try:
                    chunks.append((page.extract_text() or "").lower())
                except Exception:
                    continue
            return "\n".join(chunks)
    except Exception:
        return ""


def verify_downloaded_file(filepath) -> bool:
    """Verify a downloaded file exists and has content."""
    if not filepath:
        return False
    path = Path(filepath)
    if not path.exists():
        logger.warning(f"Verify: file not found at {filepath}")
        return False
    if path.stat().st_size == 0:
        logger.warning(f"Verify: file is empty at {filepath}")
        return False
    return True


async def wait_for_new_downloaded_file(
    *,
    target_dir: Path,
    before_names: set[str],
    suffixes: tuple[str, ...] = (".pdf",),
    timeout_sec: float = 25.0,
) -> Optional[Path]:
    """Fallback detector for browser-saved files when download events are missed."""
    target_dir = Path(target_dir)
    target_dir.mkdir(parents=True, exist_ok=True)
    deadline = asyncio.get_event_loop().time() + max(1.0, float(timeout_sec))
    normalized_suffixes = {suffix.lower() for suffix in suffixes}

    while asyncio.get_event_loop().time() < deadline:
        try:
            candidates = []
            for path in target_dir.iterdir():
                if not path.is_file():
                    continue
                if path.name in before_names:
                    continue
                if normalized_suffixes and path.suffix.lower() not in normalized_suffixes:
                    continue
                try:
                    if path.stat().st_size <= 0:
                        continue
                except Exception:
                    continue
                candidates.append(path)

            if candidates:
                candidates.sort(key=lambda item: item.stat().st_mtime, reverse=True)
                return candidates[0]
        except Exception:
            pass

        await asyncio.sleep(0.5)

    return None


@asynccontextmanager
async def retain_download_blobs(page: Page) -> AsyncIterator[None]:
    """Hold blobs created during this download, including immediately revoked URLs."""
    installed = await page.evaluate("""() => {
        const key = Symbol.for("fulminate.downloadBlobs");
        if (globalThis[key]) return false;
        const original = URL.createObjectURL;
        const blobs = new Map();
        function capture(blob) {
            const url = original.call(this, blob);
            if (blob instanceof Blob && blob.size > 0) {
                blobs.set(url, blob);
                if (blobs.size > 8) blobs.delete(blobs.keys().next().value);
            }
            return url;
        }
        URL.createObjectURL = capture;
        globalThis[key] = { blobs, original, capture };
        return true;
    }""")
    try:
        yield
    finally:
        if installed:
            try:
                await page.evaluate("""() => {
                    const key = Symbol.for("fulminate.downloadBlobs");
                    const state = globalThis[key];
                    if (!state) return;
                    if (URL.createObjectURL === state.capture) URL.createObjectURL = state.original;
                    delete globalThis[key];
                }""")
            except Exception:
                logger.debug("Download blob capture cleanup could not reach the page.")


async def save_blob_url_to_file(blob_url: str, filepath: Path, *, page: Optional[Page]) -> bool:
    """Save a blob URL by fetching it from the originating Playwright page context."""
    if not blob_url or not str(blob_url).startswith("blob:"):
        return False
    if not page:
        return False

    script = """
        async (u) => {
            try {
                const retained = globalThis[Symbol.for("fulminate.downloadBlobs")]?.blobs.get(u);
                const source = retained || await fetch(u);
                if (!source || (!retained && !source.ok)) return null;
                const buffer = await source.arrayBuffer();
                const bytes = new Uint8Array(buffer);
                const chunkSize = 0x8000;
                let binary = '';
                for (let i = 0; i < bytes.length; i += chunkSize) {
                    binary += String.fromCharCode(...bytes.subarray(i, i + chunkSize));
                }
                return btoa(binary);
            } catch {
                return '__error__';
            }
        }
    """

    pages_to_try = [page]
    try:
        blob_origin = urlsplit(blob_url.removeprefix("blob:"))
        if blob_origin.scheme in {"https", "http"} and blob_origin.netloc:
            for current_page in page.context.pages:
                current_url = urlsplit(current_page.url)
                if current_page is not page and (current_url.scheme, current_url.netloc) == (blob_origin.scheme, blob_origin.netloc):
                    pages_to_try.append(current_page)
    except (AttributeError, ValueError):
        pass

    _trace_md(f"[DOWNLOAD TRACE] blob_fetch_pages_count={len(pages_to_try)}")

    for index, current_page in enumerate(pages_to_try):
        try:
            b64 = await asyncio.wait_for(current_page.evaluate(script, blob_url), timeout=BLOB_READ_TIMEOUT_SECONDS)
            if not b64:
                _trace_md(f"[DOWNLOAD TRACE] blob_fetch_page{index}_null")
                continue
            if b64 == "__error__":
                _trace_md(f"[DOWNLOAD TRACE] blob_fetch_page{index}_jserr")
                logger.info(f"[DOWNLOAD TRACE] blob_fetch_page{index}_jserr")
                continue

            filepath.parent.mkdir(parents=True, exist_ok=True)
            filepath.write_bytes(base64.b64decode(b64))
            if filepath.exists() and filepath.stat().st_size > 0:
                _trace_md(f"[DOWNLOAD TRACE] blob_fetch_page{index}_success bytes={filepath.stat().st_size}")
                return True
            _trace_md(f"[DOWNLOAD TRACE] blob_fetch_page{index}_empty_file")
        except OSError as exc:
            _raise_if_disk_full(exc)
            logger.info("[DOWNLOAD TRACE] blob_file_write_failed error_type={}", type(exc).__name__)
        except Exception as exc:
            _trace_md(f"[DOWNLOAD TRACE] blob_fetch_page{index}_exception={type(exc).__name__}")
            logger.info(f"[DOWNLOAD TRACE] blob_fetch_page{index}_exception={type(exc).__name__}")

    return False


async def save_playwright_download(
    download,
    filepath: Path,
    *,
    download_url: Optional[str] = None,
    page: Optional[Page] = None,
) -> None:
    """Save a nonempty artifact from the browser download or its originating blob."""
    filepath = Path(filepath)
    try:
        filepath.parent.mkdir(parents=True, exist_ok=True)
    except OSError as exc:
        _raise_if_disk_full(exc)
        raise
    require_download_space(filepath.parent)

    temp_path = None
    logger.info("[DOWNLOAD TRACE] save_start")
    _trace_md("[DOWNLOAD TRACE] save_start")

    if download_url and str(download_url).startswith("blob:"):
        _trace_md("[DOWNLOAD TRACE] blob_url_direct_attempt")
        if await save_blob_url_to_file(str(download_url), filepath, page=page):
            logger.info("[DOWNLOAD TRACE] blob_fallback_success")
            _trace_md("[DOWNLOAD TRACE] blob_fallback_success")
            return
        _trace_md("[DOWNLOAD TRACE] blob_fallback_failed -- falling through to save_as")

    try:
        await asyncio.wait_for(download.save_as(str(filepath)), timeout=30)
        if not filepath.is_file() or filepath.stat().st_size == 0:
            raise RuntimeError("Browser download produced an empty or missing file.")
        logger.info("[DOWNLOAD TRACE] save_as_success")
        _trace_md("[DOWNLOAD TRACE] save_as_success")
        return
    except OSError as exc:
        _raise_if_disk_full(exc)
        logger.error("[DOWNLOAD TRACE] save_as_failed error_type={}", type(exc).__name__)
    except Exception as exc:
        logger.error(f"[DOWNLOAD TRACE] save_as_failed error_type={type(exc).__name__}")
        _trace_md(f"[DOWNLOAD TRACE] save_as_failed error_type={type(exc).__name__}")

    try:
        temp_path = await asyncio.wait_for(download.path(), timeout=5)
    except Exception:
        temp_path = None

    if temp_path:
        try:
            temp_file = Path(temp_path)
            if temp_file.is_file() and temp_file.stat().st_size > 0:
                shutil.copy2(str(temp_file), str(filepath))
                logger.info("Copied Playwright temp file to target path")
                logger.info("[DOWNLOAD TRACE] temp_copy_success")
                _trace_md("[DOWNLOAD TRACE] temp_copy_success")
                return
        except OSError as exc:
            _raise_if_disk_full(exc)
            logger.error("Fallback copy from temp file failed: {}", type(exc).__name__)

        logger.error("[DOWNLOAD TRACE] save_failed")
        _trace_md("[DOWNLOAD TRACE] save_failed")

    require_download_space(filepath.parent)
    raise RuntimeError("The browser did not provide a usable download file.")


def extract_period_from_text(text: str) -> Optional[str]:
    match = re.search(r"(0[1-9]|1[0-2])(20\d{2})", text or "")
    return match.group(0) if match else None


def period_from_fy_month(fy: str, month_name: str) -> Optional[str]:
    month_map = {
        "january": 1,
        "february": 2,
        "march": 3,
        "april": 4,
        "may": 5,
        "june": 6,
        "july": 7,
        "august": 8,
        "september": 9,
        "october": 10,
        "november": 11,
        "december": 12,
    }
    try:
        start_year = int(str(fy).split("-")[0])
        month_num = month_map[str(month_name).strip().lower()]
        year = start_year if month_num >= 4 else start_year + 1
        return f"{month_num:02d}{year}"
    except Exception:
        return None


def is_gstr1_pdf(filepath: Path, suggested_filename: Optional[str] = None, download_url: Optional[str] = None) -> bool:
    name = filepath.name.lower()
    suggested = (suggested_filename or "").lower()
    url = (download_url or "").lower()

    if any(token in name for token in ("gstr3b", "gstr-3b")) or any(
        token in suggested for token in ("gstr3b", "gstr-3b")
    ):
        return False

    if any(token in name for token in ("gstr1", "gstr-1")):
        return True
    if any(token in suggested for token in ("gstr1", "gstr-1")):
        return True
    if "gstr1" in url or "gstr-1" in url:
        return True

    try:
        text = pdf_text_lower(filepath, max_pages=1)
        if not text:
            return True
        has_1 = any(token in text for token in ("gstr-1", "gstr1", "outward supplies", "details of outward"))
        has_3b = any(token in text for token in ("gstr-3b", "gstr3b", "monthly return"))
        if has_3b and not has_1:
            return False
        if has_1:
            return True
        return True
    except Exception:
        return True


def is_gstr3b_pdf(filepath: Path, suggested_filename: Optional[str] = None, download_url: Optional[str] = None) -> bool:
    """Validate whether a saved PDF is likely a genuine GSTR-3B file."""
    try:
        head = filepath.read_bytes()[:16]
        if not head.startswith(b"%PDF"):
            return False
    except Exception:
        return False

    try:
        name = filepath.name.lower()
    except Exception:
        name = ""

    suggested = (suggested_filename or "").lower()
    url = (download_url or "").lower()

    if "gstr1" in name or "gstr-1" in name or "gstr1" in suggested or "gstr-1" in suggested:
        return False

    if any(token in name for token in ("gstr3b", "gstr-3b")):
        return True
    if any(token in suggested for token in ("gstr3b", "gstr-3b")):
        return True
    if "gstr3b" in url or "gstr-3b" in url:
        return True

    try:
        text = pdf_text_lower(filepath, max_pages=2)
        if not text:
            return True

        has_3b = any(token in text for token in ("gstr-3b", "gstr3b", "form gstr-3b", "monthly return"))
        has_1 = any(token in text for token in ("gstr-1", "gstr1", "outward supplies"))

        if has_3b and not has_1:
            return True
        if has_3b:
            return True
        if has_1 and not has_3b:
            return False
        return True
    except Exception:
        return True


def is_gstr3b_sysgen_pdf(filepath: Path, suggested_filename: Optional[str] = None, download_url: Optional[str] = None) -> bool:
    """Best-effort validation for SYSTEM GENERATED GSTR-3B PDF."""
    try:
        head = filepath.read_bytes()[:16]
        if not head.startswith(b"%PDF"):
            return False
    except Exception:
        return False

    try:
        name = filepath.name.lower()
    except Exception:
        name = ""

    suggested = (suggested_filename or "").lower()
    url = (download_url or "").lower()
    hints = " ".join([name, suggested, url])

    if any(token in hints for token in ("gstr1", "gstr-1")):
        return False

    try:
        text = pdf_text_lower(filepath, max_pages=2)
        if not text:
            has_sys_hint = any(token in hints for token in ("systemgenerated", "system-generated", "system_generated", "sysgen"))
            has_3b_hint = any(token in hints for token in ("gstr3b", "gstr-3b"))
            return bool(has_sys_hint and has_3b_hint)

        has_3b = any(token in text for token in ("gstr-3b", "gstr3b", "form gstr-3b", "monthly return"))
        has_sys = "system generated" in text or "system-generated" in text
        has_1 = any(token in text for token in ("gstr-1", "gstr1", "outward supplies"))

        if has_sys and has_3b:
            return True
        if has_1 and not has_3b:
            return False
        return has_3b
    except Exception:
        return is_gstr3b_pdf(filepath, suggested_filename, download_url)


def is_tds_tcs_credit_received_pdf(
    filepath: Path,
    suggested_filename: Optional[str] = None,
    download_url: Optional[str] = None,
) -> bool:
    """Best-effort validation for the TDS and TCS credit received PDF."""
    try:
        head = filepath.read_bytes()[:16]
        if not head.startswith(b"%PDF"):
            return False
    except Exception:
        return False

    try:
        name = filepath.name.lower()
    except Exception:
        name = ""

    suggested = (suggested_filename or "").lower()
    url = (download_url or "").lower()
    hints = " ".join([name, suggested, url])

    if any(token in hints for token in ("gstr1", "gstr-1", "gstr2b", "gstr-2b", "gstr3b", "gstr-3b")):
        return False

    if any(token in hints for token in ("tds", "tcs", "credit received", "credit_received", "gstr2x")):
        return True

    try:
        text = pdf_text_lower(filepath, max_pages=2)
        if not text:
            return True
        has_tds = "tds" in text
        has_tcs = "tcs" in text
        has_credit = "credit received" in text or "credit" in text
        return bool(has_credit and (has_tds or has_tcs))
    except Exception:
        return True


def validate_download_identity(
    filepath: Path,
    return_type: str,
    format_type: str,
    expected_period: Optional[str] = None,
    suggested_filename: Optional[str] = None,
    download_url: Optional[str] = None,
) -> bool:
    if not verify_downloaded_file(filepath):
        return False

    name = filepath.name.lower()
    ext = filepath.suffix.lower()
    return_upper = return_type.upper()
    fmt = format_type.lower()

    if return_upper in ("GSTR1", "GSTR3B", "GSTR2X") and fmt in ("pdf", "sysgen_pdf") and ext != ".pdf":
        return False
    if return_upper == "GSTR2B" and fmt == "json" and ext != ".json":
        return False
    if return_upper == "GSTR2B" and fmt == "excel" and ext not in (".xlsx", ".xls"):
        return False
    if return_upper == "EINV" and fmt == "excel" and ext not in (".xlsx", ".xls"):
        return False

    combined = " ".join(filter(None, [name, (suggested_filename or "").lower(), (download_url or "").lower()]))
    observed_period = extract_period_from_text(combined)
    if expected_period and observed_period and observed_period != expected_period:
        logger.warning(
            f"Identity check failed: expected period {expected_period}, observed {observed_period} in {filepath.name}"
        )
        return False

    if return_upper == "GSTR1" and fmt == "pdf":
        return is_gstr1_pdf(filepath, suggested_filename, download_url)

    if return_upper == "GSTR3B" and fmt == "pdf":
        return is_gstr3b_pdf(filepath, suggested_filename, download_url)

    if return_upper == "GSTR3B" and fmt == "sysgen_pdf":
        return is_gstr3b_sysgen_pdf(filepath, suggested_filename, download_url)

    if return_upper == "GSTR2X" and fmt == "pdf":
        return is_tds_tcs_credit_received_pdf(filepath, suggested_filename, download_url)

    if return_upper == "GSTR2B" and fmt == "json":
        try:
            payload = json.loads(filepath.read_text(encoding="utf-8"))
            if not isinstance(payload, dict):
                return False
            text = json.dumps(payload).lower()
            if "gstr2b" not in text and "itc" not in text:
                return False
            if expected_period and expected_period not in text:
                logger.warning(f"GSTR2B Json does not contain expected period {expected_period}: {filepath.name}")
            return True
        except Exception:
            return False

    if return_upper == "GSTR2B" and fmt == "excel":
        from Application.processing.source_files.xlsx_workbook import validate_export_workbook, xlsx_sheet_names

        try:
            if ext == ".xls" and not zipfile.is_zipfile(filepath):
                from xlrd import XLRDError, open_workbook

                try:
                    workbook = open_workbook(str(filepath))
                except XLRDError:
                    return False
                try:
                    return bool(workbook.sheet_names())
                finally:
                    workbook.release_resources()
            if not xlsx_sheet_names(filepath):
                return False
            validate_export_workbook(filepath)
            return True
        except (OSError, ValueError):
            return False

    if return_upper == "EINV" and fmt == "excel":
        hints = " ".join(filter(None, [name, (suggested_filename or "").lower(), (download_url or "").lower()]))
        if any(token in hints for token in ("einvoice", "e-invoice", "irn")):
            return True
        return ext in (".xlsx", ".xls")

    return True


def nested_download_dir(
    base_dir: Path,
    gstin_folder: Optional[str],
    gstin: Optional[str],
    return_type: str,
    fy: Optional[str] = None,
) -> Path:
    """Resolve the correct download sub-directory for a return type."""
    base = Path(base_dir)
    folder = gstin_folder or gstin
    if folder:
        rt = str(return_type or "").strip()
        if rt in {"GSTR1", "GSTR2A", "GSTR2B", "GSTR3B", "GSTR2X"} and fy:
            folder_name = "TDS_and_TCS" if rt == "GSTR2X" else rt
            base = raw_return_type_dir(base, folder, fy, folder_name)
        elif rt in {"EINV", "EWB"} and fy:
            base = client_dir(base, folder) / str(fy) / rt
        elif rt in {"ECL", "ECrL", "ECRR"} and fy:
            base = ledger_fy_dir(base, folder, rt, fy)
        else:
            base = others_dir(base, folder)
    else:
        if fy:
            base = base / str(fy)
        base = base / str(return_type)
    base.mkdir(parents=True, exist_ok=True)
    return base


async def apply_cdp_download_behavior(page: Page, target: Path) -> None:
    from Application.processing.cdp_download_behavior import apply_cdp_download_behavior as _apply

    await _apply(page, target)


async def apply_default_download_behavior(page: Page) -> None:
    from Application.processing.cdp_download_behavior import apply_default_download_behavior as _apply

    await _apply(page)
