"""Build the standard Purchase-vs-2B request from a selected register."""
from Application.business_records.reco_operation_records import RecoOperationRequest
from Application.business_workflows.reco_request_workflow import build_reco_request


class TallyRegisterError(ValueError):
    """An input error safe to show to the caller."""


def _tally_voucher_sheet_is_notes(sheet, first_data_row, column):
    """Without a Note Type column, only a sheet made up entirely of note vouchers is a notes register."""
    from Application.processing.reco.purchase_2b.doc_types import OTHER, tally_note_type

    found_note = False
    for (value,) in sheet.iter_rows(min_row=first_data_row, min_col=column, max_col=column, values_only=True):
        if not str(value or "").strip():
            continue
        if tally_note_type(value) == OTHER:
            return False
        found_note = True
    return found_note


def find_tally_register_sheet(path, *, creditnotes=False, sheet_name=None, allow_changed_headers=False):
    """Recognize the report title and voucher headers together.

    With allow_changed_headers, a titled sheet whose headers changed is returned as (sheet, False)
    so the caller can map its columns; an exact match is (sheet, True).
    """
    from Application.processing.source_files.xlsx_workbook import XLSX_INPUT_SUFFIXES, open_xlsx

    if path.suffix.lower() not in XLSX_INPUT_SUFFIXES and not creditnotes:
        return (None, False) if allow_changed_headers else None
    titles = {f"gstr-{kind} reconciliation - voucher register" for kind in ("2a", "2b")}
    required = {"date", "particulars", "vch no.", "doc no."}
    matches = []
    changed = []
    saw_title = False
    with open_xlsx(path) as workbook:
        if sheet_name and sheet_name not in workbook.sheetnames:
            raise TallyRegisterError("Choose an available Tally worksheet.")
        for sheet in ([workbook[sheet_name]] if sheet_name else workbook):
            has_title = note_type = recognized = False
            for index, row in enumerate(sheet.iter_rows(max_row=30, max_col=50, values_only=True), 1):
                headers = [str(value or "").strip().casefold() for value in row]
                cells = set(headers)
                note_type = note_type or "note type" in cells
                if not has_title or not required <= cells:
                    has_title = has_title or bool(cells & titles)
                    continue
                if "note type" in cells:
                    is_notes = True
                else:
                    column = next((i for i, name in enumerate(headers, 1) if name in {"vch type", "voucher type"}), None)
                    if column is None:
                        continue
                    is_notes = _tally_voucher_sheet_is_notes(sheet, index + 1, column)
                # A notes register with a renamed Note Type column can still be mapped by the caller.
                recognized = is_notes or not creditnotes
                if is_notes == creditnotes:
                    matches.append(sheet.title)
                break
            if has_title and not recognized and (creditnotes or not note_type):
                changed.append(sheet.title)
            saw_title = saw_title or has_title
    if len(matches) > 1:
        raise TallyRegisterError("Multiple Tally worksheets match. Supply a workbook with just the intended Voucher Register sheet.")
    if matches:
        return (matches[0], True) if allow_changed_headers else matches[0]
    if allow_changed_headers and len(changed) > 1:
        raise TallyRegisterError("Multiple Tally worksheets match. Choose the intended Voucher Register sheet.")
    if allow_changed_headers and changed:
        return changed[0], False
    if saw_title or creditnotes:
        role = "credit/debit note" if creditnotes else "B2B"
        raise TallyRegisterError(f"Select a Tally {role} Voucher Register with its original report headers.")
    return (None, False) if allow_changed_headers else None


