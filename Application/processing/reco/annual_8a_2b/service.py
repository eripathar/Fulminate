"""Annual 8A-versus-2B workflow built on the established two-way matcher."""
from __future__ import annotations
from Application.excel_metadata import save_export
from Application.processing.source_files.xlsx_workbook import staged_export_workbook

import asyncio
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Callable

import pandas as pd
from openpyxl import load_workbook
from openpyxl.utils import get_column_letter

from Application.path_layout import recos_dir
from Application.processing.parsers.table8A_excel import (
    PORTAL_VALIDATION_ROWS, SHEET_NAME, SOURCE_COLUMNS, append_8a_portal_validation, write_8a_conso,
)
from Application.processing.algo.v2.prologue import RECO_ROW_ID_COLUMN
from Application.processing.reco.purchase_2b.full_reco_rows import STATUS_BOOKS_ONLY, STATUS_TWO_B_ONLY
from Application.processing.exporters.reco.purchase_2b.text import front_8a_audit_columns
from Application.processing.exporters.reco.purchase_2b.summary_sheet import ANNUAL_8A_SUMMARY_START_ROW, ANNUAL_8A_UNMATCHED_ROWS
from Application.processing.core import ArtifactRef, RecoRequest, RecoResult, RunCard, ServiceResult, StageEnum, StatusEnum
from Application.processing.clients.identity import ClientIdentity, resolve_client_identity
from Application.processing.exporters.common.features import amount_number_format
from Application.processing.reco.common.output_paths import next_named_reco_output
from Application.processing.reco.common.two_way_reco_defaults import RecoExcelFormatting
from Application.processing.exporters.reco.summary_header import write_reco_summary_header
from Application.processing.exporters.returns.gstr2b_amendments import project_amendments
from Application.processing.reco.purchase_2b.adapter import resolve_two_b_source, serialize_missing_period_plan
from Application.processing.reco.purchase_2b.amendment_matching import final_rows_for_matching
from Application.processing.reco.purchase_2b.prep_purchase import prepare_purchase_dataframe
from Application.processing.reco.purchase_2b.purchase_workbook import write_purchase_workbook
from Application.processing.reco.purchase_2b.runtime import PurchaseRecoV2PureResult, build_purchase_reco_details, run_purchase_2b_v2_pure
from Application.processing.reco.purchase_2b.workbook_payload_model import PurchaseRecoWorkbookPayload
from Application.processing.reco.common import build_tier_summary
from Application.processing.reco.random_reco.workbook_labels import apply_random_labels_to_workbook

from .itc_comparison import (
    ITC_COMPARISON_ROWS, NEXT_FY_8C, compare_8a_2b_itc, is_next_fy_8c, itc_comparison_details, two_b_audit_note,
    write_itc_comparison,
)
from .draft_8a import DraftTable8A, draft_source_note, find_draft_8a
from .unmatched_summary import EIGHT_A_ONLY_NOTES, UNMATCHED_ROWS, write_unmatched_explained
from .adapter import ACTUAL_TAX_HEADS, AMENDMENT_FAMILIES, EightAWorkbook, TAX_HEADS, fy_periods_with_8a_window


def prepare_8a_vs_2b_service(request: RecoRequest, *, progress_callback: Callable[[str], None] | None = None, stop_callback: Callable[[], bool] | None = None) -> ServiceResult[RecoResult]:
    _cancel(stop_callback)
    workbook = _load_and_validate(request)
    periods = fy_periods_with_8a_window(workbook.fy)
    source = resolve_two_b_source(base_dir=Path(request.base_dir), gstin_folder=request.gstin_folder, periods=periods, progress_callback=progress_callback, source_mode=request.execution_mode.value, allow_missing_periods=False, source_paths=list(request.gstr2b_paths))
    state = {"missing_period_plan": serialize_missing_period_plan(source.missing_period_plan), "requires_input": bool(source.missing_period_plan)}
    result = RecoResult(reco_kind=request.reco_kind, periods=periods, present_sources=["gstr8a"] + (["gstr2b"] if source.rows else []), missing_sources=["gstr2b"] if source.missing_period_plan else [], summary={"eight_a_row_count": len(workbook.rows), "two_b_row_count": len(source.rows)}, review_state=state, details={"missing_period_plan": state["missing_period_plan"]})
    pending = bool(source.missing_period_plan)
    return ServiceResult(stage=StageEnum.RECO, status=StatusEnum.AWAITING_INPUT if pending else StatusEnum.SUCCESS, data=result, run_card=RunCard(stage=StageEnum.RECO, status=StatusEnum.AWAITING_INPUT if pending else StatusEnum.SUCCESS), message="GSTR 8A vs 2B missing periods require review" if pending else "GSTR 8A vs 2B ready to run")


