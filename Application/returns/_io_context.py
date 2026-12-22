"""Dependency injection context for return download engines.

This module provides a dataclass that bundles all file IO and portal-interaction
helpers, allowing return engines to accept them as a parameter instead of
binding directly to GSTDownloader instance methods.

This enables:
- Decoupling returns modules from GSTDownloader coupling
- Easier testing with mock contexts
- Flexible IO strategy swapping
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING, Any, Awaitable, Callable, Dict, Optional

if TYPE_CHECKING:
    from Application.main_browser_automation import GSTDownloader


@dataclass
class ReturnIOContext:
    """Dependency injection bundle for return download engine IO operations.
    
    Each field is a callable that provides the download-IO behavior needed by
    return engines (gstr1_browser, gstr2b_browser, gstr3b_browser).
    
    Attributes:
        nested_download_dir: Callable to resolve download subdirectory for return type
        validate_download_identity: Callable to verify downloaded file matches expected return
        save_playwright_download: Callable to save a Playwright download to disk with fallbacks
        wait_for_new_downloaded_file: Callable to detect newly-saved file in directory
        extract_cookies: Callable to extract session cookies from browser
        handle_access_denied_error: Callable to recover from "Access Denied" portal page
    """

    nested_download_dir: Callable[[str, Optional[str]], Path]
    validate_download_identity: Callable[
        [Path, str, str, Optional[str], Optional[str], Optional[str]], bool
    ]
    save_playwright_download: Callable[[Any, Path, Optional[str]], Awaitable[None]]
    wait_for_new_downloaded_file: Callable[..., Awaitable[Optional[Path]]]
    extract_cookies: Callable[[], Awaitable[Dict[str, str]]]
    handle_access_denied_error: Callable[[], Awaitable[None]]


def build_return_io_context(downloader: GSTDownloader) -> ReturnIOContext:
    """Factory function to construct a ReturnIOContext from a GSTDownloader instance.
    
    This bridges the legacy GSTDownloader interface (which has wrapper methods
    like _nested_download_dir, _validate_download_identity, etc.) to the new
    dependency-injected ReturnIOContext format.
    
    Args:
        downloader: An initialized GSTDownloader instance
        
    Returns:
        A ReturnIOContext with all fields bound to downloader's helper methods
    """
    return ReturnIOContext(
        nested_download_dir=downloader._nested_download_dir,
        validate_download_identity=downloader._validate_download_identity,
        save_playwright_download=downloader._save_playwright_download,
        wait_for_new_downloaded_file=downloader._wait_for_new_downloaded_file,
        extract_cookies=downloader.extract_cookies,
        handle_access_denied_error=downloader.handle_access_denied_error,
    )
