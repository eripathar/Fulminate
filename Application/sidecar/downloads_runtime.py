from __future__ import annotations

import asyncio
from collections import Counter
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable

from loguru import logger
from Application.downloads.availability_store import IndexUnavailableError, StaleAvailabilityIndexError, availability_db_path, set_sync_state
from Application.downloads.availability_sync import build_download_matrix, delete_event_paths, resolve_gstin_folder, sync_client_paths
from Application.downloads.index.index_owner import IndexOwner

try:
    from watchdog.events import FileSystemEventHandler
    from watchdog.observers import Observer
except ImportError:
    FileSystemEventHandler = object
    Observer = None


@dataclass
class DownloadsRuntime:
    download_root: Path
    observer: object | None = None
    scans: dict[str, asyncio.Task] = field(default_factory=dict)
    scan_states: dict[str, tuple[str, str]] = field(default_factory=dict)
    owner: IndexOwner | None = None
    rebuild_requests: set[str] = field(default_factory=set)
    scan_preparation: dict[str, dict[str, int]] = field(default_factory=dict)

    def start(self) -> None:
        if self.owner is not None:
            return
        owner = IndexOwner(self.download_root)
        owner.acquire()
        self.owner = owner
        if Observer is None:
            logger.warning("Download file watcher is unavailable; use Rescan files after manual changes.")
            return
        try:
            observer = Observer()
            observer.schedule(_DownloadAvailabilityEventHandler(self.handle_created, self.handle_deleted), str(self.download_root), recursive=True)
            observer.start()
            self.observer = observer
        except Exception:
            self.stop()
            raise

    async def finish_scans(self) -> None:
        if self.scans:
            await asyncio.gather(*self.scans.values(), return_exceptions=True)

    def stop(self) -> None:
        if self.observer is not None:
            self.observer.stop()
            self.observer.join(timeout=5)
            self.observer = None
        if self.owner is not None:
            self.owner.release()
            self.owner = None

    def handle_created(self, path: Path) -> None:
        # Created/modified events do not prove that writing has finished.
        # Saved workflows register exact files; manual additions/edits need Rescan.
        pass

    def handle_deleted(self, path: Path) -> None:
        self._apply_watcher_event(delete_event_paths, path)

    def _apply_watcher_event(self, operation, path: Path) -> None:
        try:
            operation(self.download_root, [path])
        except Exception:
            # Watchers are hints; explicit registration and Rescan remain authoritative.
            logger.warning("File index event deferred. Rescan files after manual changes.")

    def request_sync(self, gstin_folder: str, *, rebuild_index: bool = False) -> str:
        availability_db_path(self.download_root, gstin_folder)  # Validate before queuing.
        task = self.scans.get(gstin_folder)
        if task is not None and not task.done():
            if rebuild_index:
                self.rebuild_requests.add(gstin_folder)
            return "running"
        self.scan_states[gstin_folder] = ("queued", "")
        self.scans[gstin_folder] = asyncio.create_task(self._run_scan(gstin_folder, rebuild_index=rebuild_index))
        return "queued"

    async def sync_client(self, gstin_folder: str, *, rebuild_index: bool = False) -> str:
        self.request_sync(gstin_folder, rebuild_index=rebuild_index)
        revision = await asyncio.shield(self.scans[gstin_folder])
        status, message = self.scan_states[gstin_folder]
        if status == "failed":
            raise IndexUnavailableError(message)
        return revision

    async def _run_scan(self, folder: str, *, rebuild_index: bool) -> str:
        self.scan_states[folder] = ("running", "")
        counts = Counter()
        self.scan_preparation[folder] = {}
        loop = asyncio.get_running_loop()

        def update(state):
            counts[state] += 1
            self.scan_preparation[folder] = dict(counts)

        try:
            while True:
                try:
                    revision = await asyncio.to_thread(sync_client_paths, self.download_root, folder, rebuild_index=rebuild_index,
                                                       preparation_progress=lambda state: loop.call_soon_threadsafe(update, state))
                    await asyncio.to_thread(set_sync_state, availability_db_path(self.download_root, folder), folder, in_progress=False)
                except Exception:
                    if folder not in self.rebuild_requests or rebuild_index:
                        raise
                if folder not in self.rebuild_requests or rebuild_index:
                    break
                self.rebuild_requests.discard(folder)
                rebuild_index = True
            self.scan_states[folder] = ("completed", "")
            return revision
        except Exception as exc:
            message = str(exc) if isinstance(exc, (ValueError, IndexUnavailableError)) else "Rescan failed. Check access to this client's files and retry Rescan files."
            self.scan_states[folder] = ("failed", message)
            logger.warning("Client file rescan failed; previous committed index remains available when intact.")
            return "0"
        finally:
            self.rebuild_requests.discard(folder)

    def get_matrix_payload(self, *, gstin_folder: str, gstin: str = "") -> dict[str, object]:
        folder = resolve_gstin_folder(self.download_root, gstin_folder, gstin)
        if not folder:
            return {"gstin_folder": "", "groups": [], "financial_years": [], "revision": "0", "index_state": "not_built", "sync_in_progress": False, "scan_status": "idle", "last_synced_at": None, "last_error": ""}
        try:
            matrix = build_download_matrix(self.download_root, folder)
        except (IndexUnavailableError, StaleAvailabilityIndexError) as exc:
            stale_path = isinstance(exc, StaleAvailabilityIndexError)
            damaged = stale_path or exc.rebuild_required
            message = "The file index has invalid file locations. Use Rebuild index." if stale_path else str(exc)
            matrix = {"gstin_folder": folder, "groups": [], "financial_years": [], "revision": "0", "index_state": "damaged" if damaged else "unavailable", "last_synced_at": None, "last_error": message}
        status, message = self.scan_states.get(folder, ("idle", ""))
        matrix["scan_status"] = status
        matrix["sysgen_preparation"] = self.scan_preparation.get(folder, {})
        matrix["sync_in_progress"] = status in {"queued", "running"}
        if message:
            matrix["last_error"] = message
        return matrix


class _DownloadAvailabilityEventHandler(FileSystemEventHandler):  # type: ignore[misc]
    def __init__(
        self,
        on_created: Callable[[Path], None],
        on_deleted: Callable[[Path], None],
    ) -> None:
        super().__init__()
        self._on_created = on_created
        self._on_deleted = on_deleted

    def on_created(self, event) -> None:
        if getattr(event, "is_directory", False):
            return
        self._on_created(Path(str(event.src_path)))

    def on_modified(self, event) -> None:
        if getattr(event, "is_directory", False):
            return
        self._on_created(Path(str(event.src_path)))

    def on_moved(self, event) -> None:
        if getattr(event, "is_directory", False):
            return
        self._on_deleted(Path(str(event.src_path)))
        self._on_created(Path(str(event.dest_path)))

    def on_deleted(self, event) -> None:
        if getattr(event, "is_directory", False):
            return
        self._on_deleted(Path(str(event.src_path)))


_RUNTIME: DownloadsRuntime | None = None


def get_downloads_runtime(download_root: Path) -> DownloadsRuntime:
    global _RUNTIME
    resolved = Path(download_root).expanduser().resolve()
    if _RUNTIME is None or _RUNTIME.download_root != resolved:
        _RUNTIME = DownloadsRuntime(download_root=resolved)
    return _RUNTIME