def run_8a_vs_2b_service(request: RecoRequest, *, progress_callback: Callable[[str], None] | None = None, stop_callback: Callable[[], bool] | None = None, output_path_callback: Callable[[Path], None] | None = None, output_dir: Path | None = None) -> ServiceResult[RecoResult]:
    workbook = _load_and_validate(request)
    periods = fy_periods_with_8a_window(workbook.fy)
    allow_missing = bool(dict(request.review_state or {}).get("allow_missing_periods", request.allow_missing_periods))
    source = resolve_two_b_source(base_dir=Path(request.base_dir), gstin_folder=request.gstin_folder, periods=periods, progress_callback=progress_callback, source_mode=request.execution_mode.value, allow_missing_periods=allow_missing, source_paths=list(request.gstr2b_paths))
    if source.missing_period_plan and not allow_missing:
        return prepare_8a_vs_2b_service(request, progress_callback=progress_callback, stop_callback=stop_callback)
    _cancel(stop_callback)
    built = build_annual_reco(
        workbook, list(source.rows), periods, missing_period_plan=source.missing_period_plan,
        confirmed_nil=bool(getattr(source, "confirmed_nil", False)), algo_config=dict(request.algo_config or {}),
        matching=dict(match_tolerance=request.match_tolerance, taxable_tolerance=request.taxable_tolerance,
                      date_tolerance_days=request.date_tolerance_days, fuzzy_threshold=request.fuzzy_threshold,
                      strip_leading_zeros=request.strip_leading_zeros, party_name_source=request.party_name_source),
        source_description=source.source_description, progress_callback=progress_callback, stop_callback=stop_callback,
    )
    pure, payload = built.pure, built.payload
    validation_details: dict[str, object] = {}
    if str(dict(request.algo_config or {}).get("purchase_sysgen_validation_source", "none") or "").lower() == "sysgen_gstr3b":
        from Application.processing.reco.purchase_2b.sysgen_validation import build_purchase_sysgen_validation
        validation_rows, validation_details = build_purchase_sysgen_validation(base_dir=Path(request.base_dir), gstin_folder=request.gstin_folder, periods=periods, two_b_rows=list(source.rows), gstr2b_paths=list(request.gstr2b_paths), gstr3b_paths=list(request.gstr3b_paths))
        payload = replace(payload, validation_rows=validation_rows)
        pure = replace(pure, workbook_payload=payload)
    draft_8a = find_draft_8a(Path(request.base_dir), request.gstin_folder, workbook.fy, workbook.gstin)
    annotations, itc_comparison = built.annotations, built.itc_comparison
    out_dir = output_dir if output_dir is not None else recos_dir(Path(request.base_dir), request.gstin_folder)
    identity = resolve_client_identity(request.base_dir, request.gstin_folder)
    out_path = next_named_reco_output(out_dir, "GSTR-9 Table 8A vs GSTR-2B Reco", workbook.fy, identity.display_name)
    if output_path_callback: output_path_callback(out_path)
    expected = payload.comparison_sheet_names(separate_sheets=("In 8A, not in 2B", "In 2B, not in 8A"))
    with staged_export_workbook(out_path, expected_sheets=expected, stop_callback=stop_callback) as staged:
        write_purchase_workbook(payload=payload, out_path=staged, progress_callback=progress_callback, stop_callback=stop_callback, export_metadata=dict(base_dir=request.base_dir, folder=request.gstin_folder, periods=periods))
        apply_random_labels_to_workbook(staged, anchor_label="8A", satellite_label="2B", satellite_sheet_name=TWO_B_SHEET, progress_callback=progress_callback, expected_sheets=expected)
        expected.discard("8A")
        expected.add(SHEET_NAME)
        _append_summary(
            staged, payload.full_reco, workbook, identity=identity, excel_formatting=payload.excel_formatting,
            annotations=annotations, itc_comparison=itc_comparison, draft_8a=draft_8a,
        )
    result = RecoResult(reco_kind=request.reco_kind, output_path=out_path, output_artifact=ArtifactRef(ref_id=f"gstr8a_vs_2b:{out_path.name}", kind="workbook", label=out_path.name, path=out_path), periods=periods, present_sources=["gstr8a", "gstr2b"], missing_sources=["gstr2b"] if source.missing_period_plan else [], summary={**build_tier_summary(pure.counts_by_algo_tier, ("Exact", "Strong", "Probable")), "exact": int((payload.full_reco.get("ALGO TIER") == "Exact").sum()), "strong_or_probable_review": int(payload.full_reco.get("ALGO TIER", pd.Series(dtype=str)).isin(["Strong", "Probable"]).sum())}, details={**build_purchase_reco_details(result=pure, review_state=dict(request.review_state or {}), missing_period_plan=source.missing_period_plan), "sysgen_validation": validation_details, "annual_itc_comparison": itc_comparison_details(itc_comparison)})
    return ServiceResult(stage=StageEnum.RECO, status=StatusEnum.SUCCESS, data=result, run_card=RunCard(stage=StageEnum.RECO, status=StatusEnum.SUCCESS), message=f"GSTR 8A vs 2B reconciliation complete: {out_path.name}{built.review_notice}", artifacts=[result.output_artifact])


