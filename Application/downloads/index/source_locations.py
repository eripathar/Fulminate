"""Supported permanent GST originals; accounting registers are not catalog inputs."""
from __future__ import annotations

from pathlib import Path
import re

from .file_locations import client_folder
from Application.business_rules.period_rules import period_to_fy

RETURN_TYPES = {"GSTR1", "GSTR2A", "GSTR2B", "GSTR3B", "GSTR2X", "EWB", "EINV"}
LEDGER_TYPES = {"ECL", "ECRL", "ECRR"}
_FY = re.compile(r"^\d{4}-\d{2}$")


def source_location(path: Path, download_root: Path) -> tuple[str, str, str] | None:
    root = Path(download_root).resolve()
    try:
        parts = Path(path).absolute().relative_to(root).parts
    except ValueError:
        raise ValueError("The source file is outside Downloads.") from None
    if len(parts) < 4:
        return None
    client = client_folder(root, parts[0])
    if not Path(path).resolve().is_relative_to(client):
        raise ValueError("The source file is outside the selected client.")
    tail = parts[1:]
    if len(tail) == 6 and tail[:2] == ("Imports", "Outward_Reco"):
        kind, month, extra = tail[3].upper(), tail[4], ()
        if kind not in {"EWB", "EINV", "GSTR1"} or not re.fullmatch(r"(0[1-9]|1[0-2])20\d{2}", month):
            return None
        fy, valid = period_to_fy(month), True
    elif tail[0] == "Raw_Returns" and len(tail) >= 4:
        fy, kind, extra = tail[1], tail[2].upper(), tail[3:-1]
        valid = kind in RETURN_TYPES and (
            not extra or (kind == "GSTR2B" and extra[0].lower() == "raw")
            or kind in {"EWB", "EINV"}
        )
    elif tail[0] == "Ledgers" and len(tail) == 4:
        kind, fy, extra = tail[1].upper(), tail[2], ()
        valid = kind in LEDGER_TYPES and Path(path).suffix.lower() == ".csv"
    else:
        fy, kind, extra = tail[0], tail[1].upper(), tail[2:-1]
        valid = kind in RETURN_TYPES | LEDGER_TYPES and (
            not extra or (kind == "GSTR2B" and extra[0].lower() == "raw")
            or kind in {"EWB", "EINV"}
        )
    if not valid or not _FY.fullmatch(fy):
        return None
    blocked = {"archive", "archives", "archived", "database", "consos", "recos", "exports", "staging"}
    if any(part.lower() in blocked or part.startswith(".") for part in extra):
        return None
    return parts[0], fy, kind


def source_folders(download_root: Path, folder: str, fy: str, kind: str) -> tuple[Path, ...]:
    client = client_folder(download_root, folder)
    if not _FY.fullmatch(fy):
        raise ValueError("Choose a valid financial year.")
    kind = str(kind).upper()
    if kind not in RETURN_TYPES | LEDGER_TYPES:
        raise ValueError("Choose a supported GST source type.")
    if kind in LEDGER_TYPES:
        spelling = "ECrL" if kind == "ECRL" else kind
        paths = (client / "Ledgers" / spelling / fy, client / fy / spelling)
    else:
        paths = (client / "Raw_Returns" / fy / kind, client / fy / kind)
    # Only dated GST import sessions for this source kind and FY; never books.
    if kind in {"EWB", "EINV", "GSTR1"}:
        import_root = client / "Imports" / "Outward_Reco"
        if import_root.is_dir():
            imported = []
            for session in import_root.iterdir():
                directory = session / kind.lower()
                if directory.is_dir():
                    for month in directory.iterdir():
                        if month.is_dir() and re.fullmatch(r"(0[1-9]|1[0-2])20\d{2}", month.name) and period_to_fy(month.name) == fy:
                            imported.append(month)
            paths += tuple(imported)
    for path in paths:
        if not path.resolve().is_relative_to(client):
            raise ValueError("A source folder is outside the selected client.")
    return paths


def import_period(path: Path, download_root: Path) -> str:
    parts = Path(path).absolute().relative_to(Path(download_root).resolve()).parts
    if len(parts) == 7 and parts[1:3] == ("Imports", "Outward_Reco"):
        return parts[-2]
    return ""


def monthly_import_fys(download_root: Path, folder: str) -> set[str]:
    """Find FY choices from supported monthly GST imports, never accounting books."""
    client = client_folder(download_root, folder)
    directory = client / "Imports" / "Outward_Reco"
    fys = set()
    if not directory.is_dir() or not directory.resolve().is_relative_to(client):
        return fys
    for session in directory.iterdir():
        for kind in ("gstr1", "ewb", "einv"):
            source = session / kind
            if not source.is_dir() or not source.resolve().is_relative_to(client):
                continue
            for month in source.iterdir():
                if month.is_dir() and month.resolve().is_relative_to(client) and re.fullmatch(r"(0[1-9]|1[0-2])20\d{2}", month.name):
                    fys.add(period_to_fy(month.name))
    return fys
