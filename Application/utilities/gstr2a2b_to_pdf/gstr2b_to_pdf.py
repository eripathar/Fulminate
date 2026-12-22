"""Create GSTR-2B section PDFs and a merged PDF from portal Excel files.

Accepts an XLSX, ZIP, or folder. Empty sections are skipped by default.
Use --help to select sections, output folder, orientation, or merge options.
Rendering uses Microsoft Excel on Windows and leaves source files unchanged.
This entry point uses shared GSTR-2A/2B code with GSTR-2B sheet defaults.
"""

from __future__ import annotations

from pathlib import Path
import sys

PROJECT_ROOT = next(
    (parent for parent in Path(__file__).resolve().parents if (parent / "Application").is_dir()),
    None,
)
if PROJECT_ROOT is None:
    raise RuntimeError("Could not locate the GST App project root.")
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from Application.utilities.gstr2b_to_pdf import main


if __name__ == "__main__":
    raise SystemExit(main())
