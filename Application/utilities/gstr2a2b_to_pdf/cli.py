"""Convert GST portal GSTR-2A and GSTR-2B Excel sheets to PDF.

Accepts an XLSX, ZIP, or folder and creates individual section PDFs and,
by default, a merged PDF in period order. Empty sections are skipped unless
requested. The 2A and 2B entry points select different default sheets; --sheets
can choose specific sections. Excel on Windows is required for rendering.
The source workbook is opened read-only and is never saved by this utility.
"""

from __future__ import annotations

import argparse
from pathlib import Path
from typing import Sequence

from .workflow import DEFAULT_SECTIONS, run_conversion


GSTR2B_DEFAULT_SECTIONS = (
    "ITC Available",
    "ITC not available",
    "B2B",
    "B2BA",
    "B2B-CDNR",
    "B2B-CDNRA",
    "ISD",
    "ISDA",
    "IMPG",
    "IMPGSEZ",
)


def _parser(profile: str) -> argparse.ArgumentParser:
    label = "GSTR-2A" if profile == "gstr2a" else "GSTR-2B"
    parser = argparse.ArgumentParser(
        description=f"Create separate and merged print-ready PDFs from {label} Excel workbooks."
    )
    parser.add_argument("input", nargs="?", help="Input folder, ZIP, or XLSX file")
    parser.add_argument("--output-dir", type=Path)
    parser.add_argument(
        "--sheets",
        help="Comma-separated worksheet names; profile defaults are used when omitted",
    )
    parser.add_argument(
        "--landscape",
        action="store_true",
        help="Use A4 landscape instead of the default portrait layout",
    )
    parser.add_argument(
        "--include-empty",
        action="store_true",
        help="Export header-only sheets that contain no transaction rows",
    )
    parser.add_argument(
        "--no-merge",
        action="store_true",
        help="Create separate section PDFs without the final merged PDF",
    )
    return parser


def main(
    argv: Sequence[str] | None = None,
    *,
    profile: str = "gstr2a",
    default_input_dir: Path | None = None,
) -> int:
    parser = _parser(profile)
    args = parser.parse_args(argv)
    raw_input = args.input
    if not raw_input and default_input_dir is not None:
        raw_input = str(default_input_dir)
    if not raw_input:
        raw_input = input("Input folder, ZIP, or XLSX: ").strip().strip('"')
    if not raw_input:
        parser.error("an input folder, ZIP, or XLSX file is required")

    defaults = DEFAULT_SECTIONS if profile == "gstr2a" else GSTR2B_DEFAULT_SECTIONS
    sections = (
        tuple(item.strip() for item in args.sheets.split(",") if item.strip())
        if args.sheets
        else defaults
    )
    profile_label = "GSTR2A" if profile == "gstr2a" else "GSTR2B"

    try:
        result = run_conversion(
            Path(raw_input),
            sections=sections,
            profile_label=profile_label,
            output_dir=args.output_dir,
            orientation="landscape" if args.landscape else "portrait",
            skip_empty=not args.include_empty,
            create_merged=not args.no_merge,
            progress_callback=print,
        )
    except Exception as exc:
        print(f"Error: {exc}")
        return 1

    print(f"Created {len(result.sections)} section PDF(s).")
    if result.merged_path:
        print(f"Merged PDF: {result.merged_path.name}")
    if result.skipped:
        print(f"Skipped {len(result.skipped)} empty section(s).")
    return 0
