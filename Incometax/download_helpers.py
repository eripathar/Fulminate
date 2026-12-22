from __future__ import annotations

from contextlib import asynccontextmanager
from contextvars import ContextVar
from pathlib import Path
import shutil
from tempfile import TemporaryDirectory
from uuid import uuid4

from loguru import logger
from playwright.async_api import Download, Page

from Application.processing.download_io import apply_cdp_download_behavior, apply_default_download_behavior
from Incometax.models import IncomeTaxDownloadedFile

_portal_staging: ContextVar[tuple[Path, Path] | None] = ContextVar("income_tax_portal_staging", default=None)


async def use_portal_filenames_in_browser(page: Page, folder: Path) -> None:
    folder.mkdir(parents=True, exist_ok=True)
    try:
        await apply_cdp_download_behavior(page, folder.resolve())
    except Exception as exc:
        logger.warning("Could not set browser download folder for portal filenames: {}", exc)


async def restore_browser_downloads(page: Page) -> None:
    """Return Chromium to its profile-configured manual download folder."""
    try:
        await apply_default_download_behavior(page)
    except Exception as exc:
        logger.warning("Could not restore manual download folder: {}", exc)


@asynccontextmanager
async def portal_download_folder(page: Page, folder: Path):
    folder = folder.resolve()
    folder.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(prefix=".portal-download-", dir=folder) as temporary:
        staging = Path(temporary)
        token = _portal_staging.set((folder, staging))
        try:
            await use_portal_filenames_in_browser(page, staging)
            yield
        finally:
            _portal_staging.reset(token)
            await restore_browser_downloads(page)


async def save_download(download: Download, folder: Path, kind: str) -> IncomeTaxDownloadedFile:
    folder.mkdir(parents=True, exist_ok=True)
    filename = download.suggested_filename
    if not filename or filename in {".", ".."} or any(separator in filename for separator in ("/", "\\", ":")):
        raise ValueError("The portal provided an invalid download filename.")
    path = folder / filename
    source = await _download_source(download)
    portal_staging = _portal_staging.get()
    if source is None and portal_staging is not None and folder.resolve() == portal_staging[0]:
        candidate = portal_staging[1] / filename
        if _has_content(candidate) and not await download.failure():
            source = candidate
    if source is not None and source.resolve() == path.resolve() and _has_content(path):
        return IncomeTaxDownloadedFile(kind=kind, filename=filename, path=path)

    staging = folder / f".{path.name}.{uuid4().hex}.part"
    try:
        if source is not None and _has_content(source):
            shutil.copy2(source, staging)
        else:
            await download.save_as(staging)
        if not _has_content(staging):
            raise RuntimeError(f"Downloaded file is empty: {filename}")
        staging.replace(path)
        if source is not None and source.resolve() != path.resolve():
            try:
                source.unlink()
            except OSError:
                pass
    finally:
        if staging.exists():
            staging.unlink(missing_ok=True)
    return IncomeTaxDownloadedFile(kind=kind, filename=filename, path=path)


async def _download_source(download: Download) -> Path | None:
    try:
        raw_path = await download.path()
    except Exception:
        raw_path = None
    if raw_path:
        source = Path(raw_path)
        if _has_content(source):
            return source

    return None


def _has_content(path: Path) -> bool:
    try:
        return path.is_file() and path.stat().st_size > 0
    except OSError:
        return False