def inspect_tally_register_inputs(workbook, creditnotes, periods, *, b2b_sheet=None, cdn_sheet=None):
    """Resolve original Tally sheets and verify their reporting periods."""
    from Application.processing.reco.purchase_2b.tally_vouchers import inspect_tally_sheet

    sheet = find_tally_register_sheet(workbook, sheet_name=b2b_sheet)
    if sheet is None:
        if creditnotes is not None:
            raise TallyRegisterError("Use a Tally B2B Voucher Register with --tally-creditnotes.")
        return None, None, []
    notes_sheet = find_tally_register_sheet(creditnotes, creditnotes=True, sheet_name=cdn_sheet) if creditnotes else None
    contexts = [inspect_tally_sheet(workbook, sheet)]
    if creditnotes is not None:
        contexts.append(inspect_tally_sheet(creditnotes, notes_sheet))
    selected_periods = set(periods)
    if any(set(context.periods) - selected_periods for context in contexts):
        raise TallyRegisterError("Each Tally workbook must cover only the selected periods.")
    return sheet, notes_sheet, contexts


def inspect_supplied_tally_inputs(workbook, notes, periods, *, b2b_sheet=None, cdn_sheet=None,
                                  b2b_header_row=None, b2b_mapping=None, cdn_header_row=None, cdn_mapping=None):
    """File-only Tally inputs: accept changed headers and describe their columns for explicit mapping."""
    from Application.processing.reco.purchase_2b.tally_vouchers import inspect_tally_columns, inspect_tally_sheet

    sheet, exact = find_tally_register_sheet(workbook, sheet_name=b2b_sheet, allow_changed_headers=True)
    if sheet is None:
        if notes is not None:
            raise TallyRegisterError("Use a Tally B2B Voucher Register with --tally-creditnotes.")
        return None
    files = [("b2b", workbook, sheet, exact, b2b_header_row, b2b_mapping)]
    if notes is not None:
        notes_sheet, notes_exact = find_tally_register_sheet(
            notes, creditnotes=True, sheet_name=cdn_sheet, allow_changed_headers=True)
        files.append(("cdn", notes, notes_sheet, notes_exact, cdn_header_row, cdn_mapping))
    result = {"sheets": {}, "contexts": [], "columns": {}, "require_columns": False}
    for role, path, name, matched, header_row, mapping in files:
        context = inspect_tally_sheet(path, name, header_row)
        result["sheets"][role] = name
        result["contexts"].append(context)
        result["columns"][role] = inspect_tally_columns(path, name, header_row=header_row, column_mapping=mapping)
        # Exact original reports keep their established import; changed or mapped ones must be complete.
        result["require_columns"] |= not matched or header_row is not None or bool(mapping)
    if any(set(context.periods) - set(periods) for context in result["contexts"]):
        raise TallyRegisterError("Each Tally workbook must cover only the selected periods.")
    return result


def prepare_tally_register(root, folder, gstin, periods, workbook, creditnotes, settings, *,
                           store, gstr2b_paths=()):
    """Prepare attached Tally files through the same importer used by the app."""
    from Application.business_workflows.tally_import_workflow import import_tally_workbooks

    sheet, notes_sheet, contexts = inspect_tally_register_inputs(workbook, creditnotes, periods)
    if sheet is None:
        return None, ""
    if any(context.registration_gstin and context.registration_gstin != gstin for context in contexts):
        raise TallyRegisterError("Each Tally workbook must match the saved client's GSTIN.")

    imported = import_tally_workbooks(
        b2b_path=workbook, b2b_sheet=sheet, cdn_path=creditnotes, cdn_sheet=notes_sheet,
        gstin_folder=folder, ignore_reverse_charge=True, create_import=store.create,
    )
    import_ref = imported["import_ref"]
    request = build_purchase_request(
        root, folder, periods, workbook, None, settings, gstr2b_paths=gstr2b_paths,
        tally_import_ref=import_ref, tally_row_count=store.row_count,
    )
    return request.model_copy(update={"purchase_rows": store.load_rows(import_ref)}), imported["summary"]


def inspect_register(path, *, sheet_name=None, header_row=None, data_start_row=None, column_mapping=None):
    from Application.processing.reco.purchase_2b.register_mapping import inspect_purchase_source
    return inspect_purchase_source(path, sheet_name=sheet_name, header_row=header_row,
                                   column_mapping=column_mapping, include_column_samples=True,
                                   data_start_row=data_start_row)


