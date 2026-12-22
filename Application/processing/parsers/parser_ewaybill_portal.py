"""Parser for monthly E-Way Bill portal reports saved as HTML-disguised XLS files."""

from __future__ import annotations

import io
from Application.processing.source_files.read_files import ArchiveSafetyError, read_source_bytes, validate_archive
import math
import zipfile
from pathlib import Path
from html.parser import HTMLParser
from typing import Iterable

import pandas as pd


REQUIRED_COLUMNS = {
    "EWB Date",
    "Supply Type",
    "Doc.No",
    "Doc.Date",
    "Doc.Type",
    "From GSTIN",
    "TO GSTIN",
    "status",
    "Assessable Value",
    "Total Invoice Value",
}

NUMERIC_COLUMNS = (
    "No of Items",
    "Assessable Value",
    "SGST Value",
    "CGST Value",
    "IGST Value",
    "CESS Value",
    "CESS Non.Advol Value",
    "Other Value",
    "Total Invoice Value",
)


def parse_ewaybill_portal(source: Path | str | Iterable[Path | str]) -> list[dict[str, object]]:
    """Parse one file, a direct-files-only folder, or an explicit file collection."""
    paths = _resolve_paths(source)
    rows: list[dict[str, object]] = []
    failures: list[str] = []
    for path in paths:
        try:
            rows.extend(parse_ewaybill_portal_file(path))
        except ArchiveSafetyError:
            raise
        except ValueError as exc:
            failures.append(f"{path.name}: {exc}")
    if not rows:
        detail = "; ".join(failures[:5])
        raise ValueError(f"No valid E-Way Bill portal rows found{': ' + detail if detail else ''}")
    return rows


SUPPORTED_PORTAL_SUFFIXES = {".csv", ".xls", ".xlsx"}


def parse_ewaybill_portal_file(path: Path | str) -> list[dict[str, object]]:
    """Parse one HTML-disguised .xls/.xlsx/.csv portal report, or a single-report .zip."""
    file_path = Path(path)
    if not file_path.is_file():
        raise ValueError("File was not found")
    suffix = file_path.suffix.lower()
    source_file = file_path.name
    if suffix == ".zip":
        source_file, inner_suffix, raw = _read_single_report_from_zip(file_path)
        frames = _read_frames(raw, inner_suffix=inner_suffix)
    elif suffix in SUPPORTED_PORTAL_SUFFIXES:
        frames = _read_frames(read_source_bytes(file_path), inner_suffix=suffix)
    else:
        raise ValueError(f"Unsupported file type: {suffix or '(none)'}")

    frame = _find_report_frame(frames)
    if frame is None:
        raise ValueError("Required E-Way Bill report columns were not found")
    normalized = _normalize_frame(frame, source_file=source_file)
    return normalized.to_dict("records")


def _resolve_paths(source: Path | str | Iterable[Path | str]) -> list[Path]:
    if isinstance(source, (str, Path)):
        path = Path(source)
        if path.is_dir():
            return sorted(
                child
                for child in path.iterdir()
                if child.is_file() and child.suffix.lower() in {*SUPPORTED_PORTAL_SUFFIXES, ".zip"}
            )
        return [path]
    return sorted(Path(item) for item in source)


def _read_single_report_from_zip(path: Path) -> tuple[str, str, bytes]:
    raw = read_source_bytes(path)
    validate_archive(raw)
    try:
        with zipfile.ZipFile(io.BytesIO(raw)) as archive:
            report_names = [
                info.filename
                for info in archive.infolist()
                if not info.is_dir() and Path(info.filename).suffix.lower() in SUPPORTED_PORTAL_SUFFIXES
            ]
            if len(report_names) != 1:
                raise ValueError(
                    f"Expected exactly one E-Way Bill report inside ZIP; found {len(report_names)}"
                )
            report_name = report_names[0]
            return Path(report_name).name, Path(report_name).suffix.lower(), archive.read(report_name)
    except zipfile.BadZipFile as exc:
        raise ValueError("Could not read ZIP file") from exc


def _read_frames(raw: bytes, *, inner_suffix: str) -> list[pd.DataFrame]:
    if raw.startswith(b"PK") or zipfile.is_zipfile(io.BytesIO(raw)):
        from Application.processing.source_files.read_files import validate_archive
        validate_archive(raw)
    if inner_suffix == ".csv":
        return [pd.read_csv(io.BytesIO(raw))]
    if inner_suffix in {".xls", ".xlsx"}:
        if _looks_like_html(raw):
            return _read_html_tables(raw)
        try:
            excel_buffer = io.BytesIO(raw)
            excel = pd.ExcelFile(excel_buffer)
            return [pd.read_excel(excel, sheet_name=name) for name in excel.sheet_names]
        except Exception as exc:
            raise ValueError(f"Could not read Excel workbook: {exc}") from exc
    raise ValueError(f"Unsupported file type: {inner_suffix or '(none)'}")


