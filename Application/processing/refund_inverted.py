from __future__ import annotations
from Application.excel_metadata import save_export

import json
from copy import copy
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Any, Callable, Optional, Sequence, cast

import openpyxl
from openpyxl.cell.cell import Cell
from openpyxl.formula.translate import Translator
from openpyxl.utils import get_column_letter
from openpyxl.worksheet.worksheet import Worksheet
from Application.path_layout import refunds_dir
from Application.processing.parsers.gstr1zip import outward_taxable_by_rate
from Application.processing.source_files.read_files import raw_file_run
from Application.processing.exporters.returns.shared import find_json_files, load_json
from Application.processing.reco.common.gstr1_files import _as_parser_payload


_TEMPLATE_PATH = Path(__file__).parent / "assets" / "inverted refund calucaitons.xlsx"


@dataclass(frozen=True)
class _Gstr3bInputs:
    exports_outward: float
    exempt_nil_outward: float
    non_gst_outward: float
    itc_net_igst: float
    itc_net_cgst: float
    itc_net_sgst: float
    rcm_itc_igst: float
    rcm_itc_cgst: float
    rcm_itc_sgst: float


@dataclass(frozen=True)
class _PairAllocation:
    higher_rate: float
    lower_rate: float
    allocation_pct: float


def _to_float(value) -> float:
    try:
        if value is None or value == "":
            return 0.0
        return float(value)
    except Exception:
        return 0.0


def _round2(value: float) -> float:
    try:
        return round(float(value) + 1e-9, 2)
    except Exception:
        return 0.0


def _rate_key(rate: float) -> float:
    return _round2(rate)


def _as_numeric(value: Any, field_name: str) -> float:
    if isinstance(value, bool):
        raise ValueError(f"{field_name} must be numeric")
    try:
        return float(value)
    except Exception as exc:
        raise ValueError(f"{field_name} must be numeric") from exc


def _resolve_pair_allocations(
    higher_rate: float,
    lower_rate: float,
    pair_allocations: Optional[Sequence[tuple[float, float, float]]],
) -> list[_PairAllocation]:
    if not pair_allocations:
        pair_allocations = [(higher_rate, lower_rate, 100.0)]

    resolved: list[_PairAllocation] = []
    total_alloc = 0.0
    for idx, item in enumerate(pair_allocations, start=1):
        if len(item) != 3:
            raise ValueError(f"pair_allocations[{idx}] must be (higher_rate, lower_rate, allocation_pct)")

        hi = _as_numeric(item[0], f"pair_allocations[{idx}].higher_rate")
        lo = _as_numeric(item[1], f"pair_allocations[{idx}].lower_rate")
        alloc = _as_numeric(item[2], f"pair_allocations[{idx}].allocation_pct")

        if not (0.0 < hi < 100.0):
            raise ValueError(f"pair_allocations[{idx}].higher_rate must be in (0, 100)")
        if not (0.0 < lo < 100.0):
            raise ValueError(f"pair_allocations[{idx}].lower_rate must be in (0, 100)")
        if not (0.0 < alloc <= 100.0):
            raise ValueError(f"pair_allocations[{idx}].allocation_pct must be in (0, 100]")
        if hi <= lo:
            raise ValueError(f"pair_allocations[{idx}] must satisfy higher_rate > lower_rate")

        resolved.append(
            _PairAllocation(
                higher_rate=_round2(hi),
                lower_rate=_round2(lo),
                allocation_pct=_round2(alloc),
            )
        )
        total_alloc += alloc

    if abs(total_alloc - 100.0) > 0.01:
        raise ValueError("Total allocation_pct across pair_allocations must equal 100.00")

    rounded_total = _round2(sum(p.allocation_pct for p in resolved))
    if resolved and abs(rounded_total - 100.0) > 0.0:
        diff = _round2(100.0 - rounded_total)
        last = resolved[-1]
        adjusted = _round2(last.allocation_pct + diff)
        if adjusted <= 0.0:
            raise ValueError("Rounded allocation_pct values are invalid")
        resolved[-1] = _PairAllocation(last.higher_rate, last.lower_rate, adjusted)

    return resolved


