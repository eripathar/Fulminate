"""Formula-based HSN checks for the existing GSTR-1 workbook."""
from __future__ import annotations

from datetime import datetime
from decimal import Decimal, InvalidOperation

from openpyxl.formatting.rule import FormulaRule
from openpyxl.styles import Font, PatternFill
from openpyxl.utils import get_column_letter

from Application.processing.exporters.returns.gstr1_conso_rows import AMENDMENT_SHEET, display_period
from Application.processing.exporters.returns.gstr1_hsn_comparison import SOURCE_TOLERANCE, write_hsn_comparison
from Application.processing.parsers.gstr1_hsn import hsn_entries

RATE_TOLERANCE = 1
HEADERS = (
    "Rate check", "Source Type",
    "GSTR-1 Taxable", "GSTR-1 IGST", "GSTR-1 CGST", "GSTR-1 SGST", "GSTR-1 Cess",
    "Taxable Difference", "IGST Difference", "CGST Difference", "SGST Difference",
    "Cess Difference", "Source Check",
)
_AMOUNTS = ("txval", "iamt", "camt", "samt", "csamt", "rt", "nil_amt", "expt_amt", "ngsup_amt")
_MAPPED = {"b2b", "b2cs", "b2cl", "nil"}
_NON_SUPPLY = {"hsn", "doc_issue", "doc_det"}
_AMENDMENT_FIELDS = {"Period", "Section", "Rate", "Status", "Values", "Taxable Value", "IGST", "CGST", "SGST", "Cess"}
_NIL_TYPES = {"B2B": ("INTRAB2B", "INTRB2B"), "B2C": ("INTRAB2C", "INTRB2C")}


def _number(value: object) -> bool:
    if value is None or value == "" or isinstance(value, bool):
        return False
    try:
        return Decimal(str(value)).is_finite()
    except (InvalidOperation, ValueError):
        return False


def _invalid_values(value: object) -> bool:
    if isinstance(value, list):
        return any(_invalid_values(item) for item in value)
    if not isinstance(value, dict):
        return False
    if any(key in value and not _number(value[key]) for key in _AMOUNTS):
        return True
    # A transaction's item detail must have an explicit rate and taxable value.
    if "itm_det" in value and (not isinstance(value["itm_det"], dict) or
                               any(not _number(value["itm_det"].get(k)) for k in ("rt", "txval"))):
        return True
    return any(_invalid_values(item) for item in value.values())


def _period_flags(payload: dict) -> tuple[bool, bool, bool]:
    hsn = payload.get("hsn", {})
    entries = hsn_entries(payload)
    invalid_hsn = not isinstance(hsn, dict) or any(
        not _number(row.get("rt")) or not _number(row.get("txval")) or _invalid_values(row)
        for _, row in entries
    )
    if isinstance(hsn, dict):
        invalid_hsn |= any(key in hsn and (not isinstance(hsn[key], list) or any(not isinstance(row, dict) for row in hsn[key]))
                           for key in ("data", "hsn_b2b", "hsn_b2c"))
    invalid_source = any(_invalid_values(payload.get(key)) for key in _MAPPED)
    for section in ("b2b", "b2cl"):
        groups = payload.get(section, [])
        if not isinstance(groups, list):
            invalid_source = True
            continue
        for group in groups:
            if not isinstance(group, dict) or not isinstance(group.get("inv", []), list):
                invalid_source = True
                continue
            for invoice in group.get("inv", []):
                if not isinstance(invoice, dict) or not isinstance(invoice.get("itms", []), list):
                    invalid_source = True
                    continue
                items = invoice.get("itms", [])
                if not items:
                    if section == "b2cl" or any(not _number(invoice.get(k)) for k in ("rt", "txval")):
                        invalid_source = True
                elif any(not isinstance(item, dict) or not isinstance(item.get("itm_det"), dict) or
                         any(not _number(item["itm_det"].get(k)) for k in ("rt", "txval")) for item in items):
                    invalid_source = True
    if not isinstance(payload.get("b2cs", []), list) or not isinstance(payload.get("nil", {}), dict):
        invalid_source = True
    for row in payload.get("b2cs", []) if isinstance(payload.get("b2cs", []), list) else []:
        if not isinstance(row, dict) or any(not _number(row.get(key)) for key in ("rt", "txval")):
            invalid_source = True
    nil = payload.get("nil", {})
    nil_rows = nil.get("inv", []) if isinstance(nil, dict) else []
    known_nil = {item for values in _NIL_TYPES.values() for item in values}
    if not isinstance(nil_rows, list) or any(not isinstance(row, dict) or str(row.get("sply_ty", "")).upper() not in known_nil for row in nil_rows):
        invalid_source = True
    other = any(key.lower() not in _MAPPED | _NON_SUPPLY | {"b2csa"} and isinstance(value, (list, dict)) and bool(value)
                for key, value in payload.items())
    return invalid_hsn, invalid_source, other


