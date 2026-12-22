from __future__ import annotations

from pathlib import Path


RAW_RETURNS_DIR = "Raw_Returns"
LEDGERS_DIR = "Ledgers"
LEDGER_ECL_DIR = "ECL"
LEDGER_ECRL_DIR = "ECrL"
CONSOS_DIR = "Consos"
RECOS_DIR = "Recos"
IMPORTS_DIR = "Imports"
REFUNDS_DIR = "Refunds"
NOTICES_DIR = "Notices"
METADATA_DIR = "metadata"
OTHERS_DIR = "Others"
PROFILE_DIR = "Profile"
CLIENT_PROFILE_FILE = "client_profile.v1.json"
CLIENT_PROFILE_HISTORY_FILE = "client_profile.history.v1.jsonl"
CLIENT_PHOTO_FILE = "client_photo.jpg"
CLIENT_PROFILE_CONTACT_PHOTOS_DIR = "contact_photos"
CLIENT_PROFILE_CONTACT_PHOTO_MAP_FILE = "contact_photos.v1.json"
# Manually entered communication contact; never written by portal profile sync.
CONTACT_PERSON_FILE = "contact_person.v1.json"


def client_dir(base_dir: Path, gstin_folder: str) -> Path:
    from Application.storage_paths import checked_path
    return checked_path(Path(base_dir), str(gstin_folder))


def raw_returns_dir(base_dir: Path, gstin_folder: str) -> Path:
    return client_dir(base_dir, gstin_folder) / RAW_RETURNS_DIR


def raw_returns_fy_dir(base_dir: Path, gstin_folder: str, fy: str) -> Path:
    return raw_returns_dir(base_dir, gstin_folder) / str(fy)


def raw_return_type_dir(base_dir: Path, gstin_folder: str, fy: str, return_type: str) -> Path:
    return raw_returns_fy_dir(base_dir, gstin_folder, fy) / str(return_type)


def table8a_dir(base_dir: Path, gstin_folder: str, fy: str) -> Path:
    return raw_return_type_dir(base_dir, gstin_folder, fy, "GSTR9") / "Table8A"


def ledgers_dir(base_dir: Path, gstin_folder: str) -> Path:
    return client_dir(base_dir, gstin_folder) / LEDGERS_DIR


def ledger_type_dir(base_dir: Path, gstin_folder: str, ledger_type: str) -> Path:
    ledger = str(ledger_type or "").strip()
    if ledger.upper() == "ECL":
        ledger = LEDGER_ECL_DIR
    elif ledger.upper() == "ECRL":
        ledger = LEDGER_ECRL_DIR
    return ledgers_dir(base_dir, gstin_folder) / ledger


def ledger_fy_dir(base_dir: Path, gstin_folder: str, ledger_type: str, fy: str) -> Path:
    return ledger_type_dir(base_dir, gstin_folder, ledger_type) / str(fy)


def consos_dir(base_dir: Path, gstin_folder: str) -> Path:
    return client_dir(base_dir, gstin_folder) / CONSOS_DIR


def recos_dir(base_dir: Path, gstin_folder: str) -> Path:
    return client_dir(base_dir, gstin_folder) / RECOS_DIR


def imports_dir(base_dir: Path, gstin_folder: str) -> Path:
    return client_dir(base_dir, gstin_folder) / IMPORTS_DIR


def refunds_dir(base_dir: Path, gstin_folder: str) -> Path:
    return client_dir(base_dir, gstin_folder) / REFUNDS_DIR


def notices_dir(base_dir: Path, gstin_folder: str) -> Path:
    return client_dir(base_dir, gstin_folder) / NOTICES_DIR


def metadata_dir(base_dir: Path, gstin_folder: str) -> Path:
    return client_dir(base_dir, gstin_folder) / METADATA_DIR


def notices_fy_dir(base_dir: Path, gstin_folder: str, fy: str) -> Path:
    return notices_dir(base_dir, gstin_folder) / str(fy)


def notice_case_dir(base_dir: Path, gstin_folder: str, fy: str, case_id: str) -> Path:
    return notices_fy_dir(base_dir, gstin_folder, fy) / str(case_id)


def notices_manifest_path(base_dir: Path, gstin_folder: str) -> Path:
    return notices_dir(base_dir, gstin_folder) / "notice_manifest.v1.json"


def others_dir(base_dir: Path, gstin_folder: str) -> Path:
    return client_dir(base_dir, gstin_folder) / OTHERS_DIR


def profile_dir(base_dir: Path, gstin_folder: str) -> Path:
    return client_dir(base_dir, gstin_folder) / PROFILE_DIR


def client_profile_path(base_dir: Path, gstin_folder: str) -> Path:
    return profile_dir(base_dir, gstin_folder) / CLIENT_PROFILE_FILE


def client_profile_history_path(base_dir: Path, gstin_folder: str) -> Path:
    return profile_dir(base_dir, gstin_folder) / CLIENT_PROFILE_HISTORY_FILE


def client_photo_path(base_dir: Path, gstin_folder: str) -> Path:
    return profile_dir(base_dir, gstin_folder) / CLIENT_PHOTO_FILE


def client_profile_contact_photos_dir(base_dir: Path, gstin_folder: str) -> Path:
    return profile_dir(base_dir, gstin_folder) / CLIENT_PROFILE_CONTACT_PHOTOS_DIR


def client_profile_contact_photo_map_path(base_dir: Path, gstin_folder: str) -> Path:
    return profile_dir(base_dir, gstin_folder) / CLIENT_PROFILE_CONTACT_PHOTO_MAP_FILE


def contact_person_path(base_dir: Path, gstin_folder: str) -> Path:
    from Application.storage_paths import checked_path
    return checked_path(base_dir, str(gstin_folder), PROFILE_DIR, CONTACT_PERSON_FILE)