def _extract_gstr1_rate_totals(payload_blob: Optional[bytes]) -> dict[float, float]:
    if not payload_blob:
        return {}

    totals = outward_taxable_by_rate(payload_blob, include_exports=False)
    normalized: dict[float, float] = {}
    for rate, amount in totals.items():
        key = _rate_key(rate)
        normalized[key] = _round2(normalized.get(key, 0.0) + _to_float(amount))
    return normalized


def _parse_gstr3b_inputs(payload: dict) -> _Gstr3bInputs:
    summary = payload.get("summary", {}).get("data") or payload.get("data") or payload
    sup = summary.get("sup_details", {})
    itc = summary.get("itc_elg", {})

    osup_zero = sup.get("osup_zero", {})
    onil = sup.get("osup_nil_exmp", {})
    osup_nongst = sup.get("osup_nongst", {})

    itc_net = itc.get("itc_net", {})

    rcm = {"iamt": 0.0, "camt": 0.0, "samt": 0.0}
    for entry in itc.get("itc_avl", []) or []:
        if str(entry.get("ty") or "").strip().upper() == "ISRC":
            rcm = {
                "iamt": _to_float(entry.get("iamt")),
                "camt": _to_float(entry.get("camt")),
                "samt": _to_float(entry.get("samt")),
            }
            break

    itc_net_igst = _to_float(itc_net.get("iamt"))
    itc_net_cgst = _to_float(itc_net.get("camt"))
    itc_net_sgst = _to_float(itc_net.get("samt"))

    # Template expects non-RCM ITC + separate RCM ITC columns.
    # Best-effort split: NonRCM = itc_net - ISRC.
    non_rcm_igst = itc_net_igst - _to_float(rcm.get("iamt"))
    non_rcm_cgst = itc_net_cgst - _to_float(rcm.get("camt"))
    non_rcm_sgst = itc_net_sgst - _to_float(rcm.get("samt"))

    return _Gstr3bInputs(
        exports_outward=_to_float(osup_zero.get("txval")),
        exempt_nil_outward=_to_float(onil.get("txval")),
        non_gst_outward=_to_float(osup_nongst.get("txval")),
        itc_net_igst=non_rcm_igst,
        itc_net_cgst=non_rcm_cgst,
        itc_net_sgst=non_rcm_sgst,
        rcm_itc_igst=_to_float(rcm.get("iamt")),
        rcm_itc_cgst=_to_float(rcm.get("camt")),
        rcm_itc_sgst=_to_float(rcm.get("samt")),
    )


def _period_to_month_start(period: str) -> datetime:
    mm = int(period[:2])
    yy = int(period[2:])
    return datetime(yy, mm, 1)


def _next_out_path(out_dir: Path, gstin_folder: str, periods: list[str]) -> Path:
    out_dir.mkdir(parents=True, exist_ok=True)
    date_tag = datetime.now().strftime("%d%m%Y")

    if periods:
        p0 = periods[0]
        p1 = periods[-1]
        range_tag = f"{p0}-{p1}"
    else:
        range_tag = "periods"

    base = f"Inverted_Refund_{gstin_folder}_{range_tag}_{date_tag}.xlsx"
    candidate = out_dir / base
    if not candidate.exists():
        return candidate

    # If file exists, suffix _002, _003...
    stem = candidate.stem
    for i in range(2, 1000):
        c = out_dir / f"{stem}_{i:03d}.xlsx"
        if not c.exists():
            return c

    return out_dir / f"{stem}_{datetime.now().strftime('%H%M%S')}.xlsx"


def _copy_row(ws, src_row: int, dst_row: int, max_col: int) -> None:
    """Copy a template row's styles + formulas to a destination row."""
    for col in range(1, max_col + 1):
        src = ws.cell(row=src_row, column=col)
        dst = ws.cell(row=dst_row, column=col)

        # copy() is required here; openpyxl uses StyleProxy objects that are not
        # safe to reuse directly across cells in some versions.
        dst._style = copy(src._style)
        dst.number_format = src.number_format
        dst.font = copy(src.font)
        dst.border = copy(src.border)
        dst.fill = copy(src.fill)
        dst.alignment = copy(src.alignment)
        dst.protection = copy(src.protection)

        v = src.value
        if isinstance(v, str) and v.startswith("="):
            origin = f"{get_column_letter(col)}{src_row}"
            target = f"{get_column_letter(col)}{dst_row}"
            dst.value = Translator(v, origin=origin).translate_formula(target)
        else:
            # For input cells, keep blank; output cells are driven by formulas.
            dst.value = None