def _amendment_ranges(workbook) -> dict[str, str]:
    if AMENDMENT_SHEET not in workbook:
        return {}
    audit = workbook[AMENDMENT_SHEET]
    header = next((r for r in (1, 2) if audit.cell(r, 1).value == "Values"), None)
    if header is None or audit.max_row <= header:
        return {}
    columns = {cell.value: get_column_letter(cell.column) for cell in audit[header]}
    if not _AMENDMENT_FIELDS.issubset(columns):
        return {}
    return {name: f"'{AMENDMENT_SHEET}'!${col}${header + 1}:${col}${audit.max_row}" for name, col in columns.items()}


def _unknown_amendment_rate(entries: object) -> bool:
    if not isinstance(entries, list):
        return True
    for entry in entries:
        items = entry.get("itms", [entry]) if isinstance(entry, dict) else None
        if not isinstance(items, list) or not items or any(
            not isinstance(item, dict) or not _number(item.get("rt")) for item in items
        ):
            return True
    return False


def add_hsn_validation(workbook, raw_by_period: dict, all_rows: dict, export_rows: dict) -> str:
    """Append checks without overwriting unrelated HSN cells; return a safe warning."""
    if "HSN" not in workbook.sheetnames or "GSTR1_Conso" not in workbook.sheetnames:
        return "HSN or source sheet is missing; checks skipped."
    sheet, source = workbook["HSN"], workbook["GSTR1_Conso"]
    header = next((r for r in (1, 2, 3) if sheet.cell(r, 1).value == "Month"), None)
    source_header = next((r for r in (1, 2, 3) if source.cell(r, 1).value == "Period"), None)
    if not header or not source_header:
        return "Unrecognized workbook layout; checks skipped."
    if [sheet.cell(header, col).value for col in range(1, 13)] != [
        "Month", "HSN Type", "HSN Code", "UQC", "Quantity", "Rate", "Taxable Value", "IGST", "CGST", "SGST", "Cess", "Description"
    ]:
        return "Unrecognized HSN columns; checks skipped."
    for col, title in enumerate(HEADERS, 13):
        if sheet.cell(header, col).value not in (None, "", title):
            return "HSN validation columns contain unrelated data; checks skipped."
        if sheet.cell(header, col).value in (None, "") and any(sheet.cell(r, col).value is not None for r in range(header + 1, sheet.max_row + 1)):
            return "HSN validation columns contain unrelated data; checks skipped."
    if all(sheet.cell(header, col).value == title for col, title in enumerate(HEADERS, 13)):
        return ""
    headers = {str(c.value): get_column_letter(c.column) for c in source[source_header] if c.value is not None}
    required = {"Period", "Section", "Supply Type", "Taxable Value", "IGST", "CGST", "SGST", "Cess", "Nil Rated", "Exempted"}
    if not required.issubset(headers):
        return "Source columns required for HSN checks are missing; checks skipped."
    first, end = header + 1, sheet.max_row
    src_first, src_end = source_header + 1, max(source_header + 1, source.max_row)
    def sr(name: str) -> str:
        col = headers[name]
        return f"'GSTR1_Conso'!${col}${src_first}:${col}${src_end}"
    def hr(col: str) -> str:
        return f"${col}${first}:${col}${max(first, end)}"
    # Omitted rows contain only zero measures, but their existence still matters.
    retained = {id(row) for row in export_rows.get("GSTR1_Conso", [])}
    omitted = [row for row in all_rows.get("GSTR1_Conso", []) if id(row) not in retained]
    helper = {}
    if omitted:
        start = source.max_column + 1
        for offset, name in enumerate(("Period", "Section", "Rate", "Supply Type")):
            column = start + offset
            helper[name] = get_column_letter(column)
            source.cell(source_header, column, f"HSN helper {name}")
            source.column_dimensions[helper[name]].hidden = True
        for index, row in enumerate(omitted, src_first):
            for name, col in helper.items():
                value = display_period(row.get(name)) if name == "Period" else row.get(name)
                source[f"{col}{index}"] = value
    def omitted_range(name: str) -> str:
        col = helper[name]
        return f"'GSTR1_Conso'!${col}${src_first}:${col}${src_first + len(omitted) - 1}"
    flags = {display_period(p): _period_flags(raw) for p, raw in raw_by_period.items()}
    non_gst_groups = {
        (display_period(row["Period"]), str(row["Supply Type"]).upper())
        for row in all_rows.get("GSTR1_Conso", [])
        if row["Section"] == "NIL" and row.get("Non-GST")
    }
    amendments_by_month = {
        display_period(p): _unknown_amendment_rate(raw["b2csa"])
        for p, raw in raw_by_period.items() if raw.get("b2csa")
    }
    amendment = _amendment_ranges(workbook) if amendments_by_month else {}
    for col, title in enumerate(HEADERS, 13):
        cell = sheet.cell(header, col, title)
        cell.fill = PatternFill("solid", fgColor="936C28" if col == 13 else "23607D")
        cell.font = Font(bold=True, color="FFFFFF")
        sheet.column_dimensions[get_column_letter(col)].width = 21 if col in (14, 25) else 17
    def write_checks(target, r, month, category, *, has_filed_hsn=True):
        detail_row = target is sheet
        category = category.upper()
        try:
            date = datetime.strptime(str(month), "%b %Y")
            allowed = {"B2B", "B2C"} if date >= datetime(2025, 5, 1) else {"COMBINED"}
        except ValueError:
            allowed = set()
        bad_hsn, bad_source, other = flags.get(month, (True, True, False))
        mapped = category in allowed and month in flags
        if detail_row:
            target.cell(r, 13, '="NO DATA"' if bad_hsn else f'=IF(COUNT(F{r}:J{r})=5,ROUND(ROUND(SUM(H{r}:J{r}),2)-ROUND(G{r}*F{r}/100,2),2),"NO DATA")')
            target.cell(r, 14, f'=IF(UPPER(TRIM(B{r}))="B2B","B2B",IF(UPPER(TRIM(B{r}))="B2C","B2C",IF(UPPER(TRIM(B{r}))="COMBINED","Combined","NOT MAPPED")))')
        categories = ("B2B", "B2C") if category == "COMBINED" else (category,)
        def criteria(section: str, supply: str | None = None) -> str:
            terms = [sr("Period"), f"$A{r}", sr("Section"), f'"{section}"']
            if section != "NIL" and "Rate" in headers:
                terms += [sr("Rate"), f"$F{r}"]
            if supply:
                terms += [sr("Supply Type"), f'"{supply}"']
            return ",".join(terms)
        normal = ["B2B"] if "B2B" in categories else []
        if "B2C" in categories:
            normal += ["B2CS", "B2CL"]
        nil_types = [t for cat in categories for t in _NIL_TYPES.get(cat, ())]
        rate_guard = f'$F{r}=0' if "Rate" not in headers else "TRUE"
        counts = [f'IF({rate_guard},COUNTIFS({criteria(section)}),0)' for section in normal]
        counts += [f'IF($F{r}=0,COUNTIFS({criteria("NIL", t)}),0)' for t in nil_types]
        if omitted:
            base = f'{omitted_range("Period")},$A{r},{omitted_range("Section")}'
            counts += [f'COUNTIFS({base},"{section}",{omitted_range("Rate")},$F{r})' for section in normal]
            counts += [f'IF($F{r}=0,COUNTIFS({base},"NIL",{omitted_range("Supply Type")},"{t}"),0)' for t in nil_types]
        amendment_criteria = ""
        review_amendment = "FALSE"
        if "B2C" in categories and month in amendments_by_month:
            if amendment:
                month_criteria = f'{amendment["Period"]},$A{r},{amendment["Section"]},"B2CSA"'
                group_criteria = f'{month_criteria},{amendment["Rate"]},$F{r}'
                amendment_criteria = f'{group_criteria},{amendment["Values"]},"Difference",{amendment["Status"]},"Matched"'
                counts.append(f"COUNTIFS({amendment_criteria})")
                review_amendment = (
                    f'OR(COUNTIFS({month_criteria})=0,COUNTIFS({group_criteria},{amendment["Status"]},"Unresolved")>0)'
                )
            if not amendment or amendments_by_month[month]:
                review_amendment = "TRUE"
        count = "+".join(counts) or "0"
        for out, source_name, hcol, diff in ((15,"Taxable Value","G",20),(16,"IGST","H",21),(17,"CGST","I",22),(18,"SGST","J",23),(19,"Cess","K",24)):
            terms = [f'IF({rate_guard},SUMIFS({sr(source_name)},{criteria(s)}),0)' for s in normal]
            if source_name == "Taxable Value":
                terms += [f'IF($F{r}=0,SUMIFS({sr("Nil Rated")},{criteria("NIL", t)})+SUMIFS({sr("Exempted")},{criteria("NIL", t)}),0)' for t in nil_types]
            if amendment_criteria:
                terms.append(f"SUMIFS({amendment[source_name]},{amendment_criteria})")
            total = "+".join(terms) or "0"
            letter = get_column_letter(out)
            valid_total = f"ISNUMBER(F{r})" if review_amendment == "FALSE" else f"AND(ISNUMBER(F{r}),NOT({review_amendment}))"
            target.cell(r, out, f'=IF({valid_total},{total},"")')
            group = f'SUMIFS({hr(hcol)},{hr("A")},$A{r},{hr("B")},$B{r},{hr("F")},$F{r})' if detail_row else f"{hcol}{r}"
            target.cell(r, diff, f'=IF(ISNUMBER({letter}{r}),ROUND({letter}{r}-{group},2),"")')
        invalid = bad_hsn or bad_source or not mapped
        if "Rate" not in headers:
            # Omitted Rate means every retained source rate is zero.
            invalid = invalid or any(row.get("Rate") not in (0, 0.0, None, "") for row in export_rows.get("GSTR1_Conso", []))
        checks = ",".join(f"ABS({col}{r})" for col in ("T", "U", "V", "W", "X"))
        mismatch_status = '"MISMATCH"'
        if amendment_criteria:
            # A verified Table 10 delta does not prove that the HSN summary includes it.
            # Keep the adjusted figures visible, but review an unexplained gap on that basis.
            delta_checks = ",".join(
                f'SUMIFS({amendment[name]},{amendment_criteria})<>0'
                for name in ("Taxable Value", "IGST", "CGST", "SGST", "Cess")
            )
            mismatch_status = f'IF(OR({delta_checks}),"REVIEW NEEDED","MISMATCH")'
        status = f'IF(MAX({checks})>{SOURCE_TOLERANCE},{mismatch_status},"OK")'
        invalid_group = "+".join(
            f'SUMPRODUCT(--({hr("A")}=$A{r}),--({hr("B")}=$B{r}),--({hr("F")}=$F{r}),--(NOT(ISNUMBER({hr(col)}))))'
            for col in ("G", "H", "I", "J", "K")
        ) if detail_row else "0"
        invalid_source_terms = []
        for section in normal:
            filters = f'--({sr("Period")}=$A{r}),--({sr("Section")}="{section}")'
            if "Rate" in headers:
                invalid_source_terms.append(f'SUMPRODUCT({filters},--(NOT(ISNUMBER({sr("Rate")}))))')
            if "Rate" in headers:
                filters += f',--({sr("Rate")}=$F{r})'
            for name in ("Taxable Value", "IGST", "CGST", "SGST", "Cess"):
                invalid_source_terms.append(f'IF({rate_guard},SUMPRODUCT({filters},--(NOT(ISNUMBER({sr(name)})))),0)')
        for supply in nil_types:
            filters = f'--({sr("Period")}=$A{r}),--({sr("Section")}="NIL"),--({sr("Supply Type")}="{supply}")'
            for name in ("Nil Rated", "Exempted"):
                invalid_source_terms.append(f'IF($F{r}=0,SUMPRODUCT({filters},--(NOT(ISNUMBER({sr(name)})))),0)')
        invalid_source_formula = "+".join(invalid_source_terms) or "0"
        comparison = f'IF(({count})=0,"HSN ONLY",{status})'
        if not has_filed_hsn:
            comparison = status.replace('"MISMATCH"', '"OUTWARD ONLY"')
        if other:
            comparison = '"REVIEW NEEDED"'
        elif any((month, supply) in non_gst_groups for supply in nil_types):
            comparison = f'IF($F{r}=0,"REVIEW NEEDED",{comparison})'
        if review_amendment != "FALSE":
            comparison = f'IF({review_amendment},"REVIEW NEEDED",{comparison})'
        expected_month = str(month).replace('"', '""')
        formula = (f'=IF(OR($A{r}<>"{expected_month}",UPPER(TRIM($B{r}))<>"{category}",'
                   f'NOT(ISNUMBER(F{r})),COUNT(G{r}:K{r})<>5,({invalid_group})>0,'
                   f'({invalid_source_formula})>0),"NOT MAPPED",{comparison})')
        target.cell(r, 25, '="NOT MAPPED"' if invalid else formula)
        for col in (13,15,16,17,18,19,20,21,22,23,24):
            target.cell(r, col).number_format = '#,##0.00;[Red](#,##0.00);0.00'
    for r in range(first, end + 1):
        write_checks(sheet, r, sheet.cell(r, 1).value, str(sheet.cell(r, 2).value or ""))

    write_hsn_comparison(workbook, sheet, first, end, all_rows, write_checks)
    if end >= first:
        sheet.conditional_formatting.add(f"M{first}:M{end}", FormulaRule(formula=[f'AND(ISNUMBER(M{first}),ABS(M{first})>{RATE_TOLERANCE})'], fill=PatternFill("solid", fgColor="FCE7E4")))
        for col in ("Y",):
            for formula, color in ((f'{col}{first}="OK"', "E2F0D9"),
                                   (f'OR({col}{first}="RATE ISSUE",{col}{first}="MISMATCH")', "FCE7E4"),
                                   (f'AND({col}{first}<>"OK",{col}{first}<>"RATE ISSUE",{col}{first}<>"MISMATCH")', "FFF2CC")):
                sheet.conditional_formatting.add(f"{col}{first}:{col}{end}", FormulaRule(formula=[formula], fill=PatternFill("solid", fgColor=color)))
    for table in sheet.tables.values():
        table.ref = f"A{header}:Y{max(header + 1, end)}"
    workbook.calculation.fullCalcOnLoad = True
    workbook.calculation.forceFullCalc = True
    workbook.calculation.calcMode = "auto"
    return ""
