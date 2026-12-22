"""Recognize outward GST originals and identify files needing a user's choice."""
from collections import defaultdict
import io
from pathlib import Path
import tempfile
import zipfile

import pandas as pd

from .read_files import ArchiveSafetyError, extract_source_tar, read_source_bytes

MIN_RECOGNIZED_HEADERS = 2


def _recognized_table(content: bytes, name: str, kind: str) -> set[str]:
    from Application.processing.parsers import parser_ewb as ewb, parser_einvoice as einv
    aliases = einv._EINV_ALIAS_TO_CANONICAL if kind == "EINV" else ewb.ALIAS_TO_CANONICAL
    sheets = einv._EINV_SHEET_MAP if kind == "EINV" else ewb._SHEET_SECTION_MAP
    skip = einv._skip_meta_rows if kind == "EINV" else ewb._skip_header_rows

    def recognized(frame):
        headers = {str(column).lower().strip() for column in skip(frame).columns}
        return len(headers & aliases.keys()) >= MIN_RECOGNIZED_HEADERS

    from .read_files import validate_archive
    if content.startswith(b"PK") or zipfile.is_zipfile(io.BytesIO(content)):
        validate_archive(content)
    suffix = Path(name).suffix.lower()
    if suffix == ".csv" and kind == "EWB":
        if not ewb._infer_section_from_filename(name):
            return set()
        for encoding in ("utf-8-sig", "cp1252", "latin-1"):
            try:
                frame = pd.read_csv(io.BytesIO(content), encoding=encoding, dtype=str, keep_default_na=False, nrows=12)
                return {ewb._infer_section_from_filename(name)} if recognized(frame) else set()
            except UnicodeDecodeError:
                continue
    elif suffix in {".xlsx", ".xls"}:
        sections = set()
        with pd.ExcelFile(io.BytesIO(content)) as workbook:
            for sheet in workbook.sheet_names:
                if sheet.lower().strip() in sheets:
                    frame = pd.read_excel(workbook, sheet_name=sheet, dtype=str, keep_default_na=False, nrows=12)
                    if recognized(frame):
                        sections.add(sheets[sheet.lower().strip()])
        return sections
    return set()


def validate_outward_file(path: Path, kind: str) -> list[dict]:
    """Require a recognized format, even when its valid table contains no rows."""
    from Application.processing.parsers.parser_einvoice import parse_einv
    from Application.processing.parsers.parser_ewaybill_portal import parse_ewaybill_portal_file
    from Application.processing.parsers.parser_ewb import parse_ewb
    if kind == "EWB":
        try:
            return parse_ewaybill_portal_file(path)
        except ArchiveSafetyError:
            raise
        except (ValueError, KeyError, OSError):
            pass
    rows = parse_einv(path) if kind == "EINV" else parse_ewb(path)
    content = read_source_bytes(path)
    if path.name.lower().endswith((".tar", ".tar.gz", ".tar.bz2", ".tgz")):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory).resolve()
            extract_source_tar(path, root)
            for member in sorted(root.rglob("*")):
                if member.is_file() and member.suffix.lower() in {".csv", ".xlsx", ".xls"}:
                    try:
                        if _recognized_table(member.read_bytes(), member.name, kind):
                            return rows
                    except ArchiveSafetyError:
                        raise
                    except (ValueError, OSError):
                        continue
    elif _recognized_table(content, path.name, kind):
        return rows
    raise ValueError("The file has no recognized GST report sheet or column headers.")


def overlapping_files(paths: list[Path], kind: str, periods: dict[Path, str] | None = None) -> list[dict]:
    """Different months/sections remain distinct; timestamps never choose versions."""
    from Application.processing.reco.shared import parse_any_date
    from Application.processing.ingestion.periods import extract_period_from_name
    groups = defaultdict(set)
    periods = periods or {}
    for path in paths:
        path = Path(path).resolve()
        rows = validate_outward_file(path, kind)
        coverage = set()
        declared = periods.get(path) or extract_period_from_name(path.name) or ""
        for row in rows:
            date = parse_any_date(row.get("document_date") or row.get("Doc.Date"))
            month = declared or (date.strftime("%m%Y") if date else "")
            section = str(row.get("section") or "REPORT").upper()
            coverage.add((month, section))
        if not coverage:
            sections = _recognized_table(read_source_bytes(path), path.name, kind) or {"REPORT"}
            coverage.update((declared, section) for section in sections)
        for month, section in coverage:
            groups[(month, section)].add(str(path))
    return [{"period": month, "section": section, "paths": sorted(files)}
            for (month, section), files in sorted(groups.items()) if len(files) > 1]


def require_outward_file_choice(paths: tuple[Path, ...], kind: str, periods: dict[Path, str]) -> None:
    if overlapping_files(list(paths), kind, periods):
        raise ValueError(f"Several {kind} files cover the same month and section. Select the file(s) to use; both originals remain available.")
