"""Safe sidecar workflow around the standalone RCM self-invoice generator."""

from __future__ import annotations
from Application.excel_metadata import save_export

from collections import defaultdict
from contextlib import redirect_stdout
from dataclasses import dataclass
from datetime import datetime
import hashlib
import io
from pathlib import Path
import shutil
import unicodedata
import uuid
from typing import Any, Sequence

from openpyxl import Workbook, load_workbook

from Application.processing.source_files.xlsx_workbook import open_xlsx
from openpyxl.styles import Alignment, Font, PatternFill

from .rcm_self_invoice import (
    InvoiceResult,
    RowValidation,
    _find_headers,
    _merge_group,
    _prevalidate,
    _read_source_rows,
    _safe_filename,
    generate_rcm_invoices,
)

MAX_IMAGE_BYTES = 10 * 1024 * 1024
SUPPORTED_IMAGE_SUFFIXES = {".jpg", ".jpeg", ".png"}
WINDOWS_RESERVED_NAMES = {
    "CON", "PRN", "AUX", "NUL",
    *(f"COM{number}" for number in range(1, 10)),
    *(f"LPT{number}" for number in range(1, 10)),
}
INPUT_TEMPLATE_HEADERS = (
    "Invoice Number", "Invoice Date", "Supplier Name", "Supplier GSTIN",
    "Supplier Address Line 1", "Supplier Address Line 2", "Supplier Address Line 3",
    "City", "State", "State Code", "Pin Code", "Country", "Branch",
    "Description of Goods/Services", "HSN/SAC", "Quantity", "Unit", "Rate",
    "Taxable Amount", "GST Rate", "CGST Rate", "SGST Rate", "IGST Rate",
    "Cess Rate", "Cess Amount", "Place of Supply", "Place of Supply Code",
    "Company/Form Heading", "Company Address Line 1", "Company Address Line 2",
    "Company Address Line 3", "Company State", "Company State Code", "Company GSTIN",
    "Terms of Delivery", "Authorised Signatory", "Logo Path", "Signature Path",
)


@dataclass(frozen=True)
class SafeImageAssets:
    logo: Path | None
    signature: Path | None
    warnings: tuple[str, ...]


def fingerprint_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        while chunk := handle.read(1024 * 1024):
            digest.update(chunk)
    return digest.hexdigest()


def create_input_template(output_root: Path) -> Path:
    root = output_root.resolve()
    root.mkdir(parents=True, exist_ok=True)
    path = _next_available_path(root, "RCM_Self_Invoice_Input.xlsx")
    workbook = Workbook()
    worksheet = workbook.active
    worksheet.title = "RCM Self Invoice Data"
    worksheet.append(INPUT_TEMPLATE_HEADERS)
    worksheet.freeze_panes = "A2"
    worksheet.auto_filter.ref = f"A1:{worksheet.cell(1, len(INPUT_TEMPLATE_HEADERS)).coordinate}"
    for cell in worksheet[1]:
        cell.fill = PatternFill("solid", fgColor="2B2110")
        cell.font = Font(color="FFC637", bold=True)
        cell.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
    worksheet.row_dimensions[1].height = 34
    for index, header in enumerate(INPUT_TEMPLATE_HEADERS, start=1):
        worksheet.column_dimensions[worksheet.cell(1, index).column_letter].width = min(
            max(len(header) + 3, 14),
            30,
        )
    save_export(workbook, path, 'invoice_template')
    workbook.close()
    return path


def preflight_workbook(
    source_path: Path,
    *,
    merge_repeated_rows: bool,
    allow_local_assets: bool,
) -> dict[str, Any]:
    source = source_path.resolve(strict=True)
    with open_xlsx(source, data_only=False) as workbook:
        worksheet = workbook.active
        header_row, columns = _find_headers(worksheet)
        rows = _read_source_rows(worksheet, header_row, columns)

    validations, serial_issues = _prevalidate(rows)
    repeated = {
        number: group
        for number, group in _group_by_invoice(validations).items()
        if number and len(group) > 1
    }
    blocking_reasons = _blocking_reasons(
        validations,
        repeated,
        merge_repeated_rows=merge_repeated_rows,
    )
    blocking_reasons.extend(_filename_blockers(validations))
    assets = _resolve_safe_assets(source, rows) if allow_local_assets else SafeImageAssets(
        None,
        None,
        ("Logo and signature paths are ignored for uploaded workbooks.",)
        if _has_asset_paths(rows) else (),
    )
    issue_rows = [
        {
            "row_number": item.row_number,
            "invoice_number": item.invoice_number,
            "errors": list(item.errors),
            "warnings": list(item.warnings),
        }
        for item in validations
        if item.errors or item.warnings
    ]
    return {
        "source_sha256": fingerprint_file(source),
        "total_rows": len(validations),
        "valid_rows": sum(item.valid for item in validations),
        "warning_rows": sum(bool(item.warnings) for item in validations),
        "error_rows": sum(bool(item.errors) for item in validations),
        "repeated_invoice_groups": [
            {"invoice_number": number, "row_numbers": [item.row_number for item in group]}
            for number, group in repeated.items()
        ],
        "serial_issues": [
            {
                "issue_type": issue.issue_type.value,
                "invoice_number": issue.invoice_number,
                "source_position": issue.source_position,
                "message": issue.message,
            }
            for issue in serial_issues
        ],
        "issue_rows": issue_rows,
        "warnings": list(assets.warnings),
        "blocking_reasons": list(dict.fromkeys(blocking_reasons)),
    }