@dataclass(frozen=True)
class AnnualReco:
    """The matched annual reco before any workbook is written; it reads no client folder."""
    pure: PurchaseRecoV2PureResult
    payload: PurchaseRecoWorkbookPayload
    annotations: dict[int, dict]
    itc_comparison: dict
    review_notice: str
    eight_a: EightAWorkbook


def build_annual_reco(
    workbook: EightAWorkbook, two_b_rows: list[dict], periods: list[str], *, missing_period_plan, confirmed_nil: bool,
    algo_config: dict, matching: dict | None = None, source_description: str = "",
    progress_callback: Callable[[str], None] | None = None, stop_callback: Callable[[], bool] | None = None,
) -> AnnualReco:
    """Match supplied 8A and 2B rows; ``missing_period_plan`` is the 2B resolver's plan object, not a list."""
    projection = project_amendments(
        workbook.rows, amendment_mode="final", searched_periods=periods,
        original_types=AMENDMENT_FAMILIES, consolidate_items=False,
    )
    superseded_by = getattr(projection, "superseded_by", {})
    original_by_revision = {revision: original for original, revision in superseded_by.items()}
    eight_rows = []
    for source_index, projected in enumerate(projection.conso_rows):
        if source_index in superseded_by:
            continue
        row = dict(projected, _8a_source_index=source_index)
        row["source"] = row.pop("type", row.get("source", ""))
        if row["source"] in AMENDMENT_FAMILIES:
            original = original_by_revision.get(source_index)
            row["8A Amendment Status"] = (
                "Original replaced by revised record" if original is not None else "Amendment reference not resolved"
            )
            if original is not None:
                row = _effective_8a_amendment(row, [workbook.rows[original]])
        eight_rows.append(row)
    eight_df = prepare_purchase_dataframe(pd.DataFrame(eight_rows))
    final_two_b = final_rows_for_matching(two_b_rows, searched_periods=periods)
    algo_config = dict(algo_config)
    algo_config["purchase_reco_include_source_only_sheets"] = bool(algo_config.get("eight_a_reco_include_source_only_sheets", True))
    pure = run_purchase_2b_v2_pure(
        purchase_df=eight_df, two_b_rows=final_two_b.match_rows, periods=periods,
        progress_callback=progress_callback, source_description=source_description,
        algo_config=algo_config, **(matching or {}), stop_callback=stop_callback,
        exclude_rcm=False, exclude_ineligible=False, include_source_ids=True,
        amendment_audit_rows=final_two_b.amendment_audit_rows, confirmed_nil=confirmed_nil,
        purchase_source_rules=False,
    )
    audit_rows = [{**row, "Notes": f"{side}: {'Full document tax; actual ITC contributions are shown in 8A Conso. ' if side == '8A' else ''}{row.get('Notes') or ''}"} for side, rows in (("8A", projection.amendment_rows), ("2B", final_two_b.amendment_audit_rows)) for row in rows]
    payload = pure.workbook_payload
    two_b = _two_b_with_notes(payload.two_b_conso, workbook.fy)
    full_reco = _annotate_full_reco(payload.full_reco, workbook, missing_period_plan, payload.books, two_b)
    books = _carry_audit_notes(payload.books, full_reco, "_books_row_id")
    two_b = two_b.drop(columns=RECO_ROW_ID_COLUMN, errors="ignore")
    itc_comparison = compare_8a_2b_itc(workbook.rows, two_b)
    annotations = _conso_annotations(books, superseded_by)
    payload = replace(
        payload, full_reco=full_reco.drop(columns=["_books_row_id", "_two_b_row_id"], errors="ignore"),
        books=front_8a_audit_columns(_effective_8a_export(books)), two_b_conso=front_8a_audit_columns(two_b),
        amendment_audit_rows=audit_rows,
        show_suggested_3b=False, purchase_document_columns=False, annual_8a_export=True,
    )
    return AnnualReco(replace(pure, workbook_payload=payload), payload, annotations, itc_comparison, final_two_b.review_notice, workbook)


