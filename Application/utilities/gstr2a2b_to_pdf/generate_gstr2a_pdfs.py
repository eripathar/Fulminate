"""Create GSTR-2A section PDFs and a merged PDF from portal Excel files.

Accepts an XLSX, ZIP, or folder. Empty sections are skipped by default.
Use --help to select sections, output folder, orientation, or merge options.
Rendering uses Microsoft Excel on Windows and leaves source files unchanged.
The shared implementation also supports GSTR-2B via its separate entry point.
"""

from __future__ import annotations

from pathlib import Path
import sys

PROJECT_ROOT = Path(__file__).resolve().parents[3]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from Application.utilities.gstr2a2b_to_pdf.cli import main


if __name__ == "__main__":
    raise SystemExit(main())