def generate_from_workbook(
    source_path: Path,
    output_root: Path,
    *,
    expected_sha256: str,
    merge_repeated_rows: bool,
    pdf_output: str,
    engine: str,
    allow_local_assets: bool,
) -> dict[str, Any]:
    source = source_path.resolve(strict=True)
    if fingerprint_file(source) != expected_sha256:
        raise ValueError("The selected workbook changed after preflight. Run preflight again.")
    preflight = preflight_workbook(
        source,
        merge_repeated_rows=merge_repeated_rows,
        allow_local_assets=allow_local_assets,
    )
    if preflight["source_sha256"] != expected_sha256:
        raise ValueError("The selected workbook changed after preflight. Run preflight again.")
    if preflight["blocking_reasons"]:
        raise ValueError("Preflight has blocking issues. Correct them and run preflight again.")

    run_dir = _create_run_dir(output_root)
    working_copy = run_dir / source.with_suffix(".xlsx").name
    shutil.copy2(source, working_copy)
    assets = _validated_assets_for_generation(source, allow_local_assets=allow_local_assets)
    _clear_workbook_asset_paths(working_copy)

    with redirect_stdout(io.StringIO()):
        results = generate_rcm_invoices(
            working_copy,
            Path(__file__).resolve().parent / "Self_invoice_format.xlsx",
            output_mode="separate-sheets" if engine == "excel" else "pdf-only",
            pdf_engine="com" if engine == "excel" else "reportlab",
            pdf_output=pdf_output,
            logo=assets.logo,
            signature=assets.signature,
            merge_duplicates=merge_repeated_rows,
            continue_on_warnings=True,
            interactive=False,
        )
    generated = [result for result in results if result.pdf_path is not None]
    skipped = [result for result in results if result.pdf_path is None]
    output_paths = [
        str(path)
        for path in sorted(run_dir.iterdir(), key=lambda item: item.name.casefold())
        if path.is_file() and not path.name.startswith(".")
    ]
    return {
        "generated": len(generated),
        "skipped": len(skipped),
        "run_dir": str(run_dir),
        "processed_workbook_path": str(working_copy),
        "output_paths": output_paths,
        "results": [_result_payload(result) for result in results],
        "warnings": list(assets.warnings),
    }


def _group_by_invoice(validations: Sequence[RowValidation]) -> dict[str, list[RowValidation]]:
    grouped: dict[str, list[RowValidation]] = defaultdict(list)
    for item in validations:
        grouped[item.invoice_number].append(item)
    return grouped


def _blocking_reasons(
    validations: Sequence[RowValidation],
    repeated: dict[str, list[RowValidation]],
    *,
    merge_repeated_rows: bool,
) -> list[str]:
    reasons: list[str] = []
    if not validations:
        reasons.append("No invoice rows were found.")
    if any(item.errors for item in validations):
        reasons.append("Correct every blocking row error before generating invoices.")
    if repeated and not merge_repeated_rows:
        reasons.append("Enable multi-line invoice merging or make every invoice number unique.")
    if merge_repeated_rows:
        for number, group in repeated.items():
            if any(not item.valid for item in group):
                continue
            try:
                _merge_group(group)
            except Exception:
                reasons.append(f"Invoice {number} has conflicting invoice-level fields.")
    return reasons


