"""Pin a Conso run's verified SysGen facts before workbook generation."""
from __future__ import annotations

from collections import Counter
from pathlib import Path
from typing import Callable

from Application.processing.source_files.select_files import select_files
from Application.processing.source_files.validate_files import ValidatedFile


def preflight_sysgen(base_dir: Path, folder: str, periods: list[str],
                    progress_callback: Callable[[str], None] | None = None) -> dict[str, ValidatedFile]:
    selected = select_files(
        base_dir, folder, periods, "GSTR3B", "pdf", sysgen_only=True,
        register=False, sysgen_lookup_only=True, progress_callback=progress_callback,
    )
    records = {period: selected.validated[paths[0]] for period, paths in selected.files.items()}
    if progress_callback:
        counts = Counter(record.sysgen.outcome if record.sysgen else "required" for record in records.values())
        progress_callback(
            f"SysGen files checked: {counts['complete'] + counts['partial'] + counts['failed']} reused, "
            f"{counts['partial']} partial, {counts['failed']} failed, {counts['required']} require preparation."
        )
    return records
