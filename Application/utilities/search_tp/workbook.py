from __future__ import annotations
from Application.excel_metadata import company_name, save_export

import re
import threading
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import datetime
from itertools import count
from pathlib import Path

from openpyxl import Workbook
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter

from .portal import PORTAL_INVALID_GSTIN_NOTE, PORTAL_INVALID_GSTIN_TEXT, SearchTpRecord
from .recovery_models import RecoveryAudit

MASTER_HEADERS = [
    "S.No.",
    "GSTIN/UIN",
    "Legal Name of Business",
    "Trade Name",
    "Effective Date of Registration",
    "Constitution of Business",
    "GSTIN / UIN Status",
    "Taxpayer Type",
    "Administrative Office (Center)",
    "Other Office (State)",
    "Principal Place of Business Complete",
    "Add_1",
    "Add_2",
    "Add_3",
    "Add_4",
    "Add_5",
    "Add_6",
    "Add_7",
    "Add_8",
    "Add_9",
    "Add_10",
    "Add_11",
    "Aadhaar Authenticated?",
    "Aadhaar Auth Date",
    "e-KYC Verified?",
    "Annual Aggregate Turnover",
    "Annual Aggregate Turnover FY",
    "Gross Total Income",
    "Gross Total Income FY",
    "% of Tax Payment in Cash",
    "Nature Of Core Business Activity",
    "Nature of Business Activities",
]

FILING_HEADERS = ["S.No.", "GSTIN/UIN", "Return Type", "Financial Year", "Tax Period", "Date of Filing", "Status"]
_OUTPUT_PATH_LOCK = threading.Lock()
_RESERVED_OUTPUT_PATHS: set[Path] = set()


@contextmanager
def reserve_search_tp_output_path(download_root: Path) -> Iterator[Path]:
    output_dir = Path(download_root).absolute() / "SearchTP"
    output_dir.mkdir(parents=True, exist_ok=True)
    date_tag = datetime.now().strftime("%d-%m-%Y")
    # The sidecar owns this storage root. The lock coordinates its sync and async searches.
    with _OUTPUT_PATH_LOCK:
        for sequence in count(1):
            output_path = output_dir / f"SearchTP Taxpayer Master {date_tag} {sequence:03d}.xlsx"
            if (output_path not in _RESERVED_OUTPUT_PATHS
                    and not output_path.exists() and not (output_dir / output_path.stem).exists()):
                _RESERVED_OUTPUT_PATHS.add(output_path)
                break
    try:
        yield output_path
    finally:
        with _OUTPUT_PATH_LOCK:
            _RESERVED_OUTPUT_PATHS.remove(output_path)


