"""Bounded, same-process PDF preparation shared by all intake paths."""
from __future__ import annotations

from collections import OrderedDict
from concurrent.futures import CancelledError, Future, ThreadPoolExecutor, TimeoutError
from dataclasses import dataclass, field
from functools import partial
import logging
from pathlib import Path
from threading import Event, RLock
from time import monotonic
from typing import Callable
from uuid import uuid4

from .sysgen_cache import JsonSysGenStore, SysGenStore
from .sysgen_extraction import extract_sysgen, parser_fingerprint
from .sysgen_record import MAX_SNAPSHOT_BYTES, SourceSnapshot, SysGenFacts

MAX_PENDING = 8
MAX_RECENT = 256
_LOG = logging.getLogger(__name__)


class PreparationUnavailable(ValueError):
    pass


class ExtractionFailed(ValueError):
    pass


@dataclass
class _Job:
    size: int
    cancel: Event = field(default_factory=Event)
    future: Future | None = None
    waiters: int = 0


class SysGenPreparation:
    def __init__(self, store: SysGenStore, *,
                 extract: Callable = extract_sysgen, max_jobs: int = MAX_PENDING,
                 max_bytes: int = MAX_SNAPSHOT_BYTES):
        self.store = store
        self._extract = extract
        self._max_jobs = max_jobs
        self._max_bytes = max_bytes
        self._worker = ThreadPoolExecutor(max_workers=1, thread_name_prefix="sysgen-pdf")
        self._lock = RLock()
        self._jobs: dict[tuple[str, str], _Job] = {}
        self._bytes = 0
        self._recent: OrderedDict[tuple[str, str], SysGenFacts | None] = OrderedDict()

    def prepare(self, path: Path, snapshot: SourceSnapshot, *, action: str, managed: bool = False,
                retry: bool = False, cancelled: Callable[[], bool] = lambda: False,
                progress: Callable[[str], None] = lambda _: None,
                publish_if: Callable[[SysGenFacts], bool] = lambda _: True) -> SysGenFacts:
        if cancelled():
            raise CancelledError()
        if managed:
            hit = self.store.lookup(path, snapshot)
            if hit.facts is not None:
                _LOG.debug("SysGen cache reused action=%s outcome=%s", action, hit.facts.outcome)
                progress("reused")
                return hit.facts
        key = (snapshot.sha256, parser_fingerprint())
        with self._lock:
            if key in self._recent and (not retry or self._recent[key] is not None):
                facts = self._recent[key]
                self._recent.move_to_end(key)
                if facts is None:
                    raise ExtractionFailed("PDF preparation previously failed. Use Rescan to retry.")
                job = None
            else:
                facts = None
                job = self._jobs.get(key)
                if job is not None and job.cancel.is_set():
                    raise PreparationUnavailable("PDF preparation is stopping. Try again when it finishes.")
                if job is None:
                    size = len(snapshot.content)
                    if len(self._jobs) >= self._max_jobs or self._bytes + size > self._max_bytes:
                        raise PreparationUnavailable("PDF preparation is at capacity. Try again after queued files finish.")
                    job = _Job(size)
                    self._jobs[key] = job
                    self._bytes += size
                    job.future = self._worker.submit(self._run, snapshot, job.cancel, action, monotonic(), uuid4().hex)
                    job.future.add_done_callback(partial(self._finished, key, job))
                job.waiters += 1
        if job is not None:
            try:
                progress("queued")
                while True:
                    if cancelled():
                        raise CancelledError()
                    try:
                        facts = job.future.result(timeout=0.1)
                        break
                    except TimeoutError:
                        if job.future.done():
                            raise
            finally:
                last_waiter = False
                with self._lock:
                    job.waiters -= 1
                    if not job.waiters and not job.future.done():
                        job.cancel.set()
                        job.future.cancel()
                        last_waiter = True
                if last_waiter and cancelled():
                    # A sole caller owns this staging lifetime. Queued work has
                    # already cancelled. A running page has to return first.
                    try:
                        job.future.result()
                    except (CancelledError, ExtractionFailed):
                        pass
        if cancelled():
            raise CancelledError()
        if managed and facts.kind == "sysgen" and publish_if(facts):
            try:
                self.store.publish(path, snapshot, facts)
            except (OSError, ValueError):
                _LOG.warning("SysGen cache publication failed action=%s", action)
                progress("cache_write_failed")
                return facts
        progress("reused" if job is None else "prepared" if facts.outcome == "complete" else facts.outcome)
        return facts

    def _run(self, snapshot: SourceSnapshot, cancel: Event, action: str, submitted: float,
             operation_id: str) -> SysGenFacts:
        started = monotonic()
        outcome = "failed"
        _LOG.debug("Starting PDF preparation operation=%s action=%s", operation_id, action)
        try:
            facts = self._extract(snapshot, cancel.is_set)
            outcome = facts.outcome
            return facts
        except CancelledError:
            outcome = "cancelled"
            raise
        except Exception as exc:
            raise ExtractionFailed("The PDF could not be prepared. Check the original and retry.") from exc
        finally:
            _LOG.info("PDF preparation operation=%s action=%s outcome=%s queue_seconds=%.3f extract_seconds=%.3f",
                      operation_id, action, outcome, started - submitted, monotonic() - started)

    def _finished(self, key: tuple[str, str], job: _Job, future: Future) -> None:
        with self._lock:
            self._jobs.pop(key)
            self._bytes -= job.size
            if future.cancelled() or job.cancel.is_set():
                return
            self._recent[key] = None if future.exception() else future.result()
            self._recent.move_to_end(key)
            if len(self._recent) > MAX_RECENT:
                self._recent.popitem(last=False)

    def close(self) -> None:
        self._worker.shutdown(wait=True, cancel_futures=True)


PREPARATION = SysGenPreparation(JsonSysGenStore())
