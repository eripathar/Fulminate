from __future__ import annotations

from pathlib import Path
from typing import Iterable, Optional

from Application.business_records.ledger_records import LedgerLaunchRecord
from Application.business_rules.period_rules import period_to_fy
from Application.processing.clients.folders import extract_gstin_from_folder
from Application.processing.ingestion.discovery import detect_gstin_folders


def build_ledger_launch_record(ledger_kind: str) -> LedgerLaunchRecord:
    normalized = str(ledger_kind or "").strip().lower()
    if normalized not in {"ecl", "ecrl", "ecrr"}:
        raise ValueError(f"Unsupported ledger launch kind: {ledger_kind}")
    return LedgerLaunchRecord(ledger_kind=normalized)


def resolve_gstin_folder(
    download_dir: Path,
    current_gstin: Optional[str],
    current_folder: Optional[str],
) -> tuple[Optional[str], Optional[str]]:
    gstin = current_gstin
    folder = current_folder
    if folder:
        return gstin, folder

    folders = detect_gstin_folders(download_dir)
    if gstin and folders:
        target_gstin = str(gstin).strip().upper()
        matched = next((item for item in folders if extract_gstin_from_folder(item) == target_gstin), None)
        if matched:
            return gstin, matched

    if len(folders) == 1:
        only = folders[0]
        return extract_gstin_from_folder(only), only

    return gstin, folder


def derive_default_ledger_fys(selected_periods: Iterable[str]) -> tuple[str, ...]:
    fy_set = set()
    for period in selected_periods or []:
        period_value = str(period or "").strip()
        if not period_value:
            continue
        try:
            fy_set.add(period_to_fy(period_value))
        except Exception:
            continue
    return tuple(sorted(fy_set, reverse=True))


def build_ledger_modal_launch_record(
    *,
    ledger_kind: str,
    download_dir: Path,
    current_gstin: Optional[str],
    current_folder: Optional[str],
    selected_periods: Iterable[str],
) -> LedgerLaunchRecord:
    base = build_ledger_launch_record(ledger_kind)
    gstin, folder = resolve_gstin_folder(download_dir, current_gstin, current_folder)
    if not folder:
        raise ValueError("No GSTIN folder detected. Login and download files first.")
    return LedgerLaunchRecord(
        ledger_kind=base.ledger_kind,
        download_dir=str(download_dir),
        gstin=str(gstin or "").strip(),
        gstin_folder=str(folder or "").strip(),
        default_selected_fys=derive_default_ledger_fys(selected_periods),
    )
