"""Group-level Table 12 comparisons, including buckets missing from HSN."""
from __future__ import annotations

from collections import defaultdict
from datetime import datetime

from openpyxl.styles import Font, PatternFill
from openpyxl.utils import get_column_letter

from Application.processing.exporters.returns.gstr1_conso_rows import HSN_SHEET, MAIN_SHEET, display_period


HSN_COMPARISON_SHEET = "HSN_Comparison"
SOURCE_TOLERANCE = 0.05
POSSIBLE_OFFSET_TOLERANCE = 1
RATE_CONFLICT = "HSN rate conflict"
ALLOCATION_CONFLICT = "B2B/B2C allocation conflict"
_MEASURES = ("Taxable", "IGST", "CGST", "SGST", "Cess")
_DIFF_COLUMNS = ("T", "U", "V", "W", "X")
_HEADERS = (
    "Month", "HSN group", "Status", "Finding", "Counterpart", "Rate",
    *(f"HSN {name}" for name in _MEASURES), "HSN bucket", None, None,
    *(f"Outward {name}" for name in _MEASURES),
    *(f"Outward less HSN {name}" for name in _MEASURES), "Source Check",
    *(f"Paired residual {name}" for name in _MEASURES),
    "Exact candidate", "Possible candidate", "Confirmed counterpart", "Eligible row",
)


def _outward_keys(rows):
    for row in rows:
        section = row["Section"]
        if section not in {"B2B", "B2CS", "B2CL", "NIL", "B2CSA"}:
            continue
        period = datetime.strptime(row["Period"], "%m%Y")
        if period < datetime(2025, 5, 1):
            group = "Combined"
        elif section == "NIL":
            group = str(row["Supply Type"]).upper()[-3:]
            if group not in {"B2B", "B2C"}:
                continue
        else:
            group = "B2B" if section == "B2B" else "B2C"
        yield display_period(row["Period"]), group, 0 if section == "NIL" else row["Rate"]


def _partner_formula(row, first, last, tolerance):
    eligible = f"$AH${first}:$AH${last}"
    taxable = f"$T${first}:$T${last}"
    sign = f'IF(T{row}>0,"<0",">0")'
    criteria = [f'{eligible},">0"', f"{taxable},{sign}"]
    for col in _DIFF_COLUMNS:
        cells = f"${col}${first}:${col}${last}"
        criteria.extend((
            f'{cells},">="&ROUND(-{col}{row}-{tolerance},2)',
            f'{cells},"<="&ROUND(-{col}{row}+{tolerance},2)',
        ))
    arguments = ",".join(criteria)
    return (
        f'=IF(AND(AH{row}>0,T{row}<>0),'
        f'IF(COUNTIFS({arguments})=1,SUMIFS({eligible},{arguments}),0),0)'
    )


def _write_pair_checks(sheet, row, first, last):
    eligible = ",".join(f'Y{row}="{status}"' for status in ("MISMATCH", "HSN ONLY", "OUTWARD ONLY"))
    sheet[f"AH{row}"] = f'=IF(OR({eligible}),ROW(),0)'
    sheet[f"AE{row}"] = _partner_formula(row, first, last, SOURCE_TOLERANCE)
    sheet[f"AF{row}"] = _partner_formula(row, first, last, POSSIBLE_OFFSET_TOLERANCE)
    # Require reciprocal uniqueness so a single bucket cannot explain multiple gaps.
    exact = f'AND(AE{row}>0,INDEX($AE$1:$AE${last},MAX(1,AE{row}))=ROW())'
    possible = (
        f'AND(AF{row}>0,INDEX($AF$1:$AF${last},MAX(1,AF{row}))=ROW(),'
        f'INDEX($AE$1:$AE${last},MAX(1,AF{row}))=0)'
    )
    sheet[f"AG{row}"] = f'=IF({exact},AE{row},IF({possible},AF{row},0))'
    paired = f'AG{row}>0'
    counterpart = f'MAX(1,AG{row})'
    sheet[f"C{row}"] = (
        f'=IF({paired},IF(AG{row}=AE{row},"Mismatch","Review needed"),'
        f'IF(Y{row}="MISMATCH","Mismatch",IF(Y{row}="OK","Match","Review needed")))'
    )
    sheet[f"D{row}"] = (
        f'=IF({paired},IF(AG{row}<>AE{row},"Possible offset",'
        f'IF(B{row}=INDEX($B$1:$B${last},{counterpart}),"{RATE_CONFLICT}","{ALLOCATION_CONFLICT}")),'
        f'IF(Y{row}="OK","",Y{row}))'
    )
    sheet[f"E{row}"] = (
        f'=IF({paired},INDEX($B$1:$B${last},{counterpart})&" / "&'
        f'INDEX($F$1:$F${last},{counterpart})&"%","")'
    )
    for col, difference in enumerate(_DIFF_COLUMNS, start=26):
        sheet.cell(row, col, f'=IF({paired},ROUND({difference}{row}+INDEX(${difference}$1:${difference}${last},{counterpart}),2),"")')


