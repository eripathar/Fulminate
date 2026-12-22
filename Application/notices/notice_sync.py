from __future__ import annotations

import asyncio
import inspect
from contextlib import asynccontextmanager
from dataclasses import dataclass
from datetime import date
from typing import AsyncIterator, Callable

from Application.browser_core.gst_session_identity import verify_active_gst_identity
from Application.notices.notice_portal_list import (
    PORTAL_CONTROL_TIMEOUT_MS,
    PortalControlUnavailable,
    apply_notice_date_filter,
    check_with_homepage_recovery,
    navigate_to_notice_dashboard,
    scan_notice_dashboard,
)
from Application.notices.notice_json_repository import JsonNoticeRepository
from Application.notices.notice_repository import utc_now

NOTICE_START_DATE = date(2017, 7, 1)


class NoticeOperationBusy(RuntimeError):
    pass


class NoticeSyncCancelled(asyncio.CancelledError):
    pass


class NoticeCoordinator:
    def __init__(self) -> None:
        self._guard = asyncio.Lock()
        self._active: set[str] = set()

    async def try_start(self, operation_name: str) -> bool:
        async with self._guard:
            if operation_name in self._active:
                return False
            self._active.add(operation_name)
            return True

    async def finish(self, operation_name: str) -> None:
        async with self._guard:
            self._active.discard(operation_name)

    @asynccontextmanager
    async def operation(self, operation_name: str) -> AsyncIterator[None]:
        if not await self.try_start(operation_name):
            raise NoticeOperationBusy("Another notice synchronization is already running.")
        try:
            yield
        finally:
            await self.finish(operation_name)


NOTICE_COORDINATOR = NoticeCoordinator()


@dataclass(frozen=True)
class BasicNoticeResult:
    checked_at: str
    scan_status: str
    pages_scanned: int
    scanned_count: int
    new_count: int
    updated_count: int
    unchanged_count: int
    issue_codes: tuple[str, ...]
    state_revision: int
    dashboard_scan: object


async def _progress(callback, message: str) -> None:
    if callback is None:
        return
    result = callback(message)
    if inspect.isawaitable(result):
        await result


async def _cancel_checkpoint(cancelled: Callable[[], object] | None) -> None:
    if cancelled is None:
        return
    result = cancelled()
    if inspect.isawaitable(result):
        result = await result
    if result:
        raise NoticeSyncCancelled()


async def sync_notices_basic(
    *,
    downloader,
    client_id: str,
    expected_gstin: str,
    repository: JsonNoticeRepository | None = None,
    progress_callback=None,
    cancelled: Callable[[], object] | None = None,
) -> BasicNoticeResult:
    """Discover notice dashboard rows without opening any row action."""
    async with NOTICE_COORDINATOR.operation(f"sync_notices:{client_id}"):
        await _cancel_checkpoint(cancelled)
        await _progress(progress_callback, "Verifying active registration")
        await verify_active_gst_identity(downloader, expected_gstin)
        page = getattr(downloader, "page", None)
        if page is None:
            raise RuntimeError("The GST portal browser is not available.")

        to_date = date.today()

        async def scan_notices(active_page):
            await _progress(progress_callback, "Opening Notices dashboard")
            if not await navigate_to_notice_dashboard(active_page, timeout_ms=PORTAL_CONTROL_TIMEOUT_MS):
                raise PortalControlUnavailable("The Notices dashboard could not be opened.")
            await apply_notice_date_filter(active_page, from_date=NOTICE_START_DATE, to_date=to_date)
            await _cancel_checkpoint(cancelled)
            return await scan_notice_dashboard(
                active_page,
                progress_callback=lambda message: asyncio.create_task(_progress(progress_callback, message)),
                checkpoint=lambda: _cancel_checkpoint(cancelled),
            )

        scan = await check_with_homepage_recovery(
            downloader, expected_gstin, scan_notices,
            progress=lambda message: _progress(progress_callback, message),
            checkpoint=lambda: _cancel_checkpoint(cancelled),
        )
        await _cancel_checkpoint(cancelled)
        await _progress(progress_callback, "Verifying registration before save")
        await verify_active_gst_identity(downloader, expected_gstin)
        await _cancel_checkpoint(cancelled)

        checked_at = utc_now()
        await _progress(progress_callback, "Saving discovery state")
        if repository is None:
            from Application.sidecar.notice_paths import create_client_notice_repository

            repository = create_client_notice_repository()
        store = repository
        applied = await asyncio.to_thread(store.apply_basic_scan, client_id, expected_gstin, {
            "checked_at": checked_at, "status": scan.status, "pages_scanned": scan.pages_scanned,
            "portal_page_limit_reached": scan.portal_page_limit_reached,
            "issue_codes": scan.issue_codes, "rows": scan.rows,
        })
        issue_codes = list(applied["issue_codes"])
        return BasicNoticeResult(
            checked_at=checked_at,
            scan_status=scan.status,
            pages_scanned=scan.pages_scanned,
            scanned_count=len(scan.rows),
            new_count=int(applied["new_count"]),
            updated_count=int(applied["updated_count"]),
            unchanged_count=int(applied["unchanged_count"]),
            issue_codes=tuple(sorted(set(issue_codes))),
            state_revision=int(applied["discovery_revision"]),
            dashboard_scan=scan,
        )