def _set_cell(ws: Worksheet, row: int, col: int, value) -> None:
    # openpyxl typing stubs sometimes resolve ws.cell(...) to MergedCell;
    # runtime is safe for our template rows/cols, so we cast for static checkers.
    cell = cast(Cell, ws.cell(row=row, column=col))
    cell.value = value


@raw_file_run
def generate_inverted_refund_xlsx(
    *,
    base_dir: Path,
    gstin_folder: str,
    gstin: str,
    periods: list[str],
    higher_rate: float,
    lower_rate: float,
    db_path: Path,
    progress_callback: Optional[Callable[[str], None]] = None,
    pair_allocations: Optional[Sequence[tuple[float, float, float]]] = None,
) -> Path:
    """Generate an inverted duty refund calculator workbook.

    Uses the Excel template in Application/assets and fills only fields that are
    reliably derivable from GSTR-3B JSON originals.

    Notes:
      - Turnover split-ratewise is not derivable from GSTR-3B; template keeps formulas
        and leaves those inputs blank for the user to fill.
      - ITC claimed is populated from GSTR-3B `summary.data.itc_elg`.
    """

    def _report(msg: str) -> None:
        if progress_callback:
            progress_callback(msg)

    if not _TEMPLATE_PATH.exists():
        raise FileNotFoundError(f"Refund template not found: {_TEMPLATE_PATH}")

    pair_specs = _resolve_pair_allocations(higher_rate, lower_rate, pair_allocations)

    sorted_periods = sorted(periods, key=lambda p: (int(p[2:]), int(p[:2])))
    files = find_json_files(base_dir, gstin_folder, sorted_periods, "GSTR3B")
    gstr1_files = find_json_files(base_dir, gstin_folder, sorted_periods, "GSTR1")
    missing = [period for period in sorted_periods if period not in files]
    missing_gstr1 = [period for period in sorted_periods if period not in gstr1_files]
    if missing or missing_gstr1:
        raise RuntimeError("Validated GSTR1/GSTR3B originals are missing for selected refund periods. Download or import the missing returns.")

    gstr3b_inputs_by_period: dict[str, _Gstr3bInputs] = {}
    gstr1_rate_totals_by_period: dict[str, dict[float, float]] = {}
    for period in sorted_periods:
        raw = load_json(files[period])
        gstr3b_inputs_by_period[period] = _parse_gstr3b_inputs(raw)
        gstr1_rate_totals_by_period[period] = _extract_gstr1_rate_totals(_as_parser_payload(gstr1_files[period]))

    wb = openpyxl.load_workbook(_TEMPLATE_PATH)
    ws = cast(Worksheet, wb.active)

    # Template layout: header row=2, data block starts at row 7, total row follows.
    header_row = 2
    data_start_row = 7

    # Write rate info into the blank row 3 for reference (does not affect formulas)
    _set_cell(ws, 3, 1, "Lower Rate (%)")
    _set_cell(ws, 3, 2, lower_rate)
    _set_cell(ws, 3, 3, "Higher Rate (%)")
    _set_cell(ws, 3, 4, higher_rate)

    try:
        cast(Cell, ws.cell(row=3, column=2)).number_format = "0.00"
        cast(Cell, ws.cell(row=3, column=4)).number_format = "0.00"
    except Exception:
        pass

    max_col = ws.max_column

    # Locate the existing total row for the main data block (first 'Total' after data_start_row)
    total_row = None
    for r in range(data_start_row, ws.max_row + 1):
        if str(ws.cell(r, 1).value or "").strip().lower() == "total":
            total_row = r
            break
    if total_row is None:
        total_row = data_start_row + 1

    original_total_row = total_row

    # Ensure enough rows for the requested periods (insert before total_row)
    need_rows = len(sorted_periods) * len(pair_specs)
    existing_rows = max(0, total_row - data_start_row)
    if need_rows > existing_rows:
        ws.insert_rows(total_row, amount=(need_rows - existing_rows))
        total_row += (need_rows - existing_rows)

    # Rebuild data rows based on the template's first data row
    template_row = data_start_row
    row_idx = 0
    for period in sorted_periods:
        inputs = gstr3b_inputs_by_period[period]
        period_rate_totals = gstr1_rate_totals_by_period.get(period, {})
        for pair in pair_specs:
            r = data_start_row + row_idx
            row_idx += 1
            if r != template_row:
                _copy_row(ws, template_row, r, max_col)

            alloc_frac = pair.allocation_pct / 100.0
            pair_label = f"{pair.higher_rate:g}->{pair.lower_rate:g}"
            pair_outward = period_rate_totals.get(_rate_key(pair.lower_rate), 0.0) * alloc_frac

            # Period and pair spec
            _set_cell(ws, r, 1, _period_to_month_start(period))
            _set_cell(ws, r, 2, pair_label)

            # Col 10: Exports outward
            _set_cell(ws, r, 10, _round2(inputs.exports_outward * alloc_frac))
            # Col 11: Nil/exempt + non-GST bucket plus pair-wise outward from GSTR1
            eligible_outward = ((inputs.exempt_nil_outward + inputs.non_gst_outward) * alloc_frac) + pair_outward
            _set_cell(ws, r, 11, _round2(eligible_outward))

            # Col 16-18: ITC claimed in 3B (non-RCM)
            _set_cell(ws, r, 16, _round2(inputs.itc_net_igst * alloc_frac))
            _set_cell(ws, r, 17, _round2(inputs.itc_net_cgst * alloc_frac))
            _set_cell(ws, r, 18, _round2(inputs.itc_net_sgst * alloc_frac))

            # Col 19-21: RCM ITC claimed in 3B (ISRC)
            _set_cell(ws, r, 19, _round2(inputs.rcm_itc_igst * alloc_frac))
            _set_cell(ws, r, 20, _round2(inputs.rcm_itc_cgst * alloc_frac))
            _set_cell(ws, r, 21, _round2(inputs.rcm_itc_sgst * alloc_frac))

            _report(f"Inverted refund: filled {period} ({pair_label})")

    # Total row: move to the row after last period
    total_row = data_start_row + need_rows
    _set_cell(ws, total_row, 1, "Total")

    data_end_row = total_row - 1
    if data_end_row < data_start_row:
        data_end_row = data_start_row

    # Keep template styles on total row by copying from the original total row.
    # Note: original_total_row may have shifted due to insert_rows; we captured it earlier.
    if original_total_row != total_row:
        _copy_row(ws, original_total_row, total_row, max_col)
        _set_cell(ws, total_row, 1, "Total")

    # Build SUM formulas for the known sum columns (as in template)
    sum_cols = [
        16, 17, 18, 19, 20, 21, 22, 23, 24,
        26, 27, 28, 29, 31, 32,
    ]
    for col in sum_cols:
        col_letter = get_column_letter(col)
        _set_cell(ws, total_row, col, f"=SUM({col_letter}{data_start_row}:{col_letter}{data_end_row})")

    # Derived formulas that reference totals in the same row
    # Col 30: =AA*AB/(AC)
    _set_cell(ws, total_row, 30, f"=AA{total_row}*AB{total_row}/(AC{total_row})")
    # Col 33: =(Z*AF/AE)-AD
    _set_cell(ws, total_row, 33, f"=(Z{total_row}*AF{total_row}/AE{total_row})-AD{total_row}")

    # Output path
    out_dir = refunds_dir(base_dir, gstin_folder)
    out_path = _next_out_path(out_dir, gstin_folder=gstin_folder, periods=sorted_periods)
    save_export(wb, out_path, 'refund', folder=gstin_folder, periods=periods, base_dir=base_dir)
    _report(f"Inverted refund: workbook saved: {out_path}")
    return out_path