def write_search_tp_workbook(
    records: list[SearchTpRecord],
    output_path: Path,
    *,
    recovery_audits: list[RecoveryAudit] | None = None,
) -> Path:
    wb = Workbook()
    ws = wb.active
    ws.title = "1_Taxpayer_Master"

    _write_headers(ws, MASTER_HEADERS)
    successful_records = [record for record in records if _has_taxpayer_data(record)]
    failed_records = [record for record in records if not _has_taxpayer_data(record)]
    hsn_records = [record for record in successful_records if record.hsn_rows]
    filing_records = [record for record in successful_records if record.filing_rows]
    frequency_records = [record for record in successful_records if record.frequency_rows]
    liability_records = [record for record in successful_records if (record.raw or {}).get("liability_rows")]
    ewb_records = [record for record in successful_records if (record.raw or {}).get("ewb_rows")]
    director_records = [record for record in successful_records if (record.raw or {}).get("Name of the Proprietor / Director(s) / Promoter(s)")]
    place_records = [record for record in successful_records if _additional_place_rows(record)]
    recovery_audits = list(recovery_audits or [])
    error_rows = bool(failed_records) or any(audit.error and not audit.accepted for audit in recovery_audits)

    hsn = wb.create_sheet("2_HSN_SAC_Details") if hsn_records else None
    filing = wb.create_sheet("3_Filing_Details") if filing_records else None
    frequency = wb.create_sheet("4_Filing_Frequency") if frequency_records else None
    liability = wb.create_sheet("5_Liability_Percentage") if liability_records else None
    ewb = wb.create_sheet("6_EWB_History") if ewb_records else None
    directors = wb.create_sheet("7_Directors_Promoters") if director_records else None
    places = wb.create_sheet("8_Additional_Places") if place_records else None
    errors = wb.create_sheet("9_Errors") if error_rows else None
    recovery = wb.create_sheet("10_Recovery") if recovery_audits else None

    if hsn is not None:
        _write_headers(hsn, ["S.No.", "GSTIN/UIN", "Category", "HSN/SAC Code", "Description"])
    if filing is not None:
        _write_headers(filing, FILING_HEADERS)
    if frequency is not None:
        _write_headers(
            frequency,
            ["S.No.", "GSTIN/UIN", "Financial Year", "Q1 (Apr-Jun)", "Q2 (Jul-Sep)", "Q3 (Oct-Dec)", "Q4 (Jan-Mar)"],
        )
    if liability is not None:
        _write_headers(liability, ["S.No.", "GSTIN/UIN", "Section", "Financial Year", "Tax Period", "% of Liability Paid"])
    if ewb is not None:
        _write_headers(ewb, ["S.No.", "GSTIN/UIN", "Field", "Value"])
    if directors is not None:
        _write_headers(directors, ["S.No.", "GSTIN/UIN", "Name"])
    if places is not None:
        _write_headers(
            places,
            [
                "S.No.", "GSTIN/UIN", "Type", "Nature of Business Activities",
                "Address Complete", "Add_1", "Add_2", "Add_3", "Add_4", "Add_5",
                "Add_6", "Add_7", "Add_8", "Add_9", "Add_10", "Add_11",
            ],
        )
    if errors is not None:
        _write_headers(errors, ["S.No.", "GSTIN/UIN", "Error"])
    if recovery is not None:
        _write_headers(
            recovery,
            [
                "S.No.", "Original Input", "Recovery Method", "Pattern Used",
                "Recovered GSTIN", "Changed Positions", "PAN Used",
                "Portal Status", "Accepted?", "Error",
            ],
        )

    for serial_number, record in enumerate(records, start=1):
        row_index = serial_number + 1
        portal_invalid = record.note == PORTAL_INVALID_GSTIN_NOTE
        address_parts = [part.strip() for part in record.principal_address.split(",") if part.strip()]
        legal_name = PORTAL_INVALID_GSTIN_TEXT if portal_invalid else record.legal_name
        trade_name = PORTAL_INVALID_GSTIN_TEXT if portal_invalid else record.trade_name
        raw = record.raw or {}
        row = [
            serial_number,
            record.gstin,
            legal_name,
            trade_name,
            record.registration_date,
            record.constitution,
            record.status,
            record.taxpayer_type,
            record.centre_jurisdiction,
            record.state_jurisdiction,
            record.principal_address,
            *address_parts[:11],
        ]
        row += [""] * max(0, 22 - len(row))
        row += [
            record.aadhaar_authenticated,
            record.aadhaar_auth_date,
            record.ekyc_verified,
            raw.get("Annual Aggregate Turnover", ""),
            _extract_parenthetical_fy(raw.get("Annual Aggregate Turnover", "")),
            raw.get("Gross Total Income", ""),
            _extract_parenthetical_fy(raw.get("Gross Total Income", "")),
            raw.get("% of Tax Payment in Cash", ""),
            record.core_business_activity,
            record.business_activities,
        ]
        for col_index, value in enumerate(row, start=1):
            cell = ws.cell(row=row_index, column=col_index, value=value)
            if col_index in {len(MASTER_HEADERS) - 1, len(MASTER_HEADERS)}:
                cell.alignment = Alignment(wrap_text=True, vertical="top")
            if portal_invalid:
                cell.font = Font(color="FF0000")
                if col_index <= 4:
                    cell.fill = PatternFill("solid", fgColor="FDEBEC")

    hsn_row_index = 2
    filing_row_index = 2
    frequency_row_index = 2
    liability_row_index = 2
    ewb_row_index = 2
    director_row_index = 2
    place_row_index = 2
    for record in successful_records:
        for hsn_row in record.hsn_rows or []:
            if hsn is None:
                continue
            values = [
                hsn_row_index - 1,
                record.gstin,
                hsn_row.get("category", ""),
                hsn_row.get("code", ""),
                hsn_row.get("description", ""),
            ]
            for col_index, value in enumerate(values, start=1):
                hsn.cell(row=hsn_row_index, column=col_index, value=value)
            hsn_row_index += 1
        for filing_row in record.filing_rows or []:
            if filing is None:
                continue
            values = [
                filing_row_index - 1,
                record.gstin,
                filing_row.get("return_type", ""),
                filing_row.get("financial_year", ""),
                filing_row.get("tax_period", ""),
                filing_row.get("date_of_filing", ""),
                filing_row.get("status", ""),
            ]
            for col_index, value in enumerate(values, start=1):
                filing.cell(row=filing_row_index, column=col_index, value=value)
            filing_row_index += 1
        for frequency_row in record.frequency_rows or []:
            if frequency is None:
                continue
            values = [
                frequency_row_index - 1,
                record.gstin,
                frequency_row.get("financial_year", ""),
                frequency_row.get("q1", ""),
                frequency_row.get("q2", ""),
                frequency_row.get("q3", ""),
                frequency_row.get("q4", ""),
            ]
            for col_index, value in enumerate(values, start=1):
                frequency.cell(row=frequency_row_index, column=col_index, value=value)
            frequency_row_index += 1
        for liability_row in (record.raw or {}).get("liability_rows") or []:
            if liability is None:
                continue
            values = [
                liability_row_index - 1,
                record.gstin,
                liability_row.get("section", ""),
                liability_row.get("financial_year", ""),
                liability_row.get("tax_period", ""),
                liability_row.get("liability_paid_percentage", ""),
            ]
            for col_index, value in enumerate(values, start=1):
                liability.cell(row=liability_row_index, column=col_index, value=value)
            liability_row_index += 1
        for ewb_row in (record.raw or {}).get("ewb_rows") or []:
            if ewb is None:
                continue
            for field, value in dict(ewb_row).items():
                ewb.append([ewb_row_index - 1, record.gstin, field, value])
                ewb_row_index += 1
        directors_text = str((record.raw or {}).get("Name of the Proprietor / Director(s) / Promoter(s)") or "")
        for name in [part.strip() for part in directors_text.split("\n") if part.strip()]:
            if directors is None:
                continue
            directors.cell(row=director_row_index, column=1, value=director_row_index - 1)
            directors.cell(row=director_row_index, column=2, value=record.gstin)
            directors.cell(row=director_row_index, column=3, value=name)
            director_row_index += 1
        for place_row in _additional_place_rows(record):
            if places is None:
                continue
            address = str(place_row.get("address") or "")
            address_parts = [part.strip() for part in address.split(",") if part.strip()]
            values = [
                place_row_index - 1,
                record.gstin,
                place_row.get("type", ""),
                _comma_text_to_lines(place_row.get("nature", "")),
                address,
                *address_parts[:11],
            ]
            values += [""] * max(0, 16 - len(values))
            for col_index, value in enumerate(values, start=1):
                cell = places.cell(row=place_row_index, column=col_index, value=value)
                if col_index in {4, 5}:
                    cell.alignment = Alignment(wrap_text=True, vertical="top")
            place_row_index += 1

    if errors is not None:
        for serial_number, record in enumerate(failed_records, start=1):
            message = PORTAL_INVALID_GSTIN_TEXT if record.note == PORTAL_INVALID_GSTIN_NOTE else record.note
            errors.append([serial_number, record.gstin, message or "Taxpayer search completed with no data"])
        for audit in recovery_audits:
            if audit.error and not audit.accepted:
                errors.append([errors.max_row, audit.original_input, audit.error])

    if recovery is not None:
        for serial_number, audit in enumerate(recovery_audits, start=1):
            recovery.append(
                [
                    serial_number,
                    audit.original_input,
                    audit.method,
                    audit.pattern,
                    audit.recovered_gstin,
                    audit.changed_positions,
                    audit.pan_used,
                    audit.portal_status,
                    "Yes" if audit.accepted else "No",
                    audit.error,
                ]
            )

    for sheet in wb.worksheets:
        _autosize(sheet)
    output_path.parent.mkdir(parents=True, exist_ok=True)
    save_export(wb, output_path, 'search', names=(company_name(r.trade_name, r.legal_name) for r in successful_records))
    return output_path


