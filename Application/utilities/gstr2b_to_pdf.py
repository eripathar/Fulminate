"""GSTR-2B entry point for the shared GSTR-2A/2B Excel-to-PDF utility.

Uses the 2B sheet defaults and supports selecting sections, skipping empty
sheets, and merging PDFs. See gstr2a2b_to_pdf.cli for the shared command options.
"""

from __future__ import annotations

from pathlib import Path
from typing import Sequence

from Application.utilities.gstr2a2b_to_pdf.cli import main as _main


def main(
    argv: Sequence[str] | None = None,
    *,
    default_input_dir: Path | None = None,
) -> int:
    return _main(argv, profile="gstr2b", default_input_dir=default_input_dir)


__all__ = ["main"]
