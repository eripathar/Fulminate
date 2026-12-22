"""Read GSTR-1 PDF tables without discarding their subsection headings."""

from __future__ import annotations

import io
import re
from dataclasses import dataclass
from pathlib import Path

from Application.processing.parsers import gstr1pdf
from Application.processing.source_files.read_files import read_source_bytes


@dataclass(frozen=True)
class PdfDetailRow:
    heading: str
    subsection: str
    description: str
    records: int | None
    value: float | None
    igst: float | None
    cgst: float | None
    sgst: float | None
    cess: float | None


def extract_pdf_detail(path: Path) -> list[PdfDetailRow]:
    """Preserve headings so similarly named totals remain distinguishable.

    Missing numbers remain None. Callers must decide whether an absent tax
    head is inapplicable or evidence of an incomplete extraction.
    """
    import pdfplumber

    gstr1pdf._assert_valid_pdf(path)
    heading = ""
    subsection = ""
    result: list[PdfDetailRow] = []
    with pdfplumber.open(io.BytesIO(read_source_bytes(path))) as pdf:
        for page in pdf.pages:
            for table in gstr1pdf._clean_page(page).extract_tables(gstr1pdf._TABLE_SETTINGS) or []:
                for cells in table:
                    if not cells:
                        continue
                    description = gstr1pdf._clean_cell(cells[0])
                    if not description or description.lower() == "description":
                        continue
                    _, row = gstr1pdf._parse_table_row(cells)
                    if row is None:
                        if gstr1pdf._classify_section(description) or re.match(
                            r"^(?:11[AB](?:\(|\s)|14A\s|15A\s)", description, re.I
                        ):
                            heading, subsection = description, ""
                        elif heading:
                            subsection = description
                        continue
                    if heading:
                        result.append(PdfDetailRow(heading, subsection, row.description, row.records,
                                                   row.value, row.igst, row.cgst, row.sgst, row.cess))
    if not result:
        raise ValueError("Could not read the GSTR-1 PDF tables.")
    return result