def _load_and_validate(request: RecoRequest) -> EightAWorkbook:
    from Application.processing.clients.folders import extract_gstin_from_folder
    from .adapter import load_8a_parts
    paths = list(request.annual_8a_paths) or ([request.annual_8a_xlsx] if request.annual_8a_xlsx else [])
    expected = extract_gstin_from_folder(str(request.gstin_folder)).upper() if paths else ""
    return load_8a_parts(paths, expected_gstin=expected, fy=request.fy).workbook


_MISSING_2B, _OUTSIDE_2B, _UNTRACED, _NOT_IN_2B = EIGHT_A_ONLY_NOTES
TWO_B_SHEET = "2B Conso"  # the 2B rows keep their "2B" label; only the sheet is named apart
# Summary layout: 1. 8A vs 2B ITC, 2. Table 8A file vs portal screen, then the shared matching table (section 3),
# 4. Unmatched explained in the gap the shared writer reserves, and 5. 2B ITC classification.
_ITC_COMPARISON_ROW = 3
_PORTAL_CHECK_ROW = _ITC_COMPARISON_ROW + ITC_COMPARISON_ROWS + 1
# Inside section 2: header, calculated, portal (entered), difference, validation, then a free row before categories.
_PORTAL_ENTERED_ROW, _PORTAL_SOURCE_ROW = _PORTAL_CHECK_ROW + 2, _PORTAL_CHECK_ROW + 5
if (_PORTAL_CHECK_ROW + PORTAL_VALIDATION_ROWS + 1 != ANNUAL_8A_SUMMARY_START_ROW
        or UNMATCHED_ROWS != ANNUAL_8A_UNMATCHED_ROWS):
    raise RuntimeError("The annual 8A Summary layout is out of step with the shared Summary writer.")
_TWO_B_NAME, _FROM_BOOKS, _FROM_8A = "2B Supplier Name", " (from Books)", " (from 8A)"
_8A_AUDIT_COLUMNS = (
    "8A Source Sheet", "8A 2B Period", "8A Filing Period", "8A Filing Date",
    "8A ITC Availability", "8A RCM", "8A Reason", "8A Amendment Status",
    *ACTUAL_TAX_HEADS,
    *(f"{label} {head}" for label in ("8A Original Considered", "8A Amendment Adjustment") for head in TAX_HEADS),
)