def write_hsn_comparison(workbook, hsn, first, end, all_rows, write_source_checks):
    filed_rows = defaultdict(list)
    for row in range(first, end + 1):
        key = tuple(hsn.cell(row, col).value for col in (1, 2, 6))
        filed_rows[key].append(row)
    all_filed = {
        (display_period(row["Month"]), row["HSN Type"], row["Rate"])
        for row in all_rows.get(HSN_SHEET, [])
    }
    keys = filed_rows.keys() | all_filed | set(_outward_keys(all_rows.get(MAIN_SHEET, [])))
    if not keys:
        return

    sheet = workbook.create_sheet(HSN_COMPARISON_SHEET)
    sheet.append(_HEADERS)
    month_rows = defaultdict(list)
    for row, (month, group, rate) in enumerate(
        sorted(keys, key=lambda key: (datetime.strptime(key[0], "%b %Y"), str(key[1]), key[2])), start=2
    ):
        sheet.cell(row, 1, month)
        sheet.cell(row, 2, group)
        sheet.cell(row, 6, rate)
        period_rows = filed_rows.get((month, group, rate), [])
        has_filed_hsn = bool(period_rows) or (month, group, rate) in all_filed
        sheet.cell(row, 12, "Present" if has_filed_hsn else "Absent")
        for col in range(7, 12):
            letter = get_column_letter(col)
            value = 0
            if period_rows:
                ref = f"'{HSN_SHEET}'!"
                value = (
                    f'=SUMIFS({ref}${letter}${first}:${letter}${end},'
                    f'{ref}$A${first}:$A${end},A{row},'
                    f'{ref}$B${first}:$B${end},B{row},'
                    f'{ref}$F${first}:$F${end},F{row})'
                )
            sheet.cell(row, col, value)
        if period_rows:
            anchor = period_rows[0]
            for col in range(15, 26):
                cell = f"'{HSN_SHEET}'!{get_column_letter(col)}{anchor}"
                value = f'=IF(ISNUMBER({cell}),{cell},"")' if col < 25 else f"={cell}"
                sheet.cell(row, col, value)
        else:
            write_source_checks(sheet, row, month, group, has_filed_hsn=has_filed_hsn)
        month_rows[month].append(row)

    for rows in month_rows.values():
        for row in rows:
            _write_pair_checks(sheet, row, rows[0], rows[-1])
            for col in (*range(7, 12), *range(15, 25), *range(26, 31)):
                sheet.cell(row, col).number_format = '#,##0.00;[Red](#,##0.00);0.00'
    sheet.freeze_panes = "G2"
    sheet.auto_filter.ref = f"A1:AD{sheet.max_row}"
    for cell in sheet[1]:
        cell.font = Font(bold=True, color="FFFFFF")
        cell.fill = PatternFill("solid", fgColor="23607D")
        col = cell.column_letter
        sheet.column_dimensions[col].width = max(13, len(str(cell.value or "")) + 4)
        if col in {"M", "N", "Y", "AE", "AF", "AG", "AH"}:
            sheet.column_dimensions[col].hidden = True
