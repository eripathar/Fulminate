from __future__ import annotations

import calendar
import csv
import hashlib
import io
import json
import re
from datetime import date, datetime
from dataclasses import replace
from pathlib import Path
from typing import Any

from Application.modules.registry import has_module
from Application.path_layout import ledger_fy_dir
from Application.processing.ingestion.gstr2b_files import describe_gstr2b_json_set
from Application.processing.ingestion.periods import period_to_fy
from Application.processing.parsers import (
    extract_gstr1_pdf_text,
    extract_gstr3b_metadata_from_file,
    extract_meta,
    parse_gstr3b_file,
)
from Application.processing.reco.common.gstr1_files import validate_gstr1_file
from Application.processing.parsers.sysgen_preparation import PREPARATION
from Application.processing.parsers.sysgen_record import SourceSnapshot

from .manual_return_review_items import (
    build_return_item,
    finalize_item,
    group_invalid_item,
    return_destination,
    sha256_file,
)
from .manual_return_review_models import ReturnImportItem


LEDGER_LABELS = {"ECL": "ECL CSV", "ECrL": "ECrL CSV", "ECRR": "ECRR CSV"}


def review_single_file(
    *,
    path: Path,
    base_dir: Path,
    gstin_folder: str,
    expected_gstin: str,
    missing: dict[str, set[str]],
) -> list[ReturnImportItem]:
    suffix = path.suffix.lower()
    if suffix == ".zip":
        meta = validate_gstr1_file(path)
        return [build_return_item(
            path=path,
            base_dir=base_dir,
            gstin_folder=gstin_folder,
            expected_gstin=expected_gstin,
            label="GSTR1 ZIP",
            return_type="GSTR1",
            file_format="zip",
            gstin=str(meta.gstin or ""),
            period=str(meta.period or ""),
            missing=missing,
        )]
    if suffix == ".json":
        try:
            meta = validate_gstr1_file(path)
            if str(meta.gstin or "").strip() and str(meta.period or "").strip():
                return [build_return_item(
                    path=path,
                    base_dir=base_dir,
                    gstin_folder=gstin_folder,
                    expected_gstin=expected_gstin,
                    label="GSTR1 ZIP",
                    return_type="GSTR1",
                    file_format="json",
                    gstin=str(meta.gstin or ""),
                    period=str(meta.period or ""),
                    missing=missing,
                )]
        except Exception:
            pass
        return [_review_non_2b_json(
            path=path,
            base_dir=base_dir,
            gstin_folder=gstin_folder,
            expected_gstin=expected_gstin,
            missing=missing,
        )]
    if suffix == ".pdf":
        return [_review_pdf(
            path=path,
            base_dir=base_dir,
            gstin_folder=gstin_folder,
            expected_gstin=expected_gstin,
            missing=missing,
        )]
    if suffix == ".csv":
        return _review_ledger(
            path=path,
            base_dir=base_dir,
            gstin_folder=gstin_folder,
            expected_gstin=expected_gstin,
            missing=missing,
        )
    raise ValueError("Unsupported file type")


def review_gstr2b_groups(
    *,
    entries: list[dict[str, Any]],
    base_dir: Path,
    gstin_folder: str,
    expected_gstin: str,
    missing: dict[str, set[str]],
) -> list[ReturnImportItem]:
    grouped: dict[tuple[str, str], list[dict[str, Any]]] = {}
    for entry in entries:
        key = (
            str(entry.get("gstin") or "").strip().upper(),
            str(entry.get("period") or "").strip(),
        )
        grouped.setdefault(key, []).append(entry)

    items: list[ReturnImportItem] = []
    for (gstin, period), group in grouped.items():
        full_entries = [entry for entry in group if entry.get("classification") == "full" and not entry.get("is_split_name")]
        split_entries = [entry for entry in group if entry not in full_entries]
        candidate_groups = [[entry] for entry in full_entries]
        if split_entries:
            candidate_groups.append(split_entries)

        for candidate in candidate_groups:
            paths = [Path(entry["path"]) for entry in candidate]
            description = describe_gstr2b_json_set(candidate, expected_period=period)
            if not description.get("complete"):
                reason = str(description.get("reason") or "incomplete").replace("_", " ")
                expected = description.get("expected_detail_count")
                found = description.get("detail_count")
                if expected is not None and found is not None:
                    reason = f"{reason}: {found} of {expected} detail parts found"
                items.append(group_invalid_item(paths, "GSTR2B JSON", gstin, period, reason))
                continue

            ordered = sorted(
                zip(paths, candidate),
                key=lambda pair: (
                    0 if pair[1].get("classification") == "full" else 1 if pair[1].get("classification") == "summary" else 2,
                    int(pair[1].get("split_part_no") or pair[1].get("declared_filenum") or 0),
                    pair[0].name.lower(),
                ),
            )
            ordered_paths = [path for path, _entry in ordered]
            fingerprint = hashlib.sha256(
                "|".join(f"{index}:{sha256_file(path)}" for index, path in enumerate(ordered_paths)).encode("utf-8")
            ).hexdigest()
            destination = return_destination(
                base_dir=base_dir,
                gstin_folder=gstin_folder,
                return_type="GSTR2B",
                period=period,
                file_format="json",
                gstin=gstin,
            )
            items.append(finalize_item(
                source_names=[path.name for path in ordered_paths],
                source_paths=[str(path) for path in ordered_paths],
                source_sha256=fingerprint if len(ordered_paths) > 1 else sha256_file(ordered_paths[0]),
                label="GSTR2B JSON",
                return_type="GSTR2B",
                file_format="json",
                gstin=gstin,
                period=period,
                destination=destination,
                expected_gstin=expected_gstin,
                missing=missing,
            ))
    return items