def _annotate_full_reco(full: pd.DataFrame, workbook: EightAWorkbook, missing_plan,
                        books: pd.DataFrame | None = None, two_b: pd.DataFrame | None = None) -> pd.DataFrame:
    left = _source_by_id(books)
    right = _source_by_id(two_b)
    missing = set(getattr(missing_plan, "missing_periods", []) or [])
    periods = set(fy_periods_with_8a_window(workbook.fy))
    values = []
    for row in full.to_dict("records"):
        source_8a = left.get(row.get("_books_row_id"), {})
        source_2b = right.get(row.get("_two_b_row_id"), {})
        status = row.get("Status")
        note = _audit_note(status, source_8a, source_2b, row, missing, periods, workbook.fy)
        values.append({**{name: source_8a.get(name) for name in _8A_AUDIT_COLUMNS}, "Audit Note": note})
    audit = pd.DataFrame(values, index=full.index, columns=[*_8A_AUDIT_COLUMNS, "Audit Note"])
    full = full.assign(**audit)
    if _TWO_B_NAME in full:  # the shared matcher names its name fallback after books; here it comes from 8A
        full[_TWO_B_NAME] = full[_TWO_B_NAME].map(
            lambda name: f"{name[:-len(_FROM_BOOKS)]}{_FROM_8A}" if isinstance(name, str) and name.endswith(_FROM_BOOKS) else name)
    return full


def _source_by_id(frame: pd.DataFrame | None) -> dict:
    return frame.set_index(RECO_ROW_ID_COLUMN).to_dict("index") if frame is not None and RECO_ROW_ID_COLUMN in frame else {}


def _two_b_with_notes(frame: pd.DataFrame, fy: str) -> pd.DataFrame:
    """Every 2B row, matched or not, says how the Table 8A filters treat it."""
    return frame.assign(**{"Audit Note": [two_b_audit_note(row, fy) for row in frame.to_dict("records")]})


def _audit_note(status, eight_a, two_b, row, missing, periods, fy: str) -> str:
    if status == STATUS_BOOKS_ONLY:
        if eight_a.get("8A Amendment Status") == "Amendment reference not resolved":
            return _UNTRACED
        period = eight_a.get("8A 2B Period")
        if period in missing:
            return _MISSING_2B
        if period and period not in periods:
            return _OUTSIDE_2B
        return _NOT_IN_2B
    if status == STATUS_TWO_B_ONLY:
        return two_b_audit_note({**two_b, "Invoice Date": two_b.get("Invoice Date") or row.get("2B Inv. Dt.")}, fy)
    return NEXT_FY_8C if eight_a and is_next_fy_8c(eight_a, fy) else ""


def _carry_audit_notes(source: pd.DataFrame, full: pd.DataFrame, column: str) -> pd.DataFrame:
    if RECO_ROW_ID_COLUMN not in source or column not in full:
        return source
    notes = full.dropna(subset=[column]).set_index(column)["Audit Note"]
    return source.assign(**{"Audit Note": source[RECO_ROW_ID_COLUMN].map(notes).fillna("")}).drop(columns=RECO_ROW_ID_COLUMN)


def _conso_annotations(books: pd.DataFrame, superseded_by: dict[int, int]) -> dict[int, dict]:
    annotations = {
        row["_8a_source_index"]: {
            **row,
            "Match Status": "In 8A, Not in 2B" if row.get("Match Status") == STATUS_BOOKS_ONLY else row.get("Match Status"),
        }
        for row in books.to_dict("records") if "_8a_source_index" in row
    }
    for original, revision in superseded_by.items():
        annotations[original] = {
            "Match Status": "Superseded by amendment",
            "Matched To": annotations.get(revision, {}).get("Matched To"),
        }
    return annotations


def _effective_8a_export(books: pd.DataFrame) -> pd.DataFrame:
    """Keep effective documents for source-only sheets in the workbook."""
    columns = (*SOURCE_COLUMNS, "source", "Document type", "8A Amendment Status", "Match Status", "Matched To", "Audit Note")
    display_names = {name: label for name, label in SOURCE_COLUMNS.items() if name.startswith("8A ")}
    return books.loc[:, [name for name in columns if name in books]].rename(
        columns={**display_names, "source": "Document Category"},
    )


