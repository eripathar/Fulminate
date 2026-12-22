"""Extract SysGen identity and table values in one original-PDF text pass."""
from __future__ import annotations

from concurrent.futures import CancelledError
from decimal import Decimal
from functools import lru_cache
from hashlib import sha256
from importlib.metadata import version
from io import BytesIO
import json
import re
from typing import Callable, Iterable

from .sysgen_record import Cell, CellState, ROW_KEYS, SourceSnapshot, SysGenFacts


PARSER_VERSION = "2-original-anchored-rows"
TEXT_SETTINGS = {"x_tolerance": 3, "y_tolerance": 3, "layout": False}

_SECTION = re.compile(r"\bbreak\s*up\s+of\s+table\s+4\s*([A-D])\s*\((\d+)\)|\bSection\s+[IVX]+\s*:", re.I)
_PART = re.compile(r"(?<![A-Za-z0-9])([34])[\s_]*part[\s_]*([AB])[\s_]*(IV|III|II|I)\b", re.I)
_NET = re.compile(r"\(D\)\s*=\s*\(A\)", re.I)
_AMOUNT = re.compile(r"[+-]?\d+(?:,\d{2,3})*(?:\.\d{2})?|[-–—]|N/?A|[?�]|\(cid:\d+\)", re.I)
_SYS_GEN = re.compile(r"\bsystem\s*generated\s+(?:form\s+GSTR[-\s]*3B|summary)\b", re.I)
_OTHER_HEADER = re.compile(r"(?im)^\s*FORM\s+GSTR[-\s]*(?:1|3B)\s*$")


@lru_cache(maxsize=1)
def _engine_versions() -> tuple[str, str]:
    return version("pdfplumber"), version("pdfminer.six")


def parser_spec() -> dict:
    pdfplumber, pdfminer = _engine_versions()
    return {"version": PARSER_VERSION, "pdfplumber": pdfplumber,
            "pdfminer": pdfminer, "text": TEXT_SETTINGS.copy()}


def parser_fingerprint() -> str:
    return sha256(json.dumps(parser_spec(), sort_keys=True).encode()).hexdigest()


def _amounts(text: str, count: int, page: int) -> tuple[Cell, ...] | None:
    # Take the printed tax columns as a unit. Scanning for the last four numbers
    # across a window can silently substitute values from another row.
    tokens = text.split()
    tail = tokens[-count:]
    if len(tail) != count or not all(_AMOUNT.fullmatch(token) for token in tail):
        return None
    if len(tokens) > count and _AMOUNT.fullmatch(tokens[-count - 1]):
        return None
    cells = []
    for token in tail:
        if token in {"-", "–", "—"} or token.upper().replace("/", "") == "NA":
            cells.append(Cell(CellState.NOT_APPLICABLE, page=page))
        elif token in {"?", "�"} or token.startswith("("):
            cells.append(Cell(CellState.UNREADABLE, page=page))
        else:
            cells.append(Cell(CellState.VALUE, Decimal(token.replace(",", "")), page))
    return tuple(cells)