def correct_register_mapping(path, current, response):
    from Application.processing.reco.purchase_2b.register_mapping import PURCHASE_MAPPING_COLUMNS

    sheet = response.get("sheet_name", current["sheet_name"])
    if sheet not in (current["sheet_names"] or [""]):
        raise ValueError("Choose a sheet from the sheet list.")
    if current.get("competing_sheets") and "sheet_name" not in response:
        raise ValueError("Choose the worksheet that contains the purchase register.")
    header = response.get("header_row", current["header_row"] if sheet == current["sheet_name"] else None)
    same_header = (sheet, header) == (current["sheet_name"], current["header_row"])
    base = current if same_header else inspect_register(path, sheet_name=sheet, header_row=header)
    if base.get("competing_header_rows") and "header_row" not in response:
        raise ValueError("Choose the header row that contains the column names.")
    changes = response.get("column_mapping") or {}
    if set(base.get("mapping_conflicts", ())) - changes.keys():
        raise ValueError("Choose a column for every field with competing suggestions.")
    first_row = response.get("data_start_row", base["data_start_row"])
    mapping = {**base["column_mapping"], **changes}
    if mapping.keys() - set(PURCHASE_MAPPING_COLUMNS):
        raise ValueError("Use a field name from the accepted fields.")
    return inspect_register(path, sheet_name=sheet, header_row=base["header_row"], data_start_row=first_row,
                            column_mapping={key: value for key, value in mapping.items() if value != 0})


def build_purchase_request(root, folder, periods, workbook, inspection, settings, *, gstr2b_paths=(),
                           tally_import_ref=None, tally_row_count=None, tally_rows=None, effective_settings=None):
    from Application.processing.reco.common.two_way_reco_settings import get_two_way_reco_setup_payload
    effective = effective_settings
    if effective is None:
        effective = get_two_way_reco_setup_payload(settings, "purchase_vs_2b")["effective_settings"]
    options = {}
    if inspection is not None and inspection["import_mode"] != "legacy":
        if inspection["import_mode"] == "incomplete":
            raise ValueError("Choose the required purchase register columns.")
        options = dict(purchase_sheet_name=inspection["sheet_name"],
                       purchase_header_row=inspection["header_row"],
                       purchase_data_start_row=inspection["data_start_row"],
                       purchase_column_mapping=inspection["column_mapping"])
    intent = RecoOperationRequest(
        reco_kind="purchase_vs_2b", base_dir=str(root), gstin_folder=folder, periods=list(periods),
        purchase_register_xlsx=None if tally_import_ref or tally_rows is not None else str(workbook),
        purchase_import_ref=tally_import_ref, purchase_rows=tally_rows or [],
        gstr2b_paths=[str(path) for path in gstr2b_paths], algo_config=effective,
        match_tolerance=effective["pass1_tax_probable_tol"],
        taxable_tolerance=effective["pass1_taxable_probable_tol"],
        date_tolerance_days=effective["pass1_date_probable_tol_days"],
        fuzzy_threshold=effective["pass1_doc_number_probable_percent"] / 100,
        strip_leading_zeros=effective["cleanup_doc_ignore_leading_zeros"], **options,
    )
    request = build_reco_request(intent, download_dir=root, settings=settings, tally_row_count=tally_row_count or (lambda _: 0))
    return request.model_copy(update={"input_origin": "tally"}) if tally_rows is not None else request


