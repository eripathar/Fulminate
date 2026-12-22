"""PDF merging and structural verification for GST Excel exports."""

from __future__ import annotations

import os
from pathlib import Path
from typing import Sequence
import tempfile

from pypdf import PdfReader, PdfWriter


A4_WIDTH_POINTS = 595.28
A4_HEIGHT_POINTS = 841.89
A4_TOLERANCE_POINTS = 2.0
MIN_PAGE_TEXT_CHARS = 20


def validate_pdf(path: Path) -> int:
    """Reopen a PDF and reject unreadable, blank, or non-A4 pages."""

    path = Path(path)
    if not path.is_file() or path.stat().st_size == 0:
        raise ValueError(f"PDF was not created correctly: {path.name}")

    try:
        reader = PdfReader(str(path))
    except Exception as exc:
        raise ValueError(f"PDF cannot be reopened: {path.name}") from exc
    if not reader.pages:
        raise ValueError(f"PDF contains no pages: {path.name}")

    for page_number, page in enumerate(reader.pages, start=1):
        width = float(page.mediabox.width)
        height = float(page.mediabox.height)
        portrait_a4 = (
            abs(width - A4_WIDTH_POINTS) <= A4_TOLERANCE_POINTS
            and abs(height - A4_HEIGHT_POINTS) <= A4_TOLERANCE_POINTS
        )
        landscape_a4 = (
            abs(width - A4_HEIGHT_POINTS) <= A4_TOLERANCE_POINTS
            and abs(height - A4_WIDTH_POINTS) <= A4_TOLERANCE_POINTS
        )
        if not (portrait_a4 or landscape_a4):
            raise ValueError(
                f"PDF page is not A4: {path.name}, page {page_number}"
            )
        text = (page.extract_text() or "").strip()
        if len(text) < MIN_PAGE_TEXT_CHARS:
            raise ValueError(
                f"PDF page appears blank: {path.name}, page {page_number}"
            )
    return len(reader.pages)


def merge_pdfs(
    sections: Sequence[tuple[str, Path]],
    output_path: Path,
) -> Path:
    """Merge section PDFs atomically and add one bookmark per section."""

    if not sections:
        raise ValueError("At least one section PDF is required for merging.")

    output_path = Path(output_path).resolve()
    output_path.parent.mkdir(parents=True, exist_ok=True)
    writer = PdfWriter()
    for title, path in sections:
        writer.append(str(path), outline_item=title)
    writer.add_metadata(
        {
            "/Title": "GST Excel sections - print-ready merged PDF",
            "/Creator": "GST App internal GSTR Excel PDF utility",
        }
    )

    with tempfile.TemporaryDirectory(
        prefix="gstr_merge_", dir=output_path.parent
    ) as temp_dir:
        temp_pdf = Path(temp_dir) / output_path.name
        with temp_pdf.open("wb") as stream:
            writer.write(stream)
        os.replace(temp_pdf, output_path)
    return output_path
