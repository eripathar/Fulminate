"""Table 8A parts for the standalone GSTR-9 workbook: native-path checks, private staging and the 8A step."""
from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable

from starlette.datastructures import UploadFile

from Application.processing.source_files.read_files import MAX_SOURCE_BYTES
from Application.storage_paths import check_no_links

EIGHT_A_SUFFIXES = {".xlsx", ".zip"}


class Table8AInputError(ValueError):
    """A plain-language reason the selected Table 8A parts cannot be used."""


@dataclass
class EightASource:
    label: str
    upload: UploadFile | None = None
    path: str = ""


@dataclass
class EightAInput:
    sources: list[EightASource] = field(default_factory=list)


def check_8a_paths(paths: list[str]) -> int:
    """Count and size every native part before any byte is read; return the bytes they use."""
    total = 0
    for raw in paths:
        source = Path(raw)
        check_no_links(source)
        if not source.is_absolute() or source.suffix.lower() not in EIGHT_A_SUFFIXES or not source.is_file():
            raise Table8AInputError("Select Table 8A Excel (.xlsx) or ZIP files.")
        total += source.stat().st_size
    if total > MAX_SOURCE_BYTES:
        raise Table8AInputError("The selected Table 8A files exceed the 500 MB limit.")
    return total


def stage_8a(sources: list[EightASource], folder: Path) -> list[Path]:
    """Copy each part into the private folder, never past the shared byte limit."""
    staged, remaining = [], MAX_SOURCE_BYTES
    for index, source in enumerate(sources, 1):
        # The suffix comes from the full, already-checked name; the display label may be truncated.
        suffix = Path(source.upload.filename or "" if source.upload else source.path).suffix.lower()
        if suffix not in EIGHT_A_SUFFIXES:
            raise Table8AInputError("Select Table 8A Excel (.xlsx) or ZIP files.")
        target = folder / f"table8a-{index}{suffix}"
        if not source.upload:
            check_no_links(Path(source.path))
        before = remaining
        with (source.upload.file if source.upload else Path(source.path).open("rb")) as stream, target.open("xb") as out:
            if source.upload:
                stream.seek(0)
            while chunk := stream.read(1024 * 1024):
                remaining -= len(chunk)
                if remaining < 0:
                    raise Table8AInputError("The selected Table 8A files exceed the 500 MB limit.")
                out.write(chunk)
        if remaining == before:
            raise Table8AInputError(f"{source.label} is empty (0 bytes). Download it again from the portal, or remove it.")
        staged.append(target)
    return staged


def add_8a(paper: Path, draft_path: Path, draft_label: str, sources: list[EightASource], folder: Path, *,
           reco_for: Callable[[object], object | None] | None = None) -> tuple[dict, list[dict], object | None]:
    """Add the 8A sheets; return the response, the 8A rows (which the 2B step reads) and the 8A vs 2B reco.

    ``reco_for`` builds that reco from the loaded 8A workbook (None when it cannot); its annotations then
    fill the Match Status columns of 8A Conso."""
    from Application.processing.exporters.returns.gstr9_table8a import (
        Table8AOverlapError, Table8AWorkbookError, add_table8a, check_part_coherence,
    )
    from Application.processing.exporters.returns.gstr9_working_paper import parse_document
    from Application.processing.reco.annual_8a_2b.adapter import UNVERIFIED_NOTE_SIGN, EightAIdentityError, load_8a_parts
    from Application.processing.reco.annual_8a_2b.draft_8a import pdf_created
    gstin = parse_document(draft_path, "draft", "2025-26")["metadata"].get("gstin") or ""
    paths = stage_8a(sources, folder)
    try:
        parts = load_8a_parts(paths, expected_gstin=gstin, fy="2025-26", labels=[source.label for source in sources],
                              allow_unverified_note_sign=True)
        check_part_coherence(parts)
    except EightAIdentityError:
        raise Table8AInputError("The Table 8A file belongs to a different GSTIN or financial year than the GSTR-9 PDFs.") from None
    except (Table8AOverlapError, ValueError) as exc:
        raise Table8AInputError(str(exc)) from None
    reco = None
    if reco_for is not None and not any(row.get(UNVERIFIED_NOTE_SIGN) for row in parts.workbook.rows):
        reco = reco_for(parts.workbook)
    try:
        outcome = add_table8a(paper, parts, draft_label=draft_label, draft_created=pdf_created(draft_path),
                              annotations=reco.annotations if reco is not None else None)
        return outcome.as_response(), list(parts.workbook.rows), reco
    except Table8AWorkbookError:
        raise Table8AInputError("The Table 8A sheets could not be added. Try again without Table 8A.") from None
