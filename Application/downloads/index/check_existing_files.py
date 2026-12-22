"""Check selected return folders directly before an import or overwrite."""
from __future__ import annotations

from pathlib import Path

from Application.business_rules.period_rules import period_to_fy
from .file_locations import client_folder
from .read_file_details import parse_availability_path


def existing_files_for_period(download_root: Path, folder: str, period: str, column_key: str) -> list[Path]:
    client = client_folder(download_root, folder)
    fy = period_to_fy(period)
    return_type = column_key.split("_")[0]
    return_type = {"ECRL": "ECrL"}.get(return_type, return_type)
    locations = (client / "Raw_Returns" / fy / return_type,
                 client / fy / return_type,
                 client / "Ledgers" / return_type / fy)
    found = []
    for location in locations:
        if not location.resolve().is_relative_to(client):
            raise ValueError("A return folder is outside the selected client.")
        if not location.exists():
            continue
        for path in location.iterdir():
            if path.is_file():
                details = parse_availability_path(path, download_root)
                if details and details.period == period and details.column_key == column_key:
                    found.append(path.resolve())
    return sorted(set(found))
