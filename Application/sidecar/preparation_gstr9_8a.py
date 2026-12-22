"""Table 8A parts for the Annual Package working paper: choose, snapshot and add.

Preference: the Table 8A this package downloaded, else the single saved file, else the parts the user
chooses when several saved files exist. Saved files are listed without parsing; each offered file is
hashed when offered and copied (re-hashed) into a private folder, and only those copies are read.
"""
from __future__ import annotations

import asyncio
import hashlib
from dataclasses import dataclass
from pathlib import Path

from Application.business_workflows.private_destinations import checked_destination
from Application.path_layout import table8a_dir
from Application.processing.source_files.read_files import MAX_SOURCE_BYTES
from Application.sidecar.preparation_files import identity
from Application.sidecar.upload_limits import GSTR9_8A_PARTS

FY = "2025-26"
PROMPT_KIND = "gstr9_8a_parts"
SUFFIXES = {".xlsx", ".zip"}


@dataclass(frozen=True)
class Candidate:
    id: str
    path: Path
    identity: tuple[int, str]
    label: str
    modified: int = 0


class Table8ANotUsed(ValueError):
    """A note explaining why the working paper was published without Table 8A."""


def saved_candidates(job: dict, fy: str = FY) -> tuple[list[Candidate], int]:
    """Newest saved parts within the part and byte limits, and how many were left out."""
    try:
        folder = checked_destination(job["client_root"], table8a_dir(job["root"], job["gstin_folder"], fy))
    except (ValueError, OSError):
        return [], 0
    if not folder.is_dir():
        return [], 0
    listed = []
    for path in folder.iterdir():
        try:
            if (path.suffix.lower() not in SUFFIXES or path.name.startswith("~$")
                    or path.is_symlink() or not path.is_file()):
                continue
            path = checked_destination(job["client_root"], path)
            stat = path.stat()
        except (ValueError, OSError):
            continue
        listed.append((stat.st_mtime_ns, stat.st_size, path))
    listed.sort(key=lambda item: item[0], reverse=True)
    offered, total = [], 0
    for modified, size, path in listed:
        if len(offered) == GSTR9_8A_PARTS:
            break
        if total + size > MAX_SOURCE_BYTES:
            continue  # too large together with newer files; older, smaller files may still fit
        try:
            offered.append(Candidate(f"p{len(offered) + 1}", path, identity(path), path.name, modified))
        except OSError:
            continue  # locked or unreadable; it is counted as not listed
        total += size
    return offered, len(listed) - len(offered)


async def choose(job: dict, prompt, *, excluded: frozenset[Path] = frozenset()) -> list[Candidate]:
    """The parts to use; an empty list means continue without Table 8A."""
    downloaded = job["rows"].get("portal:table8a", {})
    if downloaded.get("status") == "ready" and downloaded.get("sources") and not excluded:
        return [Candidate(f"d{index}", Path(path), tuple(expected), Path(path).name)
                for index, (path, expected) in enumerate(downloaded["sources"], 1)]
    if "client_root" not in job:
        return []
    candidates, omitted = await asyncio.to_thread(saved_candidates, job)
    candidates = [item for item in candidates if item.path not in excluded]
    if len(candidates) <= 1:
        if omitted:
            job["gstr9_8a_note"] = (f"{omitted} saved Table 8A file(s) were not considered because they are "
                                    "unreadable, too large or beyond the ten newest.")
        return candidates
    message = "Several saved Table 8A files were found. Choose the parts of one Table 8A, or continue without it."
    if omitted:
        message += f" {omitted} older file(s) are not listed."
    action = await prompt(job, {
        "kind": PROMPT_KIND, "message": message, "available_actions": ["use_selected", "skip"],
        "files": [{"id": item.id, "name": item.label, "size": item.identity[0], "modified_ns": item.modified}
                  for item in candidates],
    })
    if action != "use_selected":
        return []
    chosen = set(job.pop("gstr9_8a_selected", ()))
    return [item for item in candidates if item.id in chosen]