def _append_summary(
    path: Path, full: pd.DataFrame, workbook: EightAWorkbook, *,
    identity: ClientIdentity | None = None, excel_formatting: RecoExcelFormatting = RecoExcelFormatting(),
    annotations: dict[int, dict] | None = None, itc_comparison: dict | None = None,
    draft_8a: tuple[DraftTable8A | None, str] = (None, ""),
) -> None:
    book = load_workbook(path, rich_text=True)
    annual_summary_sections(book, workbook, identity=identity, excel_formatting=excel_formatting, annotations=annotations,
                            itc_comparison=itc_comparison, draft_8a=draft_8a)
    save_export(book, path, 'reco', previous=path)
    book.close()


def annual_summary_sections(
    book, workbook: EightAWorkbook, *, identity: ClientIdentity | None = None,
    excel_formatting: RecoExcelFormatting = RecoExcelFormatting(), annotations: dict[int, dict] | None = None,
    itc_comparison: dict | None = None, draft_8a: tuple[DraftTable8A | None, str] = (None, ""),
    existing_conso=None, context: str = "", portal_links: list[str] | None = None,
) -> None:
    """Fill the annual Summary in an open workbook.

    ``existing_conso`` is an 8A Conso the caller already wrote from the same rows and annotations (the GSTR-9
    working paper); ``portal_links`` then fill the portal row instead of a separately read draft PDF."""
    ws = book["Summary"]
    amount_format = amount_number_format(
        negative_format=excel_formatting.negative_amount_format, negatives_in_red=excel_formatting.negative_amounts_in_red,
    )
    conso = existing_conso
    if "8A" in book.sheetnames:
        position = book.index(book["8A"])
        del book["8A"]
        if conso is None:
            conso = write_8a_conso(book, workbook.rows, annotations=annotations or {}, position=position, amount_format=amount_format)
        _link_effective_8a_summary(ws, book["full_reco"])
    if identity is not None:
        write_reco_summary_header(ws, identity, (), columns=ws.max_column, context=context or f"Financial year {workbook.fy}")
    if "unmatched" in book.sheetnames:
        unmatched = book["unmatched"]
        source_column = next(cell.column for cell in unmatched[1] if cell.value == "Source")
        for row in unmatched.iter_rows(min_row=2, min_col=source_column, max_col=source_column):
            if row[0].value == "Books":
                row[0].value = "8A"
    for old, new in (("In books, not in 2B", "In 8A, not in 2B"), ("In 2B, not in books", "In 2B, not in 8A")):
        if old in book.sheetnames:
            book[old].title = new
    comparison_row = next(cell.row for cell in ws["A"] if str(cell.value).startswith("Particulars /"))
    if comparison_row > 3:
        _write_annual_sections(ws, book, conso, workbook, comparison_row=comparison_row, amount_format=amount_format,
                               eight_a_available=bool(itc_comparison and itc_comparison["eight_a"]), draft_8a=draft_8a,
                               portal_links=portal_links)


def _write_annual_sections(ws, book, conso, workbook: EightAWorkbook, *, comparison_row: int, amount_format: str,
                           eight_a_available: bool, draft_8a: tuple[DraftTable8A | None, str] = (None, ""),
                           portal_links: list[str] | None = None) -> None:
    """Fill sections 1, 2 and 4 around the shared matching table; every figure is a formula."""
    rows = {str(cell.value).strip().lower(): cell.row for cell in ws["A"] if cell.value}
    write_itc_comparison(ws, conso, book[TWO_B_SHEET], _ITC_COMPARISON_ROW, available=eight_a_available,
                         comparison_row=comparison_row, amount_format=amount_format)
    actual_totals = _portal_total_formulas(conso)
    append_8a_portal_validation(ws, conso, workbook.rows, actual_totals, amount_format,
                                comparison_row=comparison_row, first_row=_PORTAL_CHECK_ROW,
                                input_template=rows["itc flagged available in 2b (excl rcm)"],
                                title="2. Table 8A file vs portal screen")
    if actual_totals and portal_links:
        ws.cell(_PORTAL_ENTERED_ROW, 1, "Draft GSTR-9 PDF Table 8A (from 8A Check)")
        for column, formula in enumerate(portal_links, 3):
            ws.cell(_PORTAL_ENTERED_ROW, column, formula)
    elif actual_totals:
        _fill_portal_8a_from_draft(ws, *draft_8a, generated=workbook.generated)
    ws.cell(comparison_row + 1, 1, "3. Document matching (8A vs 2B)")
    eight_a_only, two_b_only = rows["in 8a, not in 2b"], rows["in 2b, not in 8a"]
    write_unmatched_explained(ws, book["full_reco"], two_b_only + 2, eight_a_only_row=eight_a_only,
                              two_b_only_row=two_b_only, comparison_row=comparison_row, amount_format=amount_format)