def _looks_like_html(raw: bytes) -> bool:
    sample = raw.lstrip()[:1024].lower()
    return sample.startswith((b"<", b"\xef\xbb\xbf<")) and any(
        marker in sample for marker in (b"<table", b"<style", b"<html", b"<div")
    )


def _read_html_tables(raw: bytes) -> list[pd.DataFrame]:
    """Read HTML tables without requiring lxml."""
    class _TableParser(HTMLParser):
        def __init__(self) -> None:
            super().__init__()
            self.frames: list[pd.DataFrame] = []
            self._in_table = False
            self._in_row = False
            self._in_cell = False
            self._current_rows: list[list[str]] = []
            self._current_row: list[str] = []
            self._cell_parts: list[str] = []

        def handle_starttag(self, tag: str, attrs):
            if tag == "table":
                self._in_table = True
                self._current_rows = []
            elif self._in_table and tag == "tr":
                self._in_row = True
                self._current_row = []
            elif self._in_row and tag in {"td", "th"}:
                self._in_cell = True
                self._cell_parts = []

        def handle_endtag(self, tag: str):
            if tag in {"td", "th"} and self._in_cell:
                self._in_cell = False
                self._current_row.append("".join(self._cell_parts).strip())
            elif tag == "tr" and self._in_row:
                self._in_row = False
                if self._current_row:
                    self._current_rows.append(self._current_row)
            elif tag == "table" and self._in_table:
                self._in_table = False
                if self._current_rows:
                    width = max(len(row) for row in self._current_rows)
                    normalized = [row + [""] * (width - len(row)) for row in self._current_rows]
                    self.frames.append(pd.DataFrame(normalized))

        def handle_data(self, data: str):
            if self._in_cell:
                self._cell_parts.append(data)

    parser = _TableParser()
    try:
        parser.feed(raw.decode("utf-8", errors="ignore"))
    except Exception as exc:
        raise ValueError(f"Could not parse HTML: {exc}") from exc

    frames = parser.frames

    if not frames:
        raise ValueError("No HTML tables found")
    return frames


def _find_report_frame(frames: list[pd.DataFrame]) -> pd.DataFrame | None:
    for frame in frames:
        candidate = frame.copy()
        candidate.columns = [str(column).strip() for column in candidate.columns]
        if REQUIRED_COLUMNS.issubset(set(candidate.columns)):
            return candidate
        for row_index in range(min(12, len(candidate.index))):
            values = [str(value).strip() for value in candidate.iloc[row_index].tolist()]
            if REQUIRED_COLUMNS.issubset(set(values)):
                sliced = candidate.iloc[row_index + 1 :].copy()
                sliced.columns = values
                return sliced.reset_index(drop=True)
    return None


def _normalize_frame(frame: pd.DataFrame, *, source_file: str) -> pd.DataFrame:
    working = frame.copy()
    working.columns = [str(column).strip() for column in working.columns]
    working = working.dropna(how="all").reset_index(drop=True)
    for column in working.columns:
        if column in NUMERIC_COLUMNS:
            working[column] = working[column].apply(_number)
        else:
            working[column] = working[column].apply(_text)
    if "Doc.Type" in working.columns:
        working["Doc.Type"] = working["Doc.Type"].apply(_normalize_doc_type)
    working["Doc.Date Parsed"] = pd.to_datetime(working["Doc.Date"], dayfirst=True, errors="coerce").dt.date
    working["EWB Date Parsed"] = pd.to_datetime(working["EWB Date"], dayfirst=True, errors="coerce")
    working["Valid Till Date Parsed"] = pd.to_datetime(
        working.get("Valid Till Date", pd.Series(index=working.index, dtype=object)),
        dayfirst=True,
        errors="coerce",
    )
    working["Source File"] = source_file
    working["Source Row"] = range(2, len(working.index) + 2)
    return working


def _text(value: object) -> str:
    if value is None:
        return ""
    try:
        if isinstance(value, float) and math.isnan(value):
            return ""
    except Exception:
        pass
    return str(value).strip()


def _number(value: object) -> float:
    text = _text(value).replace(",", "")
    try:
        return round(float(text), 2) if text else 0.0
    except (TypeError, ValueError):
        return 0.0


def _normalize_doc_type(value: object) -> str:
    text = _text(value)
    if text.casefold() == "invoice":
        return "Tax Invoice"
    return text


__all__ = ["parse_ewaybill_portal", "parse_ewaybill_portal_file"]