def validate_selection(prompt: dict, action: str, selected: list[str]) -> list[str]:
    """Selected IDs must be a non-empty subset of the offered IDs, and only for 'use_selected'."""
    if prompt.get("kind") != PROMPT_KIND:
        if selected:
            raise ValueError("This question does not take a file selection.")
        return []
    offered = {item["id"] for item in prompt.get("files", [])}
    if action == "use_selected" and (not selected or len(set(selected)) != len(selected) or not set(selected) <= offered):
        raise ValueError("Choose one or more of the listed Table 8A files.")
    if action != "use_selected" and selected:
        raise ValueError("Continue without Table 8A takes no file selection.")
    return list(selected)


def snapshot(job: dict, chosen: list[Candidate], folder: Path) -> list[tuple[Path, tuple[int, str]]]:
    """Copy each chosen file once, verifying the bytes are the ones offered; only copies are read later."""
    copies, remaining = [], MAX_SOURCE_BYTES
    for index, item in enumerate(chosen, 1):
        source = checked_destination(job["client_root"], item.path)
        target = folder / f"table8a-{index}{source.suffix.lower()}"
        digest, size = hashlib.sha256(), 0
        with source.open("rb") as stream, target.open("xb") as out:
            while chunk := stream.read(1024 * 1024):
                size += len(chunk)
                remaining -= len(chunk)
                if remaining < 0:
                    raise Table8ANotUsed("Table 8A not added: the selected files exceed the 500 MB limit.")
                digest.update(chunk)
                out.write(chunk)
        if (size, digest.hexdigest()) != tuple(item.identity):
            raise Table8ANotUsed("Table 8A not added: a Table 8A file changed after it was selected. Retry the package.")
        copies.append((target, (size, digest.hexdigest())))
    return copies


def add(paper: Path, draft_pdf: Path, gstin: str, job: dict, chosen: list[Candidate], folder: Path):
    """Add the 8A sheets to the staged paper; returns (outcome, input sources) or raises Table8ANotUsed."""
    from Application.processing.exporters.returns.gstr9_table8a import (
        Table8AOverlapError, Table8AWorkbookError, add_table8a, check_part_coherence,
    )
    from Application.processing.reco.annual_8a_2b.adapter import EightAIdentityError, load_8a_parts
    from Application.processing.reco.annual_8a_2b.draft_8a import pdf_created
    try:
        copies = snapshot(job, chosen, folder)
    except OSError:
        raise Table8ANotUsed("Table 8A not added: a Table 8A file could not be read.") from None
    try:
        parts = load_8a_parts([path for path, _ in copies], expected_gstin=gstin, fy=FY,
                              labels=[item.label for item in chosen])
        check_part_coherence(parts)
        outcome = add_table8a(paper, parts, draft_label=draft_pdf.name, draft_created=pdf_created(draft_pdf))
    except EightAIdentityError:
        raise Table8ANotUsed("Table 8A not added: the Table 8A file belongs to another GSTIN or financial year.") from None
    except Table8AWorkbookError:
        raise Table8ANotUsed("Table 8A not added: the 8A sheets could not be added to the working paper.") from None
    except (Table8AOverlapError, ValueError) as exc:
        raise Table8ANotUsed(f"Table 8A not added: {exc}") from None
    return outcome, [(item.path, tuple(item.identity)) for item in chosen]


OUTCOME_NOTES = {
    "match": "Table 8A matches the draft GSTR-9 PDF.",
    "mismatch": "Table 8A differs from the draft GSTR-9 PDF; see the 8A Check sheet.",
    "pdf_incomplete": "Table 8A added; the draft PDF's Table 8A is incomplete, so it was not matched.",
    "unavailable": "Table 8A added; the file has no Actual 8A ITC columns, so it was not matched.",
}