def build_supplied_purchase_request(
    root, workbook, returns, periods, effective, ignore_reverse_charge, *,
    notes=None, sheet_name=None, header_row=None, data_start_row=None, mapping=None,
    b2b_sheet=None, cdn_sheet=None, load_tally_rows=None, return_entries=None, input_details=None, allow_minimal=False,
    cdn_header_row=None, cdn_mapping=None,
):
    """Share file-only Purchase request assembly between the CLI and desktop runner."""
    from Application.processing.ingestion.gstr2b_files import inspect_gstr2b_json_file
    from Application.processing.reco.purchase_2b.tally_vouchers import load_tally_import

    if return_entries is None:
        return_entries = [inspect_gstr2b_json_file(path) for path in returns]
    identities = {item["gstin"] for item in return_entries if item["gstin"]}
    if (cdn_header_row is not None or cdn_mapping) and notes is None:
        raise ValueError("Supply the Tally credit/debit note register with its header row or mapping.")
    tally = inspect_supplied_tally_inputs(
        workbook, notes, periods, b2b_sheet=b2b_sheet, cdn_sheet=cdn_sheet,
        b2b_header_row=header_row, b2b_mapping=mapping, cdn_header_row=cdn_header_row, cdn_mapping=cdn_mapping,
    )
    tally_sheet = tally["sheets"]["b2b"] if tally else None
    notes_sheet = tally["sheets"].get("cdn") if tally else None
    books_contexts = tally["contexts"] if tally else []
    identities.update(item.registration_gstin for item in books_contexts if item.registration_gstin)
    if len(identities) > 1:
        raise ValueError("The supplied files identify different businesses.")
    warnings = []
    verified_books = bool(books_contexts) and all(item.registration_gstin for item in books_contexts)
    if input_details is not None:
        input_details["company_verified"] = verified_books
    if not verified_books:
        warnings.append("Could not verify the company GSTIN in the books. Check that these books belong to the business in the return.")
    if any(not item["gstin"] for item in return_entries):
        warnings.append("One or more returns have no company GSTIN to verify.")
    taxpayer = next(iter(identities), "")
    if tally_sheet:
        if input_details is not None:
            input_details["tally"] = {"b2b_sheet": tally_sheet, "cdn_sheet": notes_sheet,
                                      "periods": [list(context.periods) for context in books_contexts],
                                      "columns": tally["columns"]}
        if effective["purchase_reco_preserve_original_books_import"]:
            raise ValueError("purchase_reco_preserve_original_books_import is unavailable for Tally registers.")
        if sheet_name or data_start_row:
            raise ValueError("Tally Voucher Registers choose their sheet with the Tally sheet option and find their own data rows.")
        incomplete = {role: item for role, item in tally["columns"].items() if item["missing_fields"]}
        if tally["require_columns"] and incomplete:
            if input_details is not None:
                input_details["tally_mapping"] = incomplete
                return None, warnings
            missing = "; ".join(f"{role}: {', '.join(item['missing_fields'])}" for role, item in incomplete.items())
            raise ValueError(f"Map the Tally Voucher Register columns. Missing {missing}.")
        tally_input = dict(
            b2b_path=workbook, b2b_sheet=tally_sheet, cdn_path=notes, cdn_sheet=notes_sheet,
            ignore_reverse_charge=ignore_reverse_charge,
        )
        # Only changed or mapped reports pass extra options, so existing loaders keep their signature.
        if tally["require_columns"]:
            tally_input.update(b2b_header_row=header_row, b2b_mapping=mapping, cdn_header_row=cdn_header_row,
                               cdn_mapping=cdn_mapping, require_columns=True)
        if load_tally_rows is None:
            rows, _, _ = load_tally_import(**tally_input)
            tally_rows = rows.to_dict("records")
        else:
            tally_rows = load_tally_rows(**tally_input)
        request = build_purchase_request(
            root, taxpayer, periods, workbook, None, {}, gstr2b_paths=returns, tally_rows=tally_rows,
            effective_settings=effective,
        )
    else:
        inspected = inspect_register(
            workbook, sheet_name=sheet_name, header_row=header_row,
            data_start_row=data_start_row, column_mapping=mapping,
        )
        if input_details is not None:
            input_details["inspection"] = inspected
            if inspected["requires_mapping_review"] or (
                inspected["import_mode"] != "normal" and not (inspected["import_mode"] == "minimal" and allow_minimal)
            ):
                return None, warnings
        if inspected["import_mode"] == "incomplete":
            missing = ", ".join(inspected["missing_normal_fields"])
            raise ValueError(f"Check --sheet, --header-row or --mapping. Missing register fields: {missing}.")
        request = build_purchase_request(
            root, taxpayer, periods, workbook, inspected, {}, gstr2b_paths=returns, effective_settings=effective,
        )
    return request, warnings