def _has_taxpayer_data(record: SearchTpRecord) -> bool:
    return bool(record.legal_name or record.trade_name or record.status)


def _additional_place_rows(record: SearchTpRecord) -> list[dict[str, str]]:
    rows = (record.raw or {}).get("place_of_business_rows") or []
    if not isinstance(rows, list):
        return []
    return [
        dict(row)
        for row in rows
        if isinstance(row, dict) and str(row.get("type") or "").strip().lower() == "additional"
    ]


def _write_headers(ws, headers: list[str]) -> None:
    fill = PatternFill("solid", fgColor="1F2937")
    font = Font(color="FFFFFF", bold=True)
    for col_index, header in enumerate(headers, start=1):
        cell = ws.cell(row=1, column=col_index, value=header)
        cell.fill = fill
        cell.font = font
    ws.freeze_panes = "A2"


def _extract_parenthetical_fy(value: object) -> str:
    match = re.search(r"\(For FY\s+([^)]+)\)", str(value or ""), re.I)
    return match.group(1).strip() if match else ""


def _comma_text_to_lines(value: object) -> str:
    return "\n".join(part.strip() for part in str(value or "").split(",") if part.strip())


def _autosize(ws) -> None:
    for col_index in range(1, ws.max_column + 1):
        letter = get_column_letter(col_index)
        max_len = 10
        for row_index in range(1, min(ws.max_row, 250) + 1):
            value = ws.cell(row=row_index, column=col_index).value
            max_len = max(max_len, len(str(value or "")))
        ws.column_dimensions[letter].width = min(max_len + 2, 60)