def _fill_portal_8a_from_draft(ws, draft: DraftTable8A | None, reason: str, *, generated) -> None:
    """Pre-fill the editable 'Portal Table 8A' row from a confirmed draft, with its source on the free row below."""
    if draft is not None:
        for column, value in enumerate(draft.heads, 3):
            ws.cell(_PORTAL_ENTERED_ROW, column, value)
        reason = draft_source_note(draft, generated)
    if reason:
        ws.cell(_PORTAL_SOURCE_ROW, 1, reason)
        ws.merge_cells(start_row=_PORTAL_SOURCE_ROW, start_column=1, end_row=_PORTAL_SOURCE_ROW, end_column=7)


def _portal_total_formulas(conso) -> list[str]:
    if conso is None:
        return []
    columns = [cell.column for cell in conso[3] if cell.value in ACTUAL_TAX_HEADS]
    return [
        f"'{SHEET_NAME}'!${get_column_letter(column)}$1" for column in columns
        if conso.cell(1, column).data_type == "f"
    ]


def _link_effective_8a_summary(summary, full_reco) -> None:
    """Keep the comparison Summary on the effective document rows."""
    headers = {cell.value: cell.column_letter for cell in full_reco[1]}
    effective_row = next(row for row in summary.iter_rows(min_col=1, max_col=1) if row[0].value == "ITC as per 8A")
    index = effective_row[0].row
    summary.cell(index - 1, 1, "5. 2B ITC classification (reference)")
    summary.cell(index, 1, "8A full document tax (effective)")

    def source_range(head: str) -> str:
        column = headers[f"8A {head}"]
        return f"'full_reco'!${column}$2:${column}${max(2, full_reco.max_row)}"

    summary.cell(index, 2, f"=COUNT({source_range('IGST')})")
    for column, head in enumerate(TAX_HEADS[:3], 3):
        summary.cell(index, column, f"=SUM({source_range(head)})")
    summary.cell(index, 6, f"=SUM(C{index}:E{index})+SUM({source_range('Cess')})")


def _cancel(callback):
    if callback and callback(): raise asyncio.CancelledError("Reconciliation cancelled")


def _date_key(value: object) -> str:
    parsed = pd.to_datetime(value, dayfirst=True, errors="coerce")
    return parsed.strftime("%Y-%m-%d") if pd.notna(parsed) else ""


def _effective_8a_amendment(row: dict, originals: list[dict]) -> dict:
    """Report separately the considered credit carried by each linked portal record."""
    family = AMENDMENT_FAMILIES.get(row.get("source"))
    candidates = [original for original in originals if family and original.get("source") == family
                  and original.get("Supplier GSTIN") == row.get("Supplier GSTIN")
                  and str(original.get("Invoice number") or "").strip().upper() == str(row.get("Original document number") or "").strip().upper()
                  and (not row.get("Original document date")
                       or _date_key(original.get("Invoice Date")) == _date_key(row.get("Original document date")))]
    if len(candidates) != 1:
        return {**row, "8A Amendment Status": "Amendment reference not resolved"}
    result = dict(row, **{"8A Original 2B Period": candidates[0].get("8A 2B Period")})
    for head in TAX_HEADS:
        actual = f"Actual 8A {head}"
        result[f"8A Amendment Adjustment {head}"] = float(row.get(actual) or 0)
        result[f"8A Original Considered {head}"] = float(candidates[0].get(actual) or 0)
    return result
