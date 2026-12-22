from __future__ import annotations

import calendar
import hashlib
import re
from dataclasses import replace
from datetime import datetime
from pathlib import Path
from typing import Any

from Application.path_layout import raw_return_type_dir
from Application.processing.ingestion.periods import period_to_fy

from .manual_return_review_models import ReturnImportItem


def build_return_item(
    *,
    path: Path,
    base_dir: Path,
    gstin_folder: str,
    expected_gstin: str,
    label: str,
    return_type: str,
    file_format: str,
    gstin: str,
    period: str,
    missing: dict[str, set[str]],
    source_hash: str = "",
) -> ReturnImportItem:
    destination = return_destination(
        base_dir=base_dir,
        gstin_folder=gstin_folder,
        return_type=return_type,
        period=period,
        file_format=file_format,
        gstin=gstin,
    )
    return finalize_item(
        source_names=[path.name],
        source_paths=[str(path)],
        source_sha256=source_hash or sha256_file(path),
        label=label,
        return_type=return_type,
        file_format=file_format,
        gstin=gstin,
        period=period,
        destination=destination,
        expected_gstin=expected_gstin,
        missing=missing,
    )


def finalize_item(
    *,
    source_names: list[str],
    source_paths: list[str],
    source_sha256: str,
    label: str,
    return_type: str,
    file_format: str,
    gstin: str,
    period: str,
    destination: Path,
    expected_gstin: str,
    missing: dict[str, set[str]],
    generated_payload: dict[str, Any] | None = None,
) -> ReturnImportItem:
    source_details = []
    for name, raw_path in zip(source_names, source_paths):
        source = Path(raw_path)
        try:
            stat = source.stat()
            source_details.append({"name": name, "size": stat.st_size, "modified": datetime.fromtimestamp(stat.st_mtime).isoformat(timespec="seconds")})
        except OSError:
            source_details.append({"name": name, "size": 0, "modified": ""})
    observed_gstin = str(gstin or "").strip().upper()
    observed_period = str(period or "").strip()
    reason = ""
    selectable = True
    status = "valid"
    if not observed_gstin:
        status, selectable, reason = "invalid", False, "GSTIN metadata is missing from file content"
    elif observed_gstin != expected_gstin:
        status, selectable, reason = "wrong_gstin", False, "File content belongs to another GSTIN"
    elif not re.fullmatch(r"(0[1-9]|1[0-2])20\d{2}", observed_period):
        status, selectable, reason = "invalid", False, "Return period metadata is missing or invalid"

    requested = observed_period in missing.get(label, set())
    conflict_kind = ""
    existing_sha = ""
    if selectable and destination.exists():
        existing_sha = sha256_file(destination)
        if destination.stat().st_size <= 0:
            conflict_kind = "corrupt_existing"
            reason = "Existing destination is empty or corrupt and will be replaced"
        elif existing_sha == source_sha256:
            conflict_kind = "same_sha256"
            selectable = False
            status = "already_imported"
            reason = "Already imported: source and destination have the same SHA-256"
        else:
            conflict_kind = "different_existing"
            reason = "A different file already exists; choose skip or replace"

    item_id = hashlib.sha256(
        "|".join([source_sha256, label, observed_period, str(destination), existing_sha]).encode("utf-8")
    ).hexdigest()
    return ReturnImportItem(
        item_id=item_id,
        source_names=source_names,
        source_details=source_details,
        source_paths=source_paths,
        source_sha256=source_sha256,
        label=label,
        return_type=return_type,
        file_format=file_format,
        gstin=observed_gstin,
        period=observed_period,
        period_label=format_period(observed_period),
        destination_path=str(destination),
        destination_name=destination.name,
        status=status,
        reason=reason,
        requested_missing=requested,
        selectable=selectable,
        selected_by_default=selectable and requested,
        conflict_kind=conflict_kind,
        existing_sha256=existing_sha,
        generated_payload=generated_payload,
    )


def return_destination(
    *,
    base_dir: Path,
    gstin_folder: str,
    return_type: str,
    period: str,
    file_format: str,
    gstin: str = "",
) -> Path:
    normalized_gstin = str(gstin or "").strip().upper()
    if return_type == "GSTR1" and file_format == "pdf":
        name = f"GSTR1_{normalized_gstin}_{period}.pdf"
    elif return_type == "GSTR2B":
        name = f"{period}_GSTR2B_{datetime.now().strftime('%d%m%Y')}.json"
    elif return_type == "GSTR3B" and file_format == "pdf":
        name = f"GSTR3B_{normalized_gstin}_{period}.pdf"
    elif return_type == "GSTR3B" and file_format == "sysgen_pdf":
        name = f"GSTR3B_sysgen_{normalized_gstin}_{period}.pdf"
    else:
        extension = "pdf" if file_format in {"pdf", "sysgen_pdf"} else file_format
        name = f"{period}_{return_type}.{extension}"
    return raw_return_type_dir(base_dir, gstin_folder, period_to_fy(period), return_type) / name


