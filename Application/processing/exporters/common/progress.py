from __future__ import annotations

from typing import Callable

from loguru import logger

from Application.mdlog import log_md


def make_export_phase_message(export_label: str, backend_name: str, phase: str) -> str:
    return f"{export_label} Export ({backend_name}): {phase}"


def report_export_phase(
    export_label: str,
    backend_name: str,
    phase: str,
    *,
    progress_callback: Callable[[str], None] | None = None,
) -> str:
    message = make_export_phase_message(export_label, backend_name, phase)
    logger.info(message)
    log_md("info", message)
    if progress_callback:
        progress_callback(message)
    return message
