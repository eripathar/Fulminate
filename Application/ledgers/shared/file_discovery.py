from __future__ import annotations

import re
from datetime import date, datetime
from pathlib import Path
from typing import Dict, List, Optional, Tuple

from Application.processing.ingestion.periods import get_fy_periods, period_to_fy


def parse_ledger_date_range(filename: str, prefix: str) -> Optional[Tuple[date, date]]:
    stem = Path(str(filename or "")).stem
    match = re.fullmatch(
        rf"{re.escape(str(prefix or '').strip())}_(\d{{2}}[A-Za-z]{{3}}\d{{4}})_(\d{{2}}[A-Za-z]{{3}}\d{{4}})",
        stem,
    )
    if not match:
        return None
    try:
        start = datetime.strptime(match.group(1), "%d%b%Y").date()
        end = datetime.strptime(match.group(2), "%d%b%Y").date()
    except ValueError:
        return None
    return start, end


def period_from_ledger_filename(filename: str, prefix: str) -> Optional[str]:
    parsed = parse_ledger_date_range(filename, prefix)
    if not parsed:
        return None
    start, end = parsed
    if start.year != end.year or start.month != end.month:
        return None
    return f"{start.month:02d}{start.year}"


def ledger_file_sort_key(filepath: Path, prefix: str) -> Tuple[date, str]:
    parsed = parse_ledger_date_range(filepath.name, prefix)
    if not parsed:
        return date.min, filepath.name
    return parsed[0], filepath.name


def monthly_ledger_csv_files(folder: Path, prefix: str) -> List[Path]:
    ledger_folder = Path(folder)
    files = sorted(ledger_folder.glob(f"{prefix}_*.csv"), key=lambda path: ledger_file_sort_key(path, prefix))
    monthly: List[Path] = []
    for path in files:
        parsed = parse_ledger_date_range(path.name, prefix)
        if not parsed:
            continue
        start, end = parsed
        if start.year == end.year and start.month == end.month:
            monthly.append(path)
    return monthly


def latest_monthly_ledger_end_date(folder: Path, prefix: str) -> Optional[date]:
    latest: Optional[date] = None
    for path in monthly_ledger_csv_files(folder, prefix):
        parsed = parse_ledger_date_range(path.name, prefix)
        if not parsed:
            continue
        _, end = parsed
        if latest is None or end > latest:
            latest = end
    return latest


def monthly_ledger_coverage_labels(folder: Path, prefix: str) -> Dict[str, bool]:
    ledger_folder = Path(folder)
    monthly_files = monthly_ledger_csv_files(ledger_folder, prefix)
    if not monthly_files:
        return {}

    periods = {
        period
        for path in monthly_files
        for period in [period_from_ledger_filename(path.name, prefix)]
        if period
    }
    if not periods:
        return {}

    fy = _detect_fy(ledger_folder, min(periods))
    labels: Dict[str, bool] = {}
    for period in get_fy_periods(fy):
        parsed = datetime.strptime(period, "%m%Y").date()
        labels[parsed.strftime("%b %Y")] = period in periods
    return labels


def _detect_fy(folder: Path, sample_period: str) -> str:
    parent = str(Path(folder).name)
    if re.fullmatch(r"\d{4}-\d{2}", parent):
        return parent
    return period_to_fy(sample_period)