def _review_non_2b_json(
    *,
    path: Path,
    base_dir: Path,
    gstin_folder: str,
    expected_gstin: str,
    missing: dict[str, set[str]],
) -> ReturnImportItem:
    try:
        meta = parse_gstr3b_file(path)
        gstin, period = str(meta.gstin or ""), str(meta.period_code or "")
        if not gstin or not period:
            legacy = extract_gstr3b_metadata_from_file(path)
            gstin, period = str(legacy.gstin or ""), str(legacy.period or "")
    except Exception as exc:
        raise ValueError(f"JSON is not a supported GST return: {exc}") from exc
    return build_return_item(
        path=path,
        base_dir=base_dir,
        gstin_folder=gstin_folder,
        expected_gstin=expected_gstin,
        label="GSTR3B JSON",
        return_type="GSTR3B",
        file_format="json",
        gstin=gstin,
        period=period,
        missing=missing,
    )


def _review_pdf(
    *,
    path: Path,
    base_dir: Path,
    gstin_folder: str,
    expected_gstin: str,
    missing: dict[str, set[str]],
) -> ReturnImportItem:
    snapshot = SourceSnapshot.read(path)
    facts = PREPARATION.prepare(path, snapshot, action="import_review")
    if facts.kind == "sysgen":
        item = build_return_item(
            path=path, base_dir=base_dir, gstin_folder=gstin_folder, expected_gstin=expected_gstin,
            label="GSTR3B SysGen PDF", return_type="GSTR3B", file_format="sysgen_pdf",
            gstin=facts.gstin, period=facts.period, missing=missing, source_hash=snapshot.sha256,
        )
        return replace(item, sysgen_facts=facts)
    gstr1_error = ""
    try:
        meta = extract_meta(path)
        gstin = str(meta.get("gstin") or "").strip().upper()
        period = _gstr1_pdf_period(meta)
        text = extract_gstr1_pdf_text(path)
        if gstin and period and re.search(r"(?im)^\s*FORM GSTR-1\s*$", text[:200]):
            return build_return_item(
                path=path,
                base_dir=base_dir,
                gstin_folder=gstin_folder,
                expected_gstin=expected_gstin,
                label="GSTR1 PDF",
                return_type="GSTR1",
                file_format="pdf",
                gstin=gstin,
                period=period,
                missing=missing,
            )
    except Exception as exc:
        gstr1_error = str(exc)

    try:
        if facts.kind != "filed_3b":
            raise ValueError("GSTR-3B marker was not found in PDF content")
        return build_return_item(
            path=path,
            base_dir=base_dir,
            gstin_folder=gstin_folder,
            expected_gstin=expected_gstin,
            label="GSTR3B PDF",
            return_type="GSTR3B",
            file_format="pdf",
            gstin=facts.gstin,
            period=facts.period,
            missing=missing,
        )
    except Exception as exc:
        detail = str(exc) or gstr1_error or "metadata not found"
        raise ValueError(f"PDF is not a supported GST return: {detail}") from exc