def _section_rows(section: str, lines: list[tuple[int, str]]) -> dict[str, tuple[Cell, ...]]:
    gross_id = {"4a1": "IV", "4a3": "III", "4a4": "II", "4a5": "I"}[section]
    markers: list[tuple[int, str, int]] = []
    for i, (_, line) in enumerate(lines):
        part = _PART.search(line)
        if part:
            key = {("3", "A", gross_id): "a", ("3", "B", "I"): "b", ("4", "B", "I"): "c"}.get(
                tuple(token.upper() for token in part.groups()), "")
            markers.append((i, key, part.end()))
        elif _NET.search(line):
            markers.append((i, "d", _NET.search(line).start()))
        elif re.match(r"ITC (?:Available|Not Available)\s*-", line, re.I):
            # Unlabelled starts are boundaries too. The printed D marker can be
            # on the following description line, after the numeric columns.
            markers.append((i, "", 0))

    result = {}
    for index, (start, row, offset) in enumerate(markers):
        if not row or (section == "4a1" and row != "a"):
            continue
        page = lines[start][0]
        count = 2 if section == "4a1" else 4
        candidates = [(page, lines[start][1][offset:])]
        if row == "d" and index and markers[index - 1] == (start - 1, "", 0):
            previous = markers[index - 1][0]
            if re.match(r"ITC Available\s*-", lines[previous][1], re.I):
                candidates.append(lines[previous])
        cells = None
        for candidate_page, text in candidates:
            if section == "4a1":
                cells = _amounts(text, 4, candidate_page)
                if cells is None and (printed := _amounts(text, 2, candidate_page)):
                    na = Cell(CellState.NOT_APPLICABLE, page=candidate_page)
                    cells = (printed[0], na, na, printed[1])
            else:
                cells = _amounts(text, count, candidate_page)
            if cells is not None:
                break
        key = section if section == "4a1" else f"{section}_{row}"
        unreadable = (Cell(CellState.UNREADABLE, page=page),) * 4
        result[key] = cells if cells is not None and key not in result else unreadable
    return result


def parse_sysgen_pages(pages: Iterable[str], *, issues: tuple[str, ...] = ()) -> SysGenFacts:
    from .gstr3bpdf import metadata_from_text

    rows = dict.fromkeys(ROW_KEYS, (Cell(CellState.MISSING),) * 4)
    sections: dict[str, list[tuple[int, str]]] = {}
    section = ""
    text = []
    for page, content in enumerate(pages, 1):
        text.append(content)
        for line in map(str.strip, content.splitlines()):
            if not line:
                continue
            header = _SECTION.search(line)
            if header:
                section = "4" + "".join(header.groups()).lower() if header.group(1) else ""
            elif section in {"4a1", "4a3", "4a4", "4a5"}:
                sections.setdefault(section, []).append((page, line))
    full_text = "\n".join(text)
    header = text[0] if text else ""
    metadata = metadata_from_text(header)
    if _SYS_GEN.search(header) or (sections and re.search(r"GSTR[-\s]*3B", header, re.I)):
        kind = "sysgen"
        for section, lines in sections.items():
            rows.update(_section_rows(section, lines))
    else:
        kind = "filed_3b" if re.search(r"(?im)^\s*(?:form\s+)?GSTR[-\s]*3B\s*$", header) else (
            "other" if full_text.strip() else "unknown"
        )
    return SysGenFacts(kind, metadata.gstin, metadata.period, metadata.trade_name, metadata.arn, rows, issues)


def extract_pdf_pages(snapshot: SourceSnapshot, cancelled: Callable[[], bool] = lambda: False) -> tuple[list[str], tuple[str, ...]]:
    import pdfplumber

    if not snapshot.content.startswith(b"%PDF-") or b"%%EOF" not in snapshot.content[-1024:]:
        raise ValueError("The PDF source is invalid or incomplete.")
    pages = []
    issues = []
    with pdfplumber.open(BytesIO(snapshot.content)) as pdf:
        for page in pdf.pages:
            if cancelled():
                raise CancelledError()
            try:
                pages.append(page.extract_text(**TEXT_SETTINGS) or "")
            except Exception:
                pages.append("")
                issues.append(f"Page {page.page_number} could not be read.")
            finally:
                page.close()
            if len(pages) == 1 and not _SYS_GEN.search(pages[0]) and _OTHER_HEADER.search(pages[0]):
                break
    if cancelled():
        raise CancelledError()
    return pages, tuple(issues)


def extract_sysgen(snapshot: SourceSnapshot, cancelled: Callable[[], bool] = lambda: False) -> SysGenFacts:
    pages, issues = extract_pdf_pages(snapshot, cancelled)
    return parse_sysgen_pages(pages, issues=issues)
