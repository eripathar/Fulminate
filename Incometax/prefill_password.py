from __future__ import annotations

import json
import re
from datetime import datetime
from pathlib import Path

from Application.utilities.pdf_passwords import PdfPasswordInput, remove_pdf_passwords

PAN_REGEX = re.compile(r"^[A-Za-z]{5}[0-9]{4}[A-Za-z]$")

DATE_FORMATS = [
    "%Y-%m-%d",
    "%d-%m-%Y",
    "%d/%m/%Y",
    "%Y/%m/%d",
    "%d-%b-%Y",
    "%d %b %Y",
    "%m/%d/%Y",
]

PAN_KEY_CANDIDATES = ["pan", "PAN", "panNo", "panNumber"]
DOB_KEY_CANDIDATES = ["dob", "DOB", "DateOFFormOrIncorp", "dateOfBirth", "DOB1"]

PRIORITY_PATHS_PAN = [["personalInfo", "pan"], ["personalInfo", "orgFirmInfo", "PAN"]]
PRIORITY_PATHS_DOB = [["personalInfo", "dob"], ["personalInfo", "orgFirmInfo", "DateOFFormOrIncorp"]]


def extract_prefill_password(json_path: str | Path) -> str:
    path = Path(json_path)
    with path.open("r", encoding="utf-8") as handle:
        data = json.load(handle)
    pan = _extract_pan(data)
    dob = _extract_dob(data)
    if not pan or not dob:
        raise ValueError("Could not extract PAN and DOB from prefill JSON.")
    return f"{pan.lower()}{dob}"


def extract_prefill_dob(json_path: str | Path) -> str:
    path = Path(json_path)
    with path.open("r", encoding="utf-8") as handle:
        data = json.load(handle)
    dob = _extract_dob(data)
    if not dob:
        raise ValueError("Could not extract DOB from prefill JSON.")
    return dob


def decrypt_pdf_file(pdf_path: str | Path, password: str) -> None:
    path = Path(pdf_path)
    result = remove_pdf_passwords(
        [PdfPasswordInput(selection_id=path.name, source_path=path)],
        password,
        output_dir=None,
        replace_originals=True,
    ).results[0]
    if result.status == "failed":
        raise ValueError(f"Could not decrypt PDF: {path.name}")


def decrypt_ais_tis_folder(folder: str | Path, password: str) -> list[Path]:
    folder_path = Path(folder)
    updated: list[Path] = []
    for pdf_path in sorted(folder_path.glob("*.pdf")):
        decrypt_pdf_file(pdf_path, password)
        updated.append(pdf_path)
    return updated


def extract_password_protected_zip(zip_path: str | Path, password: str, output_folder: str | Path | None = None) -> list[Path]:
    import zipfile

    archive_path = Path(zip_path)
    target_folder = Path(output_folder) if output_folder is not None else archive_path.parent
    target_folder.mkdir(parents=True, exist_ok=True)

    extracted: list[Path] = []
    with zipfile.ZipFile(archive_path, "r") as zf:
        members = [info for info in zf.infolist() if not info.is_dir()]
        for info in members:
            out_path = target_folder / info.filename
            out_path.parent.mkdir(parents=True, exist_ok=True)
            with zf.open(info, pwd=password.encode("utf-8")) as source, out_path.open("wb") as target:
                target.write(source.read())
            extracted.append(out_path)
    return extracted


def _extract_pan(data):
    for path in PRIORITY_PATHS_PAN:
        val = _get_by_path(data, path)
        if _is_valid_pan(val):
            return val.strip().upper()
    for _, val in _find_all_matches(data, PAN_KEY_CANDIDATES):
        if _is_valid_pan(val):
            return val.strip().upper()
    text = json.dumps(data)
    match = re.search(r"\b[A-Z]{5}[0-9]{4}[A-Z]\b", text)
    return match.group(0) if match else None


def _extract_dob(data):
    for path in PRIORITY_PATHS_DOB:
        val = _get_by_path(data, path)
        result = _normalize_date_to_ddmmyyyy(val)
        if result:
            return result
    for _, val in _find_all_matches(data, DOB_KEY_CANDIDATES):
        result = _normalize_date_to_ddmmyyyy(val)
        if result:
            return result
    return None


def _get_by_path(data, path):
    cur = data
    for key in path:
        if isinstance(cur, dict) and key in cur:
            cur = cur[key]
        else:
            return None
    return cur


def _is_valid_pan(value):
    return isinstance(value, str) and bool(PAN_REGEX.match(value.strip()))


def _normalize_date_to_ddmmyyyy(value):
    if value is None:
        return None
    s = str(value).strip()
    if not s:
        return None
    for fmt in DATE_FORMATS:
        try:
            dt = datetime.strptime(s, fmt)
            return dt.strftime("%d%m%Y")
        except ValueError:
            continue
    digits = re.sub(r"\D", "", s)
    if len(digits) == 8:
        if digits[:4].startswith(("18", "19", "20")):
            yyyy, mm, dd = digits[0:4], digits[4:6], digits[6:8]
        else:
            dd, mm, yyyy = digits[0:2], digits[2:4], digits[4:8]
        try:
            datetime(int(yyyy), int(mm), int(dd))
            return f"{dd}{mm}{yyyy}"
        except ValueError:
            return None
    return None


def _find_all_matches(data, key_candidates, path=None, results=None):
    if results is None:
        results = []
    if path is None:
        path = []
    if isinstance(data, dict):
        for k, v in data.items():
            new_path = path + [k]
            if k in key_candidates and v not in (None, ""):
                results.append((new_path, v))
            _find_all_matches(v, key_candidates, new_path, results)
    elif isinstance(data, list):
        for i, item in enumerate(data):
            _find_all_matches(item, key_candidates, path + [i], results)
    return results