def invalid_item(path: Path, reason: str) -> ReturnImportItem:
    return ReturnImportItem(
        item_id=hashlib.sha256(str(path).encode("utf-8")).hexdigest(),
        source_names=[path.name],
        source_details=[{"name": path.name, "size": path.stat().st_size, "modified": datetime.fromtimestamp(path.stat().st_mtime).isoformat(timespec="seconds")}],
        source_paths=[str(path)],
        source_sha256=sha256_file(path),
        label="Unsupported",
        return_type="",
        file_format=path.suffix.lower().lstrip("."),
        gstin="",
        period="",
        period_label="",
        destination_path="",
        destination_name="",
        status="invalid",
        reason=reason,
        requested_missing=False,
        selectable=False,
        selected_by_default=False,
    )


def group_invalid_item(paths: list[Path], label: str, gstin: str, period: str, reason: str) -> ReturnImportItem:
    combined_sha = hashlib.sha256("|".join(sha256_file(path) for path in paths).encode("utf-8")).hexdigest()
    return ReturnImportItem(
        item_id=combined_sha,
        source_names=[path.name for path in paths],
        source_details=[{"name": path.name, "size": path.stat().st_size, "modified": datetime.fromtimestamp(path.stat().st_mtime).isoformat(timespec="seconds")} for path in paths],
        source_paths=[str(path) for path in paths],
        source_sha256=combined_sha,
        label=label,
        return_type="GSTR2B",
        file_format="json",
        gstin=gstin,
        period=period,
        period_label=format_period(period),
        destination_path="",
        destination_name="",
        status="incomplete",
        reason=reason,
        requested_missing=True,
        selectable=False,
        selected_by_default=False,
    )


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with Path(path).open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def format_period(period: str) -> str:
    token = str(period or "")
    if not re.fullmatch(r"(0[1-9]|1[0-2])20\d{2}", token):
        return token
    return f"{calendar.month_abbr[int(token[:2])]} {token[2:]}"


def item_sort_key(item: ReturnImportItem) -> tuple[int, str, str, str]:
    bucket = 0 if item.requested_missing and item.selectable else 1 if item.selectable else 2
    return (bucket, item.label.lower(), item.period, ",".join(item.source_names).lower())


def attach_existing_paths(item: ReturnImportItem, paths: list[str]) -> ReturnImportItem:
    existing = [Path(path) for path in paths if Path(path).exists()]
    if not item.selectable or not existing:
        return item
    hashes = [(path, sha256_file(path)) for path in existing]
    if item.return_type == "GSTR2B":
        from Application.processing.ingestion.gstr2b_files import inspect_gstr2b_json_file

        split: list[tuple[Path, dict]] = []
        for path in existing:
            try:
                info = inspect_gstr2b_json_file(path)
            except Exception:
                continue
            if info.get("classification") in {"summary", "detail"} or info.get("is_split_name"):
                split.append((path, info))
        if split:
            split.sort(key=lambda pair: (
                1 if pair[1].get("classification") == "summary" else 2,
                int(pair[1].get("split_part_no") or pair[1].get("declared_filenum") or 0),
                pair[0].name.lower(),
            ))
            digest = hashlib.sha256(
                "|".join(f"{index}:{sha256_file(path)}" for index, (path, _info) in enumerate(split)).encode("utf-8")
            ).hexdigest()
            hashes.append((split[0][0], digest))
    reviewed_id = hashlib.sha256(
        f"{item.item_id}|{'|'.join(sorted(digest for _path, digest in hashes))}".encode("utf-8")
    ).hexdigest()
    same = next(((path, digest) for path, digest in hashes if digest == item.source_sha256), None)
    if same:
        return replace(
            item,
            item_id=reviewed_id,
            status="already_imported",
            selectable=False,
            selected_by_default=False,
            conflict_kind="same_sha256",
            existing_sha256=same[1],
            existing_paths=[str(path) for path in existing],
            reason="Already imported: an existing file has the same SHA-256",
        )
    corrupt = all(path.stat().st_size <= 0 for path in existing)
    return replace(
        item,
        item_id=reviewed_id,
        conflict_kind="corrupt_existing" if corrupt else "different_existing",
        existing_sha256=hashes[0][1],
        existing_paths=[str(path) for path in existing],
        reason=(
            "Existing return data is empty or corrupt and will be replaced"
            if corrupt
            else "Different return data already exists; choose skip or replace"
        ),
    )