def _filename_blockers(validations: Sequence[RowValidation]) -> list[str]:
    reasons: list[str] = []
    allocated: dict[str, str] = {}
    for number in dict.fromkeys(item.invoice_number for item in validations if item.invoice_number):
        try:
            filename = _safe_filename(number)
        except ValueError as exc:
            reasons.append(str(exc))
            continue
        if len(filename) > 120:
            reasons.append(f"Invoice {number} produces a filename longer than 120 characters.")
        if filename.split(".", 1)[0].upper() in WINDOWS_RESERVED_NAMES:
            reasons.append(f"Invoice {number} uses a Windows-reserved filename.")
        key = unicodedata.normalize("NFKC", filename).casefold()
        previous = allocated.get(key)
        if previous and previous != number:
            reasons.append(f"Invoices {previous} and {number} produce the same PDF filename.")
        allocated[key] = number
    return reasons


def _resolve_safe_assets(source: Path, rows: Sequence[dict[str, Any]]) -> SafeImageAssets:
    warnings: list[str] = []
    logo = _resolve_safe_image(source, rows, "logo_path", warnings)
    signature = _resolve_safe_image(source, rows, "signature_path", warnings)
    return SafeImageAssets(logo, signature, tuple(warnings))


def _resolve_safe_image(
    source: Path,
    rows: Sequence[dict[str, Any]],
    field: str,
    warnings: list[str],
) -> Path | None:
    raw = next((str(row.get(field) or "").strip().strip('"') for row in rows if row.get(field)), "")
    if not raw:
        return None
    label = field.replace("_", " ").title()
    if raw.startswith(("\\\\", "//")):
        warnings.append(f"{label} must be a local image beside the workbook; it was ignored.")
        return None
    candidate = Path(raw)
    candidate = candidate if candidate.is_absolute() else source.parent / candidate
    try:
        parent = candidate.parent.resolve(strict=True)
        source_parent = source.parent.resolve(strict=True)
    except OSError:
        warnings.append(f"{label} was not found beside the workbook; it was ignored.")
        return None
    if parent != source_parent or candidate.is_symlink():
        warnings.append(f"{label} must be a regular image beside the workbook; it was ignored.")
        return None
    if candidate.suffix.lower() not in SUPPORTED_IMAGE_SUFFIXES or not candidate.is_file():
        warnings.append(f"{label} must be a PNG or JPEG beside the workbook; it was ignored.")
        return None
    if candidate.stat().st_size > MAX_IMAGE_BYTES:
        warnings.append(f"{label} exceeds the 10 MB image limit; it was ignored.")
        return None
    return candidate.resolve()


def _validated_assets_for_generation(source: Path, *, allow_local_assets: bool) -> SafeImageAssets:
    if not allow_local_assets:
        return SafeImageAssets(None, None, ())
    with open_xlsx(source, data_only=False) as workbook:
        worksheet = workbook.active
        header_row, columns = _find_headers(worksheet)
        rows = _read_source_rows(worksheet, header_row, columns)
    return _resolve_safe_assets(source, rows)


def _has_asset_paths(rows: Sequence[dict[str, Any]]) -> bool:
    return any(row.get("logo_path") or row.get("signature_path") for row in rows)


def _clear_workbook_asset_paths(path: Path) -> None:
    workbook = load_workbook(path)
    try:
        worksheet = workbook.active
        header_row, columns = _find_headers(worksheet)
        for field in ("logo_path", "signature_path"):
            column = columns.get(field)
            if column is None:
                continue
            for row_number in range(header_row + 1, worksheet.max_row + 1):
                worksheet.cell(row_number, column).value = None
        save_export(workbook, path, 'invoice', previous=path)
    finally:
        workbook.close()


def _create_run_dir(output_root: Path) -> Path:
    root = output_root.resolve()
    root.mkdir(parents=True, exist_ok=True)
    run_dir = root / f"{datetime.now():%Y%m%d_%H%M%S}_{uuid.uuid4().hex[:8]}"
    run_dir.mkdir()
    return run_dir


def _next_available_path(directory: Path, filename: str) -> Path:
    candidate = directory / filename
    if not candidate.exists():
        return candidate
    for number in range(2, 1000):
        candidate = directory / f"{Path(filename).stem}_{number:03d}{Path(filename).suffix}"
        if not candidate.exists():
            return candidate
    raise RuntimeError("Could not allocate a self-invoice template filename.")


def _result_payload(result: InvoiceResult) -> dict[str, Any]:
    return {
        "row_numbers": list(result.row_numbers),
        "invoice_number": result.invoice_number,
        "status": result.status,
        "pdf_path": str(result.pdf_path) if result.pdf_path else None,
        "error": result.error,
    }
