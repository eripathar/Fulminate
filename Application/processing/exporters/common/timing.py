from __future__ import annotations

from contextlib import contextmanager
from time import perf_counter
from typing import Callable, Iterator

from loguru import logger

from Application.mdlog import log_md

from .progress import report_export_phase


@contextmanager
def timed_export_phase(
    export_label: str,
    backend_name: str,
    phase: str,
    *,
    progress_callback: Callable[[str], None] | None = None,
) -> Iterator[None]:
    report_export_phase(export_label, backend_name, phase, progress_callback=progress_callback)
    started_at = perf_counter()
    try:
        yield
    finally:
        elapsed = perf_counter() - started_at
        message = f"TIMING | {export_label} | {backend_name} | {phase} | {elapsed:.2f}s"
        logger.info(message)
        log_md("info", message)