def _review_ledger(
    *,
    path: Path,
    base_dir: Path,
    gstin_folder: str,
    expected_gstin: str,
    missing: dict[str, set[str]],
) -> list[ReturnImportItem]:
    if not has_module("ledgers"):
        raise ValueError("Ledgers module is not installed. CSV ledger review is unavailable.")

    from Application.ledgers.cashledger.ecl_consolidator import parse_ecl_csv
    from Application.ledgers.creditledger.ecrl_consolidator import parse_ecrl_csv
    from Application.ledgers.reversalreclaim.ecrr_consolidator import parse_ecrr_csv
    from Application.ledgers.shared.date_ranges import build_ledger_filename

    text = path.read_text(encoding="utf-8", errors="replace")
    head = "\n".join(text.splitlines()[:12]).lower()
    if "electronic cash ledger" in head:
        return_type, parser = "ECL", parse_ecl_csv
    elif "electronic credit reversal" in head or "re-claimed statement" in head:
        return_type, parser = "ECRR", parse_ecrr_csv
    elif "electronic credit ledger" in head:
        return_type, parser = "ECrL", parse_ecrl_csv
    else:
        raise ValueError("CSV content is not a supported ledger export")

    metadata, _frame = parser(path)
    metadata = {**_ledger_header_metadata(text), **metadata}
    gstin = str(metadata.get("gstin") or "").strip().upper()
    start = _parse_ledger_date(metadata.get("from"))
    end = _parse_ledger_date(metadata.get("to"))
    if not start or not end:
        raise ValueError("Ledger CSV does not contain a valid From/To date range")
    if start > end:
        raise ValueError("Ledger CSV From date must be on or before the To date")
    if (start.year, start.month) != (end.year, end.month):
        raise ValueError("This ledger CSV covers more than one month. Import one ledger CSV per month.")

    period = f"{start.month:02d}{start.year}"
    destination = ledger_fy_dir(base_dir, gstin_folder, return_type, period_to_fy(period)) / build_ledger_filename(
        return_type, start, end,
    )
    from .manual_return_review_items import sha256_file

    return [finalize_item(
        source_names=[path.name],
        source_paths=[str(path)],
        source_sha256=sha256_file(path),
        label=LEDGER_LABELS[return_type],
        return_type=return_type,
        file_format="csv",
        gstin=gstin,
        period=period,
        destination=destination,
        expected_gstin=expected_gstin,
        missing=missing,
    )]


def _gstr1_pdf_period(meta: dict[str, Any]) -> str:
    month_name = str(meta.get("tax_period") or "").strip()
    fy = str(meta.get("financial_year") or "").strip()
    month = next((index for index in range(1, 13) if calendar.month_name[index].lower() == month_name.lower()), 0)
    match = re.fullmatch(r"(20\d{2})-(?:\d{2}|20\d{2})", fy)
    if not month or not match:
        return ""
    fy_start = int(match.group(1))
    year = fy_start if month >= 4 else fy_start + 1
    return f"{month:02d}{year}"


def _period_from_pdf_text(text: str) -> str:
    match = re.search(r"Return\s+Period\s*:?\s*(0[1-9]|1[0-2])/?(20\d{2})", text, re.IGNORECASE)
    if match:
        return f"{match.group(1)}{match.group(2)}"
    month_match = re.search(
        r"Return\s+Period\s*:?\s*(" + "|".join(calendar.month_name[1:]) + r")\s+(20\d{2})",
        text,
        re.IGNORECASE,
    )
    if not month_match:
        return ""
    month = next(index for index in range(1, 13) if calendar.month_name[index].lower() == month_match.group(1).lower())
    return f"{month:02d}{month_match.group(2)}"


def _parse_ledger_date(value: Any) -> date | None:
    token = str(value or "").strip()
    for fmt in ("%d/%m/%Y", "%d-%m-%Y", "%d %b %Y", "%d-%b-%Y"):
        try:
            return datetime.strptime(token, fmt).date()
        except ValueError:
            continue
    return None


def _ledger_header_metadata(text: str) -> dict[str, str]:
    metadata: dict[str, str] = {}
    aliases = {
        "gstin": "gstin",
        "name(legal)": "legal_name",
        "legal name": "legal_name",
        "from": "from",
        "to": "to",
    }
    for line in text.splitlines()[:12]:
        try:
            cells = next(csv.reader(io.StringIO(line)))
        except Exception:
            cells = line.split(",")
        normalized = [str(cell or "").strip().strip('"').lower() for cell in cells]
        for index, token in enumerate(normalized[:-1]):
            key = aliases.get(token)
            value = str(cells[index + 1] or "").strip().strip('"')
            if key and value:
                metadata[key] = value
    return metadata
