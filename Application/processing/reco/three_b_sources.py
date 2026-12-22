"""Typed source resolution shared by GSTR-3B reconciliation workflows."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from Application.downloads.index.source_locations import source_folders
from Application.path_layout import client_dir
from Application.processing.ingestion.periods import period_to_fy
from Application.processing.exporters.returns.shared import (
    find_gstr2b_json_sets,
    find_json_files,
    find_pdf_files,
)
from Application.processing.ingestion.gstr2b_files import describe_gstr2b_json_set, inspect_gstr2b_json_payload
from Application.processing.source_files.read_files import ArchiveSafetyError, raw_file_run, read_source_set
from Application.processing.source_files.validate_files import validate_source_file



@dataclass(frozen=True)
class ResolvedReturnFile:
    path: Path
    file_format: str
    origin: str


@dataclass(frozen=True)
class ThreeBRecoSources:
    gstr1_lines: dict[str, ResolvedReturnFile]
    gstr1_pdfs: dict[str, ResolvedReturnFile]
    gstr2b_sets: dict[str, list[Path]]
    gstr3b: dict[str, ResolvedReturnFile]
    gstr3b_json_fallback: dict[str, ResolvedReturnFile]


@raw_file_run
def resolve_three_b_reco_sources(
    *,
    base_dir: Path,
    gstin_folder: str,
    periods: list[str],
    gstr1_paths: list[Path] | None = None,
    gstr1_pdf_paths: list[Path] | None = None,
    gstr2b_paths: list[Path] | None = None,
    gstr3b_paths: list[Path] | None = None,
    prefer_sysgen_pdf: bool = False,
    require_filed_pdf: bool = False,
    conso_sysgen_lookup: bool = False,
    conso_filed_pdf_only: bool = False,
) -> ThreeBRecoSources:
    selected = set(periods)
    gstr1_lines = {} if require_filed_pdf else _existing_single(base_dir, gstin_folder, periods, "GSTR1", "json")
    if not require_filed_pdf:
        gstr1_lines.update(_index_gstr1_lines(gstr1_paths or [], selected, gstin_folder))
    gstr1_pdfs = (_existing_unique_pdfs(base_dir, gstin_folder, periods, "GSTR1") if require_filed_pdf
                  else _existing_single(base_dir, gstin_folder, periods, "GSTR1", "pdf"))
    gstr1_pdfs.update(_index_gstr1_pdfs(gstr1_pdf_paths or [], selected, gstin_folder))

    gstr2b_sets = {} if require_filed_pdf else {
        period: [Path(path).resolve() for path in paths]
        for period, paths in find_gstr2b_json_sets(base_dir, gstin_folder, periods, complete_only=True).items()
    }
    manual_two_b = {} if require_filed_pdf else _index_gstr2b(gstr2b_paths or [], selected, gstin_folder)
    gstr2b_sets.update(manual_two_b)

    if conso_filed_pdf_only:
        regular_pdf = {period: ResolvedReturnFile(path, "pdf", "existing") for period, path in
                       find_pdf_files(base_dir, gstin_folder, periods, "GSTR3B", filed_only=True).items()}
    else:
        regular_pdf = {} if require_filed_pdf or conso_sysgen_lookup else _existing_single(base_dir, gstin_folder, periods, "GSTR3B", "pdf")
    if require_filed_pdf or conso_filed_pdf_only:
        sysgen_pdf = {}
    elif conso_sysgen_lookup:
        from Application.processing.conso.sysgen_preflight import preflight_sysgen
        sysgen_pdf = {period: ResolvedReturnFile(record.path, "pdf", "existing")
                      for period, record in preflight_sysgen(base_dir, gstin_folder, periods).items()}
    else:
        sysgen_pdf = _existing_sysgen_pdfs(base_dir, gstin_folder, periods)
    existing_pdf = {**regular_pdf, **sysgen_pdf} if prefer_sysgen_pdf else {**sysgen_pdf, **regular_pdf}
    existing_json = {} if require_filed_pdf else _existing_single(base_dir, gstin_folder, periods, "GSTR3B", "json")
    manual_pdf, manual_json = _index_gstr3b(gstr3b_paths or [], selected, gstin_folder, lookup_only=conso_sysgen_lookup)
    if require_filed_pdf:
        existing_pdf = _existing_unique_pdfs(base_dir, gstin_folder, periods, "GSTR3B")
    gstr3b: dict[str, ResolvedReturnFile] = {}
    for period in periods:
        # PDF is authoritative even when the JSON was imported manually.
        candidate = manual_pdf.get(period) or existing_pdf.get(period)
        if not require_filed_pdf:
            candidate = candidate or manual_json.get(period) or existing_json.get(period)
        if candidate is not None:
            gstr3b[period] = candidate
    json_fallback = {period: manual_json.get(period) or existing_json[period] for period in periods if manual_json.get(period) or period in existing_json}
    return ThreeBRecoSources(gstr1_lines, gstr1_pdfs, gstr2b_sets, gstr3b, json_fallback)


def _existing_unique_pdfs(base_dir: Path, folder: str, periods: list[str], kind: str) -> dict[str, ResolvedReturnFile]:
    """Select a unique PDF per period; do not choose a sysgen or conflict."""
    candidates: dict[str, list] = {}
    client_root = client_dir(base_dir, folder).resolve()
    seen: set[Path] = set()
    for fy in sorted({period_to_fy(p) for p in periods}):
        for directory in source_folders(base_dir, folder, fy, kind):
            for path in sorted(directory.glob("*.pdf")):
                resolved = path.resolve()
                if not resolved.is_relative_to(client_root) or resolved in seen:
                    continue
                seen.add(resolved)
                name = path.name.lower().replace("_", "").replace("-", "")
                if "systemgenerated" in name or "sysgen" in name:
                    continue
                try:
                    record = validate_source_file(resolved, kind, folder=folder)
                except ArchiveSafetyError:
                    raise
                except (ValueError, OSError):
                    continue
                if record.period in periods:
                    candidates.setdefault(record.period, []).append(record)
    selected = {}
    for period, records in candidates.items():
        if len({record.sha256 for record in records}) == 1:
            selected[period] = ResolvedReturnFile(records[0].path.resolve(), "pdf", "existing")
    return selected


def missing_payload(kind: str, periods: list[str], sources: ThreeBRecoSources) -> tuple[list[str], dict[str, list[str]]]:
    missing: dict[str, list[str]] = {}
    if kind == "gstr1_vs_3b":
        missing_gstr1 = [period for period in periods if period not in sources.gstr1_pdfs]
        if missing_gstr1:
            missing["GSTR1 PDF"] = missing_gstr1
    else:
        missing_two_b = [period for period in periods if period not in sources.gstr2b_sets]
        if missing_two_b:
            missing["GSTR2B JSON"] = missing_two_b
    missing_three_b = [period for period in periods if period not in sources.gstr3b
                       or (kind == "gstr1_vs_3b" and sources.gstr3b[period].file_format != "pdf")]
    if missing_three_b:
        missing["GSTR3B PDF"] = missing_three_b
    available = [
        period for period in periods
        if period in sources.gstr3b
        and ((sources.gstr3b[period].file_format == "pdf" and period in sources.gstr1_pdfs)
             if kind == "gstr1_vs_3b" else period in sources.gstr2b_sets)
    ]
    return available, missing


def _existing_single(base_dir: Path, gstin_folder: str, periods: list[str], return_type: str, file_format: str) -> dict[str, ResolvedReturnFile]:
    paths = find_pdf_files(base_dir, gstin_folder, periods, return_type) if file_format == "pdf" else find_json_files(base_dir, gstin_folder, periods, return_type)
    return {period: ResolvedReturnFile(Path(path).resolve(), file_format, "existing") for period, path in paths.items()}


def _existing_sysgen_pdfs(base_dir: Path, gstin_folder: str, periods: list[str]) -> dict[str, ResolvedReturnFile]:
    paths = find_pdf_files(base_dir, gstin_folder, periods, "GSTR3B", sysgen_only=True)
    return {period: ResolvedReturnFile(Path(path).resolve(), "pdf", "existing") for period, path in paths.items()}


def _index_gstr1_lines(paths: list[Path], selected: set[str], folder: str) -> dict[str, ResolvedReturnFile]:
    return _index_single(paths, selected, folder, "GSTR1")


def _index_gstr1_pdfs(paths: list[Path], selected: set[str], folder: str) -> dict[str, ResolvedReturnFile]:
    return _index_single(paths, selected, folder, "GSTR1")


def _index_single(paths: list[Path], selected: set[str], folder: str, kind: str) -> dict[str, ResolvedReturnFile]:
    indexed: dict[str, ResolvedReturnFile] = {}
    for raw in paths:
        path = Path(raw).resolve()
        metadata = validate_source_file(path, kind, folder=folder)
        if metadata.period in selected:
            previous = indexed.get(metadata.period)
            if previous and previous.path != path:
                raise ValueError("More than one source was selected for the same return period. Select one file per period.")
            indexed[metadata.period] = ResolvedReturnFile(path, path.suffix.lower().lstrip("."), "import")
    return indexed


def _index_gstr2b(paths: list[Path], selected: set[str], folder: str) -> dict[str, list[Path]]:
    indexed: dict[str, list[Path]] = {}
    content = read_source_set(paths)
    entries: dict[str, list[dict]] = {}
    for raw in paths:
        path = Path(raw).resolve()
        metadata = validate_source_file(path, "GSTR2B", folder=folder, content=content[path])
        if metadata.period in selected:
            indexed.setdefault(metadata.period, []).append(path)
            entry = inspect_gstr2b_json_payload(metadata.payload, filename=path.name)
            entries.setdefault(metadata.period, []).append(entry)
    for period, group in entries.items():
        if not describe_gstr2b_json_set(group, expected_period=period)["complete"]:
            raise ValueError("The selected GSTR2B files are incomplete or contain conflicting parts. Select a complete return set.")
    return indexed


def _index_gstr3b(paths: list[Path], selected: set[str], folder: str, *, lookup_only: bool = False) -> tuple[dict[str, ResolvedReturnFile], dict[str, ResolvedReturnFile]]:
    pdfs: dict[str, ResolvedReturnFile] = {}
    jsons: dict[str, ResolvedReturnFile] = {}
    for raw in paths:
        path = Path(raw).resolve()
        metadata = validate_source_file(path, "GSTR3B", folder=folder,
                                        sysgen_lookup_only=lookup_only and path.name.startswith("sysgen_"))
        if metadata.period in selected:
            target = pdfs if path.suffix.lower() == ".pdf" else jsons
            if metadata.period in target and target[metadata.period].path != path:
                raise ValueError("More than one GSTR-3B source was selected for the same period. Select one file per period.")
            target[metadata.period] = ResolvedReturnFile(path, path.suffix.lower().lstrip("."), "import")
    return pdfs, jsons


__all__ = ["ResolvedReturnFile", "ThreeBRecoSources", "missing_payload", "resolve_three_b_reco_sources"]
