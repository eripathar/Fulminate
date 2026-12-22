"""Resolve package inputs through existing index, validators and Conso finders."""
from pathlib import Path
from zipfile import BadZipFile

from Application.business_rules.period_rules import get_fy_periods
from Application.downloads.availability_catalog import DOWNLOAD_MATRIX_COLUMNS_BY_KEY
from Application.downloads.index.file_locations import availability_db_path
from Application.downloads.index.find_files import read_client_snapshot
from Application.sidecar.preparation_catalog import PACKAGE_FY
from Application.tool_runtime.artifact_validation import existing_artifact_is_valid


def source_snapshot(root: Path, folder: str) -> dict:
    snapshot = read_client_snapshot(availability_db_path(root, folder), root, folder)
    cells = {}
    for row in snapshot.rows:
        if row[3] != PACKAGE_FY or row[10] != "available":
            continue
        cells.setdefault((row[4], row[5]), []).append(row)
    return cells


def valid_paths(root: Path, folder: str, period: str, key: str, snapshot: dict) -> list[Path]:
    rows = snapshot.get((period, key), [])
    paths = list(dict.fromkeys(Path(row[0]) for row in rows))
    if key == "GSTR2B_json" and not all(row[18] for row in rows):
        return []
    if not paths:
        return []
    from Application.processing.source_files.validate_files import validate_source_file
    from Application.business_workflows.private_destinations import checked_destination
    try:
        for path in paths:
            checked_destination(root / folder, path)
        if key == 'GSTR1_zip':
            from Application.processing.clients.folders import extract_gstin_from_folder
            from Application.processing.source_files.gstr1_sets import preferred_set, load_set
            paths = preferred_set(paths)
            gstin = extract_gstin_from_folder(folder)
            if not paths or not gstin:
                return []
            load_set(paths, gstin=gstin, period=period)
        elif key in {"ECL", "ECRL", "ECRR"}:
            from Application.ledgers.shared.file_discovery import period_from_ledger_filename
            if any(period_from_ledger_filename(path.name, "ECrL" if key == "ECRL" else key) != period for path in paths):
                return []
        elif not existing_artifact_is_valid(key.lower(), period, map(str, paths), client_root=root / folder):
            return []
        for path in paths:
            validate_source_file(path, key.split("_")[0], folder=folder, period=period,
                                 sysgen_lookup_only=key == "GSTR3B_sysgen_pdf")
    except (ValueError, OSError, BadZipFile):
        return []
    return paths


def required_cells(selection, root: Path, folder: str) -> set[tuple[str, str]]:
    from Application.sidecar.conso_route_support import find_missing_export_periods, find_missing_validation_periods
    from Application.processing.exporters.returns.shared import find_pdf_files
    periods = get_fy_periods(PACKAGE_FY)
    required = {(period, key.split(":", 1)[1]) for key in selection.outputs if key.startswith("raw:") for period in periods}
    labels = {"GSTR1 ZIP": "GSTR1_zip", "GSTR2B JSON": "GSTR2B_json", "GSTR3B JSON": "GSTR3B_json",
              "GSTR3B SysGen PDF": "GSTR3B_sysgen_pdf"}
    for kind, validate in selection.conso_validation.items():
        missing = (find_missing_validation_periods(download_dir=root, gstin_folder=folder, periods=periods)
                   if kind == "GSTR2B" and validate else
                   find_missing_export_periods(download_dir=root, gstin_folder=folder, periods=periods, return_types=[kind]))
        required.update((period, labels[label]) for label, values in missing.items() for period in values)
        if validate and kind in {"GSTR1", "GSTR3B"}:
            from Application.processing.conso.sysgen_preflight import preflight_sysgen
            pdfs = find_pdf_files(root, folder, periods, "GSTR1") if kind == "GSTR1" else preflight_sysgen(root, folder, periods)
            required.update((period, "GSTR1_pdf" if kind == "GSTR1" else "GSTR3B_sysgen_pdf") for period in periods if period not in pdfs)
    return required


def missing_cells(selection, root: Path, folder: str) -> list[tuple[str, str]]:
    snapshot = source_snapshot(root, folder)
    order = {key: index for index, key in enumerate(DOWNLOAD_MATRIX_COLUMNS_BY_KEY)}
    periods = get_fy_periods(PACKAGE_FY)
    return sorted((item for item in required_cells(selection, root, folder)
                   if not valid_paths(root, folder, *item, snapshot)), key=lambda item: (periods.index(item[0]), order[item[1]]))


def missing_labels(cells: list[tuple[str, str]]) -> dict[str, list[str]]:
    labels = {}
    for period, key in cells:
        column = DOWNLOAD_MATRIX_COLUMNS_BY_KEY[key]
        label = column.group_label + " " + column.label
        labels.setdefault(label, []).append(period)
    return labels
