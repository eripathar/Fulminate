#!/usr/bin/env python3
"""Create a reusable GSTR-9 / GSTR-9C working paper with supporting sheets.

Requires: openpyxl >= 3.1
Run: python GSTR9_9C_Template_Generator.py
Optional: python GSTR9_9C_Template_Generator.py --fy 2025-26 --out Client_GSTR9_9C.xlsx

 This is a working-paper template, not a GSTN upload utility.

Design: GSTN GSTR-9 offline tool v2.2 and FY 2025-26 GSTR-9C,
including changes notified under Notification 13/2025-Central Tax.
FY label is configurable; statutory content should be reviewed for other FYs.
"""
from __future__ import annotations
from Application.excel_metadata import company_name, save_export
from Application.processing.exporters.returns.gstr9_checkpoints import SHEET_NAME as ITC_SCENARIOS

import argparse
from bisect import bisect_right
import os
import re
from pathlib import Path
from textwrap import wrap

from openpyxl import Workbook, load_workbook
from openpyxl.comments import Comment
from openpyxl.formatting.rule import FormulaRule
from openpyxl.styles import Alignment, Border, Color, Font, PatternFill, Side
from openpyxl.utils import get_column_letter
from openpyxl.worksheet.datavalidation import DataValidation
from openpyxl.workbook.properties import CalcProperties

try:
    from openpyxl.cell.rich_text import CellRichText, TextBlock
    from openpyxl.cell.text import InlineFont
except ImportError:  # openpyxl 3.0 writes the same labels as plain text.
    CellRichText = None


# ------------------------------ Configuration ------------------------------ #
NAVY = "354150"           # 3B-consolidation-inspired deep slate
DARK = "243448"
SLATE = "546679"
SUBHEAD = "E9EDF2"
FORMULA = "F0F2F5"
INPUT = "EDF4FF"
WHITE = "FFFFFF"
INK = "263446"
MUTED = "677589"
BORDER = "CFD6DF"
STRIPE = "FAFBFC"
EXCEPTION = "FCE9E9"
RED = "AA2D38"
BLUE = "215BA5"
TEAL = "246F74"
MONEY = '#,##0.00########;[Red]-#,##0.00########;0.00'
QTY = '#,##0.000;[Red](#,##0.000);"-"'
PERCENT = '[>=0.01]0%;0.##%'
THIN = Side(style="hair", color=BORDER)

# Core row numbers deliberately align with the prior working workbook.  The
# text below contains statutory row descriptions ONLY, never client figures.
# Reporting notes follow Notification 05/2026–Central Tax, clauses 56–57:
# https://egazette.gov.in/WriteReadData/2026/277451.pdf
# Part V follows Notification 13/2025–Central Tax: https://egazette.gov.in/WriteReadData/2025/266218.pdf
# GSTN reporting and reconciliation FAQs:
# https://tutorial.gst.gov.in/downloads/news/combined_faq_on_gstr_9_and_9c_17122025.pdf
REPORTING_ANNOTATIONS_FROM_FY = "2025-26"

GSTR9_LINES = r"""
5|A|Supplies Made to unregistered person (B2C)
6|B|Supplies Made to registered person (B2B)
7|C|Zero rated supply (Export) on payment of tax (Except supplies to SEZ)
8|D|Supplies to SEZs on payment of tax
9|E|Deemed Export
10|F|Advances on which tax has been paid but invoice has not been issued (not covered under (A) to (E) above)
11|G|Inward supplies on which tax is to be paid on the reverse charge basis
12|G1|Supplies on which e-commerce operator is required to pay tax as per section 9(5) (including amendments, if any) [E-commerce operator to report]
13|H|Sub-total (A to G1)
14|I|Credit notes issued in respect of transactions specified in (B) to (E) above (-)
15|J|Debit notes issued in respect of transactions specified in (B) to (E) above (+)
16|K|Supplies / tax declared through Amendments (+)
17|L|Supplies / tax reduced through Amendments (-)
18|M|Sub total (I to L above)
19|N|Supplies and advances on which tax is to be paid (H + M) above
22|A|Zero rated supply (Export) without payment of tax
23|B|Supply to SEZs without payment of tax
24|C|Supplies on which tax is to be paid by the recipient on reverse charge
25|C1|Supplies on which tax is to be paid by e-commerce operators as per section 9(5)  [Supplier to report]
26|D|Exempted|May include nil-rated supplies
27|E|Nil rated|Optional – may be included in 5D
28|F|Non-GST supply (Includes no supply)|Report separately
29|G|Sub-total (A to F including C1)
30|H|Credit notes issued in respect of transactions specified in A to F above (-)|Optional – may be netted in respective supplies
31|I|Debit Notes issued in respect of transactions specified in A to F above (+)|Optional – may be netted in respective supplies
32|J|Supplies declared through Amendments (+)|Optional – may be netted in respective supplies
33|K|Supplies reduced through Amendments (-)|Optional – may be netted in respective supplies
34|L|Sub-Total (H to K above)
35|M|Turnover on which tax is not to be paid (G + L above)
36|N|Total turnover (4N + 5M − 4G − 4G1)
39|A|Total amount of input tax credit availed through FORM GSTR-3B|Sum total of Table 4A of FORM GSTR-3B — AUTOPOPULATED
40|A1|ITC of preceding FY availed in current FY, excluding Rules 37/37A reclaims|Refer previous FY Tables 8C & 13
41|A2|Net ITC of the financial year (A-A1)
42|B|Inward supplies (excluding imports and RCM; including SEZ services)
45|C|Inward supplies received from unregistered persons liable to reverse charge (other than B above) on which tax is paid & ITC availed
48|D|Inward supplies received from registered persons liable to reverse charge (other than B above) on which tax is paid and ITC availed
51|E|Import of goods (including supplies from SEZs)
53|F|Import of services (excluding inward supplies from SEZs)
54|G|Input Tax credit received from ISD
55|H|ITC reclaimed under the Act (separately from 6B)|Same-FY reclaims and earlier-FY Rule 37/37A reclaims
56|I|Sub-total (B to H above)
57|J|Difference (I - A2 above)
58|K|Transition Credit through TRAN-1 (including revisions if any)
59|L|Transition Credit through TRAN-2
60|M|Any other ITC availed but not specified above
61|N|Sub-total (K to M above)
62|O|Total ITC availed (I+N above)
65|A|As per Rule 37
66|A1|As per Rule 37A
67|A2|As per Rule 38
68|B|As per Rule 39
69|C|As per Rule 42
70|D|As per Rule 43
71|E|As per Section 17(5)
72|F|Reversal of TRAN-1 credit
73|G|Reversal of TRAN-2 credit
74|H1|Other reversals (pl. specify)
75|I|Total ITC reversed (7A to 7H1, including 7E)
76|J|Net ITC available for utilisation (6O − 7I)|May differ from GSTR-3B Table 4C
79|A|ITC as per GSTR-2B [Table 3(I) thereof]|FY {fy} documents from 19 months GSTR 2B
80|B|ITC as per sum total of 6(B) above
81|C|ITC on inward supplies (other than imports and inward supplies liable to reverse charge but includes services received from SEZs) received during the financial year but availed in the next financial year upto specified period.|First-time claims only; also report in Table 13
82|D|Difference [A-(B+C)]
83|E|ITC available but not availed
84|F|ITC available but ineligible
85|G|IGST paid on import of goods (including supplies from SEZ)
86|H|IGST credit availed on import of goods (as per 6(E) above)
87|H1|IGST Credit availed on Import of goods in next financial year|Also report in Table 13
88|I|Difference (8G − 8H − 8H1)
89|J|ITC available but not availed on imports (=8I)
90|K|Total ITC to be lapsed in current financial year (E + F + J)
94|A|Integrated tax
95|B|Central tax
96|C|State tax
97|D|Cess
98|E|Interest
99|F|Late Fees
100|G|Penalty
101|H|Other
104|10|Supplies / tax declared through Invoices/Debit Note/Amendments (+)
105|11|Supplies / tax declared through Amendments/Credit Note (-)
106|12|ITC of the financial year reversed in the next financial year
107|13|ITC of the financial year availed in the next financial year|Includes 8C, 8H1 and other applicable claims/reclaims; excludes Rule 37/37A reclaims
108||Turnover incl. subsequent-year changes (5N + 10 − 11)
111|A|Integrated Tax
112|B|Central  Tax
113|C|State Tax
114|D|Cess
115|E|Interest
118|A|Total Refund claimed
119|B|Total Refund sanctioned
120|C|Total Refund Rejected
121|D|Total Refund Pending
122|E|Total demand of taxes
123|F|Total taxes paid in respect of E above
124|G|Total demands pending out of E above
127|A|Supplies received from Composition taxpayers
128|B|Deemed supply under section 143
129|C|Goods sent on approval basis but not returned
"""

GSTR9C_LINES = r"""
3|A|Turnover (including exports) as per audited financial statements for the State / UT (For multi-GSTIN units under same PAN, the turnover shall be derived from the audited Annual Financial Statement)|GSTIN-wise turnover as per audited accounts
4|B|Unbilled revenue at the beginning of Financial Year|Optional – may be included in 5O
5|C|Unadjusted advances at the end of the Financial Year|Optional – may be included in 5O
6|D|Deemed Supply under Schedule I|Optional – may be included in 5O
7|E|Credit Notes issued after the end of the financial year but reflected in the annual return|Optional – may be included in 5O
8|F|Trade Discounts accounted for in the audited Annual Financial Statement but are not permissible under GST|Optional – may be included in 5O
9|G|Turnover from April 2017 to June 2017|Not applicable
10|H|Unbilled revenue at the end of Financial Year|Optional – may be included in 5O
11|I|Unadjusted Advances at the beginning of the Financial Year|Optional – may be included in 5O
12|J|Credit notes accounted for in the audited Annual Financial Statement but are not permissible under GST|Optional – may be included in 5O
13|K|Adjustments on account of supply of goods by SEZ units to DTA Units|Optional – may be included in 5O
14|L|Turnover for the period under composition scheme|Optional – may be included in 5O
15|M|Adjustments in turnover under section 15 and rules thereunder|Optional – may be included in 5O
16|N|Adjustments in turnover due to foreign exchange fluctuations|Optional – may be included in 5O
17|O|Adjustments in turnover due to reasons not listed above|May include adjustments under optional rows
18|P|Annual turnover after adjustments (A+B+C+D−E+F−G−H−I+J−K−L+M+N+O)
19|Q|Turnover as declared in Annual Return (GSTR9)|GSTR-9: 5N + 10 − 11
20|R|Un-Reconciled turnover (Q - P)
23|A|Reason number 1
26|A|Annual turnover after adjustments (from 5P above)
27|B|Value of Exempted, Nil Rated, Non-GST supplies, No-Supply turnover
28|C|Zero rated supplies without payment of tax
29|D|Supplies on which tax is to be paid by the recipient on reverse charge basis
30|D1|Supplies on which tax is to be paid by ecommerce operators as per section 9(5) [Supplier to report]
31|E|Taxable turnover (7A−7B−7C−7D−7D1)
32|F|Taxable turnover declared in GSTR-9 (4N−4G−4G1+10−11)
33|G|Unreconciled taxable turnover (F-E)
36|A|Reason number 1
40|A|
41|B|5% (RC)
42|B1|
43|C|
44|D|12% (RC)
45|E|
46|F|18% (RC)
47|G|
48|H|28% (RC)
49|H1|40%
50|H2|40% (RC)
51|I|
52|J|
53|K|
54|K1|Other rates
55|K2|Section 9(5) e-commerce supplies (ECO reports)
56|L|Interest
57|M|Late fee
58|N|Penalty
59|O|Others
60|P|Total amount to be paid as per tables above
61|Q|Total amount paid as declared in Annual Return (GSTR 9)
62|R|Un-reconciled payment of amount
65|A|Reason number 1
69|A|
70|A1|
71|B|
72|C|
73|D|
74|D1|
75|E|
76|F|
77|G|
78|G1|Others%
79|G2|Supplies on which e-commerce operator is required to pay tax as per section 9(5) (including amendments, if any) [E-commerce operator to report]
80|H|Interest
81|I|Late fee
82|J|Penalty
83|K|Others (Please specify)
84||Working subtotal — additional liability (not a GSTN table row)
86|A|ITC availed as per audited Annual Financial Statement for the State/ UT (For multi-GSTIN units under same PAN this should be derived from books of accounts)
87|B|ITC booked in earlier Financial Years claimed in current Financial year|Consider impact of GSTR-9 Table 6A1
88|C|ITC booked in current Financial Year to be claimed in subsequent Financial Years|Cross-check GSTR-9 Table 13
89|D|ITC availed as per audited financial statements or books of account
90|E|ITC claimed in Annual Return (GSTR9)|GSTR-9 Table 7J
91|F|Un-reconciled ITC
94|A|Reason number 1
98|A|Purchases
99|B|Freight / Carriage
100|C|Power and Fuel Costs
101|D|Imported goods (Including received from SEZ)
102|E|Rent and Insurance Expense
103|F|Goods lost, stolen, destroyed, written off or disposed of by way of gift or free samples
104|G|Royalties
105|H|Employee's Cost (Salaries, Wages, Bonus etc .)
106|I|Conveyance charges
107|J|Bank Charges
108|K|Entertainment charges
109|L|Stationery Expenses (including postage etc.)
110|M|Repair and Maintenance
111|N|Other Miscellaneous expenses
112|O|Capital goods
113|P|Any other expense 1
114|Q|Any other expense 2
115|R|Total amount of eligible ITC availed (A to Qn)*
116|S|ITC claimed in Annual Return (GSTR9)
117|T|Un-reconciled ITC (S-R)*
120|A|Reason Number 1
124|A|Central Tax
125|B|State tax /UT tax
126|C|Integrated Tax
127|D|Cess
128|E|Interest
129|F|Penalty
134|A|5%
135|A1|6%
136|B|12%
137|C|18%
138|D|28%
139|D1|40%
140|E|3%
141|F|0.25%
142|G|0.10%
143|G1|Other rates
144|G2|Supplies on which e-commerce operator is required to pay tax as per section 9(5) (including amendments, if any) [E-commerce operator to report]
145|H|Input tax credit
146|I|Interest
147|J|Late Fee
148|K|Penalty
149|L|Any other amount paid for supplies not included in annual return (GSTR9)
150|M|Erroneous refund to be paid back)
151|N|Outstanding demands to be settled
156|A|Central Tax
157|B|State/UT Tax
"""

GSTR9_HEADINGS = {
    3: ("4", "Details of advances, inward and outward supplies on which tax is payable",
        "{fy} only; refer Tables 10 & 11 for spillovers"),
    20: ("5", "Details of outward supplies on which tax is not payable",
         "{fy} only; refer Tables 10 & 11 for spillovers"),
    37: ("6", "Details of input tax credit availed during the financial year"),
    63: ("7", "Details of input tax credit reversed and ineligible ITC", "Exclude reversals pertaining to earlier FYs !!!"),
    77: ("8", "Other ITC-related information"),
    91: ("9", "Details of tax paid as declared in returns filed during the financial year"),
    102: ("10–13", "Previous-year transactions declared in the next financial year",
          "April–October of next FY; returns furnished up to 30 November"),
    109: ("14", "Differential tax paid on account of Tables 10 and 11"),
    116: ("15", "Details of demands and refunds", "Optional"),
    125: ("16", "Composition purchases, deemed supplies and goods sent on approval", "Optional"),
    130: ("17", "HSN-wise summary of outward supplies"),
    155: ("18", "HSN-wise summary of inward supplies", "Optional"),
    179: ("19", "Late fee payable and paid"),
}

GSTR9C_HEADINGS = {
    2: ("5", "Reconciliation of gross turnover"),
    22: ("6", "Reasons for unreconciled difference in annual gross turnover"),
    25: ("7", "Reconciliation of taxable turnover"),
    35: ("8", "Reasons for unreconciled difference in taxable turnover"),
    38: ("9", "Reconciliation of rate-wise liability and amount payable thereon"),
    64: ("10", "Reasons for unreconciled payment of amount"),
    67: ("11", "Additional amount payable but not paid (due to Tables 6, 8 and 10)"),
    85: ("12", "Reconciliation of net input tax credit (ITC)"),
    93: ("13", "Reasons for unreconciled difference in ITC", "Explain ITC differences, including FY spillovers"),
    96: ("14", "Reconciliation of ITC declared in GSTR-9 with expenses", "Optional"),
    119: ("15", "Reasons for unreconciled difference in ITC (Table 14)"),
    122: ("16", "Tax payable on unreconciled ITC (reasons in Tables 13 and 15)"),
    131: ("V", "Additional liability due to non-reconciliation"),
    153: ("17", "Late fee payable and paid"),
}

HSN_AMOUNT_COLUMNS = "FHIJK"

GSTR9_TOTAL_ROWS = {13, 18, 19, 29, 34, 35, 36, 41, 56, 57, 61, 62, 75, 76,
                    80, 82, 86, 88, 89, 90, 108, 152, 177}
GSTR9C_TOTAL_ROWS = {18, 19, 20, 26, 31, 32, 33, 60, 61, 62, 84,
                     89, 90, 91, 115, 116, 117}
GSTR9_CHECK_CELLS = [f"K{r}" for r in range(94, 102)] + [f"F{r}" for r in range(111, 116)] + [f"L{r}" for r in list(range(132,152))+list(range(157,177))] + ["F181", "F182"]
GSTR9C_CHECK_CELLS = ["E20", "E33", "I61", "D91", "I117", "E62", "F62", "G62", "H62"] + [f"I{r}" for r in range(40,54)] + [f"F{r}" for r in range(156,159)]

# Fixed rate descriptors, not client amounts. For percentages stored as numbers,
# column C is formatted as a percentage and used in rate-check calculations.
RATES_9C = {
    40: 0.05, 41: "5% (RC)", 42: 0.06, 43: 0.12, 44: "12% (RC)",
    45: 0.18, 46: "18% (RC)", 47: 0.28, 48: "28% (RC)",
    49: "40%", 50: "40% (RC)", 51: 0.03, 52: 0.0025, 53: 0.001,
    69: 0.05, 70: 0.06, 71: 0.12, 72: 0.18, 73: 0.28,
    74: 0.40, 75: 0.03, 76: 0.0025, 77: 0.001,
}
RC_RATES = {41: 0.05, 44: 0.12, 46: 0.18, 48: 0.28, 49: 0.40, 50: 0.40}


def fill(hex_color: str) -> PatternFill:
    return PatternFill("solid", fgColor=hex_color)


def reporting_label_height(label: str) -> float:
    return 14 * sum(len(wrap(line, width=65)) for line in label.splitlines()) + 3


def emphasize_label(cell, lead: str, *runs: tuple[str, dict]) -> None:
    if CellRichText is None:
        cell.value = lead + "".join(text for text, _ in runs)
        return
    segments = [lead] if lead else []
    segments.extend(TextBlock(
        InlineFont(rFont=cell.font.name, sz=cell.font.sz, **style), text,
    ) for text, style in runs)
    cell.value = CellRichText(segments)


def label_rows(ws, source: str, fy: str) -> set[int]:
    """Write statutory codes and labels with applicable display notes."""
    annotate = fy >= REPORTING_ANNOTATIONS_FROM_FY
    annotated_rows = set()
    for line in source.strip().splitlines():
        r, code, description, *notes = line.split("|", 3)
        r = int(r)
        # The rate references added for the current working paper are display-only.
        if code and (description or annotate or source is not GSTR9C_LINES):
            cell = ws.cell(r, 2, int(code) if source is GSTR9_LINES and 104 <= r <= 107 else code)
            if source is GSTR9_LINES and 104 <= r <= 107:
                cell.number_format = "0"
        if description:
            if annotate and notes:
                separator = "\n" if source is GSTR9_LINES and 30 <= r <= 33 else " "
                description = f"{description}{separator}({notes[0].format(fy=fy)})"
                ws.row_dimensions[r].height = max(ws.row_dimensions[r].height, reporting_label_height(description))
                annotated_rows.add(r)
            ws.cell(r, 3, description)
    return annotated_rows


def frame(ws, *, last_row: int, last_col: int, fy: str) -> None:
    """Baseline typography, column proportions, print and navigation rules."""
    ws.sheet_view.showGridLines = False
    ws.sheet_properties.pageSetUpPr.fitToPage = True
    ws.sheet_properties.outlinePr.summaryBelow = True
    ws.sheet_properties.tabColor = SLATE if ws.title == "GSTR 9" else TEAL
    ws.sheet_view.zoomScale = 85
    ws.sheet_format.defaultRowHeight = 21
    ws.column_dimensions["A"].width = 3.1
    ws.column_dimensions["B"].width = 9.0
    ws.column_dimensions["C"].width = 71.0
    for letter in "DEFGHIJKL"[:last_col-3]:
        ws.column_dimensions[letter].width = 16.3
    if ws.title == "GSTR 9":
        ws.column_dimensions["J"].width = 16
        ws.column_dimensions["K"].width = 17
        ws.column_dimensions["L"].width = 16
    else:
        ws.column_dimensions["I"].width = 18
        ws.column_dimensions["J"].width = 17
    ws.freeze_panes = "D1" if ws.title == "GSTR 9" else "D3"
    ws.print_options.horizontalCentered = True
    ws.page_setup.orientation = "landscape"
    ws.page_setup.paperSize = ws.PAPERSIZE_A3
    ws.page_setup.fitToWidth = 1
    ws.page_setup.fitToHeight = 0
    ws.print_title_cols = "B:C"
    ws.print_area = f"B1:{get_column_letter(last_col)}{last_row}"
    ws.oddFooter.center.text = "Page &P of &N"
    ws.oddFooter.right.text = f"GSTR-9 / 9C  |  FY {fy}"
    ws.sheet_properties.pageSetUpPr.fitToPage = True

    for row in ws.iter_rows(min_row=1, max_row=last_row, min_col=2, max_col=last_col):
        for cell in row:
            cell.font = Font(name="Aptos", size=10, color=INK)
            cell.alignment = Alignment(vertical="center", horizontal="left" if cell.column <= 3 else "right")
            cell.border = Border(bottom=THIN)
            if cell.row > 2 and cell.row % 2 == 0:
                cell.fill = fill(STRIPE)
            if cell.column >= 4:
                cell.number_format = MONEY
        if row[0].row > 2:
            ws.row_dimensions[row[0].row].height = 22.5
    for r in range(3, last_row+1):
        ws.cell(r, 3).alignment = Alignment(vertical="center", wrap_text=True)
        ws.cell(r, 2).alignment = Alignment(vertical="center", horizontal="center")
    ws.print_options.gridLines = False


def set_section(ws, row: int, key: str, heading: str, last_col: str, note: str = "") -> None:
    """One strong, full-width statutory heading band per table."""
    ws.merge_cells(f"C{row}:{last_col}{row}")
    for cells in ws.iter_rows(min_row=row, max_row=row, min_col=2, max_col=ws[last_col + str(row)].column):
        for c in cells:
            c.fill = fill(NAVY)
            c.border = Border(bottom=Side(style="thin", color="90A0B0"))
            c.font = Font(name="Aptos", size=10, bold=True, color=WHITE)
    ws.cell(row, 2, str(key))
    ws.cell(row, 3, f"{heading}\n({note})" if note else heading)
    ws.cell(row, 2).alignment = Alignment(horizontal="center", vertical="center")
    ws.cell(row, 3).alignment = Alignment(horizontal="left", vertical="center", indent=1, wrap_text=True if note else None)
    ws.row_dimensions[row].height = 33 if note else 30


def set_colheads(ws, row: int, mapping: dict[str, str]) -> None:
    for col, value in mapping.items():
        c = ws[f"{col}{row}"]
        c.value = value
        c.fill = fill(SLATE)
        c.font = Font(name="Aptos", size=9, bold=True, color=WHITE)
        c.alignment = Alignment(horizontal="left" if col == "C" else "center",
                                vertical="center", wrap_text=True)
    ws.row_dimensions[row].height = 30


def mark_input(ws, coord: str, note: str | None = None) -> None:
    c = ws[coord]
    if c.data_type == "f":
        raise ValueError(f"Cannot mark a calculated cell as input: {ws.title}!{coord}")
    c.fill = fill(INPUT)
    c.font = Font(name="Aptos", size=10, color=BLUE)
    c.number_format = MONEY
    c.alignment = Alignment(horizontal="right", vertical="center")
    if note:
        c.comment = Comment(note, "Template guidance")


def mark_formula(ws, coord: str, formula: str, *, check: bool=False) -> None:
    if not formula.startswith("="):
        raise ValueError(f"Formula must begin with '=': {coord}")
    c = ws[coord]
    c.value = formula
    c.fill = fill(FORMULA)
    c.font = Font(name="Aptos", size=10, color=INK, bold=check)
    c.alignment = Alignment(horizontal="right", vertical="center")
    c.number_format = MONEY


def derived(ws, dest: str, expr: str, required: str | None=None, *, check=False) -> None:
    """Blank until relevant numeric inputs exist; 0 is a legitimate value."""
    if required is None:
        raise ValueError("Explicit numeric dependency range is mandatory")
    mark_formula(ws, dest, f'=IF(COUNT({required})=0,"",{expr})', check=check)


def total_row(ws, row: int, last_col: int, *, exception=False, keep_label_height=False) -> None:
    for col in range(2, last_col+1):
        c=ws.cell(row, col)
        if c.data_type == "f":
            c.fill = fill(FORMULA)
        elif c.fill.fgColor.rgb is None or c.fill.fgColor.rgb[-6:] != INPUT:
            c.fill = fill(SUBHEAD)
        c.font = Font(name="Aptos", size=10, bold=True,
                      color=BLUE if c.fill.fgColor.rgb and c.fill.fgColor.rgb[-6:] == INPUT else INK)
        c.border=Border(top=Side(style="thin", color="9EAAB7"),bottom=THIN)
    ws.row_dimensions[row].height = max(ws.row_dimensions[row].height, 25) if keep_label_height else 25


def add_exception_rules(ws, coords: list[str]) -> None:
    for ref in coords:
        c = ws[ref]
        # Exception only if the formula actually yields a numeric nonzero result.
        ws.conditional_formatting.add(ref, FormulaRule(
            formula=[f'AND(ISNUMBER({ref}),ABS({ref})>0.005)'],
            fill=fill(EXCEPTION), font=Font(name="Aptos", color=RED, bold=True)))


def add_validation(ws, ranges: list[str]) -> None:
    dv=DataValidation(type="decimal", operator="between",
                      formula1="-99999999999999", formula2="99999999999999",
                      allow_blank=True)
    dv.errorTitle = "Numeric amount required"
    dv.error = "Enter a number, or leave this cell blank."
    dv.showErrorMessage = True
    ws.add_data_validation(dv)
    for rng in ranges:
        dv.add(rng)


def blanksum(ws, col: str, row: int, src: str) -> None:
    start, end = src.split(":")
    rng = f"{col}{start}:{col}{end}"
    derived(ws, f"{col}{row}", f"SUM({rng})", rng)


def create_gstr9(ws, fy: str) -> None:
    annotate = fy >= REPORTING_ANNOTATIONS_FROM_FY
    frame(ws, last_row=186, last_col=12, fy=fy)
    annotated_rows = label_rows(ws, GSTR9_LINES, fy)
    ws.merge_cells("B1:H1")
    ws["B1"] = f"GSTR-9  |  ANNUAL RETURN  |  FY {fy}"
    ws["B1"].font=Font(name="Aptos Display", size=17, bold=True, color=WHITE)
    ws["B1"].fill=fill(DARK)
    ws["B1"].alignment=Alignment(vertical="center", indent=1)
    for row in ws["B1:H1"]:
        for c in row:c.fill=fill(DARK)
    ws.row_dimensions[1].height=39
    ws.merge_cells("B2:L2")
    ws["B2"]="BLUE  input   |   GREY  formula   |   RED  review difference   •   Currency: INR   •   Blank until populated"
    ws["B2"].font=Font(name="Aptos", size=9, color=MUTED, italic=True)
    ws.row_dimensions[2].height=25

    for r, (k, title, *notes) in GSTR9_HEADINGS.items():
        set_section(ws, r, k, title, "L" if r in (91,116,130,155) else "H", notes[0].format(fy=fy) if annotate and notes else "")

    standard={"B":"Ref", "C":"Particulars", "D":"Taxable value", "E":"CGST", "F":"SGST / UTGST", "G":"IGST", "H":"Cess"}
    for r in (4,21,103,126):set_colheads(ws,r,standard)
    set_colheads(ws,38,{"B":"Ref","C":"Details of ITC","D":"Nature","E":"CGST","F":"SGST / UTGST","G":"IGST","H":"Cess"})
    set_colheads(ws,64,{"B":"Ref","C":"Particulars","D":"CGST","E":"SGST / UTGST","F":"IGST","G":"Cess"}); set_colheads(ws,78,{"B":"Ref","C":"Particulars","E":"CGST","F":"SGST / UTGST","G":"IGST","H":"Cess"})
    set_colheads(ws,92,{"B":"Ref","C":"Description","D":"Tax payable","E":"Paid: cash","F":"ITC: CGST","G":"ITC: SGST","H":"ITC: IGST","I":"ITC: Cess","J":"Total paid","K":"Difference"})
    set_colheads(ws,110,{"B":"Ref","C":"Description","D":"Payable","E":"Paid","F":"Difference"})
    set_colheads(ws,117,{"B":"Ref","C":"Details","D":"CGST","E":"SGST / UTGST","F":"IGST","G":"Cess","H":"Interest","I":"Penalty","J":"Late fee / Others"})
    outward_description = "Description (Description is optional — leave out when pasting into the GST utility)" if annotate else "Description (optional — leave out when pasting into the GST utility)"
    set_colheads(ws,131,{"B":"HSN","C":outward_description,"D":"UQC","E":"Qty","F":"Taxable value","G":"Rate %","H":"CGST","I":"SGST / UTGST","J":"IGST","K":"Cess","L":"Rate check"})
    set_colheads(ws,156,{"B":"HSN","C":"Description" if annotate else "Description (working only)","D":"UQC","E":"Qty","F":"Taxable value","G":"Rate %","H":"CGST","I":"SGST / UTGST","J":"IGST","K":"Cess","L":"Rate check"})
    set_colheads(ws,180,{"B":"Ref","C":"Description","D":"Payable","E":"Paid","F":"Difference"})
    for r,code,label in [(181,"A","Central tax"),(182,"B","State / UT tax")]:
        ws.cell(r,2,code);ws.cell(r,3,label)
    ws.row_dimensions[93].height=9

    for r in (42,43,44,45,46,47,48,49,50,51,52):
        typ = {42:"Inputs",43:"Capital goods",44:"Input services",45:"Inputs",46:"Capital goods",47:"Input services",
               48:"Inputs",49:"Capital goods",50:"Input services",51:"Inputs",52:"Capital goods"}[r]
        ws[f"D{r}"]=typ
        ws[f"D{r}"].font=Font(name="Aptos",size=9,color=MUTED)
        ws[f"D{r}"].alignment=Alignment(horizontal="left",vertical="center")
    ws["C60"]="ITC availed through ITC-01, ITC-02 and ITC-02A (other than GSTR-3B / TRAN forms)"
    ws["C80"]="ITC as per 6B (sum of inputs, capital goods and input services)"
    ws["C108"]="Total turnover including subsequent-year amendments (5N + 10 − 11)"

    # Blank inputs: only actual reporting figures, never static labels or rates.
    blocks=[(5,12,"DEFGH"),(14,17,"DEFGH"),(22,28,"D"),(30,33,"D"),
            (39,40,"EFGH"),(42,55,"EFGH"),(58,60,"EFGH"),
            (65,74,"DEFG"),(79,79,"EFGH"),(81,81,"EFGH"),(83,85,"EFGH"),(87,87,"G"),
            (94,101,"DEFGHI"),(104,107,"DEFGH"),(111,115,"DE"),
            (118,124,"DEFGHIJ"),(127,129,"DEFGH"),(181,182,"DE")]
    validation=[]
    for first,last,cols in blocks:
        for col in cols:
            for r in range(first,last+1):
                mark_input(ws,f"{col}{r}")
            validation.append(f"{col}{first}:{col}{last}")
    # Table 6A2, 6I... and other subtotals are overwritten as formulas below.

    # Table 4: tax-bearing supplies. I = credit notes (-); J,K positive; L (-).
    for col in "DEFGH":
        blanksum(ws,col,13,"5:12")
        derived(ws,f"{col}18", f"{col}15+{col}16-{col}14-{col}17", f"{col}14:{col}17")
        derived(ws,f"{col}19", f"SUM({col}13,{col}18)", f"{col}5:{col}17")
    # Table 5: only taxable-value column; no implied tax in exempt supplies.
    for r,start,end in [(29,22,28)]:
        derived(ws,f"D{r}",f"SUM(D{start}:D{end})",f"D{start}:D{end}")
    derived(ws,"D34","D31+D32-D30-D33","D30:D33")
    derived(ws,"D35","SUM(D29,D34)","D22:D33")
    derived(ws,"D36","SUM(D19,D35)-SUM(D11:D12)","D5:D35")
    # Table 6: A2 is current year ITC, 6I/6N and 6O are subtotals.
    for col in "EFGH":
        derived(ws,f"{col}41",f"{col}39-{col}40",f"{col}39:{col}40")
        derived(ws,f"{col}56",f"SUM({col}42:{col}55)",f"{col}42:{col}55")
        derived(ws,f"{col}57",f"SUM({col}56)-SUM({col}41)",f"{col}39:{col}55",check=True)
        derived(ws,f"{col}61",f"SUM({col}58:{col}60)",f"{col}58:{col}60")
        derived(ws,f"{col}62",f"SUM({col}56,{col}61)",f"{col}42:{col}60")
    # Table 7I totals every reversal row, including Section 17(5) in 7E.
    for col in "DEFG":
        blanksum(ws,col,75,"65:74")
        derived(ws,f"{col}76",f"SUM({col}62)-SUM({col}75)",f"{col}42:{col}74")
    for col in "EFGH":
        derived(ws,f"{col}80",f"SUM({col}42:{col}44)",f"{col}42:{col}44")
        derived(ws,f"{col}82",f"{col}79-SUM({col}80:{col}81)",f"{col}79:{col}81",check=True)
        derived(ws,f"{col}90",f"SUM({col}83:{col}84,{col}89)",f"{col}83:{col}89")
    derived(ws,"G86","SUM(G51:G52)","G51:G52")
    derived(ws,"G88","G85-SUM(G86:G87)","G85:G87",check=True)
    derived(ws,"G89","G88","G85:G87")
    # Table 9 total paid = cash and four ITC-head amounts, no invented payable.
    for r in range(94,102):
        derived(ws,f"J{r}",f"SUM(E{r}:I{r})",f"E{r}:I{r}")
        derived(ws,f"K{r}",f"D{r}-SUM(J{r})",f"D{r}:I{r}",check=True)
    derived(ws,"D108","SUM(D36,D104)-D105","D5:D107")
    for r in range(111,116):
        derived(ws,f"F{r}",f"D{r}-E{r}",f"D{r}:E{r}",check=True)

    # Table 17/18: self-contained 20-line HSN schedules. Rate entries are %.
    for first,last,subtotal in [(132,151,152),(157,176,177)]:
        for r in range(first,last+1):
            for col in ("B","C","D"):
                c=ws[f"{col}{r}"]
                c.fill=fill(INPUT)
                c.font=Font(name="Aptos",size=9,color=BLUE)
            for col in "EFGHIJK":mark_input(ws,f"{col}{r}")
            ws[f"G{r}"].number_format='0.##'
            ws[f"E{r}"].number_format=QTY
            # In these schedules rate is entered as '5' for 5%, not as 0.05.
            mark_formula(ws,f"L{r}",
                         f'=IF(COUNT(F{r}:G{r})<2,"",ROUND(SUM(H{r}:K{r})-F{r}*G{r}/100,2))',
                         check=True)
        ws[f"C{subtotal}"]="Working subtotal (not a statutory GSTR-9 row)"
        for col in f"E{HSN_AMOUNT_COLUMNS}":
            derived(ws,f"{col}{subtotal}",f"SUM({col}{first}:{col}{last})",f"{col}{first}:{col}{last}")
    for r in (181,182):
        derived(ws,f"F{r}",f"D{r}-E{r}",f"D{r}:E{r}",check=True)
    ws["C185"]="Working template only  •  Layout based on GSTN GSTR-9 Offline Tool v2.2 (FY 2025–26)"

    for r in GSTR9_TOTAL_ROWS:
        total_row(ws, r, 12 if r in (152,177) else 8, keep_label_height=r in annotated_rows)
    if annotate:
        orange = Color(theme=9)
        for r in (3, 20, 26, 27, 30, 31, 32, 33, 39, 40, 55, 60, 63, 81, 87, 102, 107, 116, 131, 155):
            cell = ws[f"C{r}"]
            lead, note = cell.value.rsplit(" (" if "\n(" not in cell.value else "\n(", 1)
            new_line = "\n(" in cell.value or r in (39, 40, 55, 60, 81, 87)
            emphasize_label(cell, lead + ("\n" if new_line else " "), ("(" + note, {
                "color": orange, "b": r not in (26, 27, 30, 31, 32, 33, 55),
                "i": r in (26, 27, 30, 31, 32, 33, 39, 40, 55, 60, 81, 87, 116, 131),
            }))
        for r, lead, note, italic in (
            (12, ws["C12"].value.removesuffix("[E-commerce operator to report]"),
             "[E-commerce operator (e.g. Swiggy) to report]", False),
            (25, ws["C25"].value.removesuffix("[Supplier to report]") + "[Supplier to report ",
             "(e.g. a hotel supplying via Swiggy)]", True),
            (74, ws["C74"].value + " ", "(e.g. DRC-03)", True),
            (75, ws["C75"].value.removesuffix("including 7E)"), "including 7E)", True),
            (79, "ITC as per GSTR-2B [Table 3(I) thereof]\n",
             f"(FY {fy} documents from 19 months GSTR 2B) (AUTOPOPULATED) (ITC available: Yes, RCM: No)", True),
        ):
            cell = ws[f"C{r}"]
            emphasize_label(cell, lead, (note, {"color": orange, "b": True, "i": italic}))
        for r, height in ((25, 26.4), (39, 27), (60, 33), (79, 42)):
            dimension = ws.row_dimensions[r]
            dimension.height = max(dimension.height, height)
        for address, text, bold, italic in (
            ("R39", "Insert a screenshot of the previous-year GSTR-9 Tables 8C and 13 here.", False, True),
            ("Q48", "For B2B reverse charge, cross-check Table 8A and filtered 19-month GSTR-2B.", False, False),
            ("P82", "(Negative figures should not come here.)", True, True),
        ):
            ws[address] = text
            ws[address].font = Font(name="Aptos", size=10, color=INK, bold=bold, italic=italic)
        for coordinate in ("B79", "B116", "C116", "B125", "C125"):
            cell = ws[coordinate]
            font = copy(cell.font)
            font.b = True
            font.color = Color(theme=9, tint=-0.249977111117893)
            cell.font = font
    add_exception_rules(ws,GSTR9_CHECK_CELLS + [f"{col}{r}" for r in (57,82) for col in "EFGH"])
    add_validation(ws,validation + [f"E{a}:K{b}" for a,b in ((132,151),(157,176))])
    ws["D95"].comment=Comment("Table 9 payable must be reconciled with filed GSTR-3B; it is not necessarily equal to Table 4 tax.","Tax working")
    ws["G131"].comment=Comment("Enter 5 for 5%; the rate check divides by 100.","Template guidance")
    ws.auto_filter.ref = None  # statutory forms are not flat Excel tables


def create_gstr9c(ws, fy: str) -> None:
    annotate = fy >= REPORTING_ANNOTATIONS_FROM_FY
    frame(ws,last_row=160,last_col=10,fy=fy)
    annotated_rows = label_rows(ws, GSTR9C_LINES, fy)
    ws.merge_cells("B1:J1")
    ws["B1"]=f"GSTR-9C  |  RECONCILIATION STATEMENT  |  FY {fy}"
    ws["B1"].font=Font(name="Aptos Display",size=17,bold=True,color=WHITE)
    ws["B1"].alignment=Alignment(vertical="center",indent=1)
    for row in ws["B1:J1"]:
        for c in row:c.fill=fill(DARK)
    ws.row_dimensions[1].height=39
    orange_bold = {"color": Color(theme=9), "b": True}
    for r, (k, title, *notes) in GSTR9C_HEADINGS.items():
        note = notes[0] if annotate and notes else ""
        set_section(ws, r, k, title, "J", note)
        if note == "Optional":
            emphasize_label(ws[f"C{r}"], f"{title}\n", (f"({note})", orange_bold))

    set_colheads(ws,39,{"B":"Ref","C":"Rate / particulars","D":"Taxable value","E":"CGST","F":"SGST / UTGST","G":"IGST","H":"Cess","I":"Rate check"})
    set_colheads(ws,68,{"B":"Ref","C":"Rate / particulars","D":"Taxable value","E":"CGST","F":"SGST / UTGST","G":"IGST","H":"Cess"})
    set_colheads(ws,97,{"B":"Ref","C":"Expense category","E":"Expense value","G":"Total ITC","I":"Eligible ITC"})
    set_colheads(ws,123,{"B":"Ref","C":"Description","D":"Amount payable"})
    set_colheads(ws,132,{"B":"Ref","C":"Nature of liability","D":"Taxable value","F":"CGST","G":"SGST / UTGST","H":"IGST","J":"Cess"})
    set_colheads(ws,155,{"B":"Ref","C":"Description","D":"Payable","E":"Paid","F":"Difference"})
    ws["B158"]="C";ws["C158"]="Integrated tax"
    ws["C61"]="Total amount payable / paid as declared in GSTR-9 (review reconciliation)"
    ws["C84"]="Working subtotal — additional liability (not a GSTN table row)"
    ws["C120"]="Reason number 1"
    ws["C131"]="Additional liability due to non-reconciliation (Part V)"
    ws["C160"]="BLUE  input   |   GREY  formula   |   RED  difference requiring review"
    ws["C160"].font=Font(name="Aptos",size=9,italic=True,color=MUTED)

    # '+' / '-' is explanatory only; value entry is a positive magnitude.
    for r in range(4,18):
        d=ws[f"D{r}"]
        d.value = "+/−" if r in (15,16,17) else ("−" if r in (7,9,10,11,13,14) else "+")
        d.font = Font(name="Aptos", size=9, color="000000", bold=True)
        d.alignment=Alignment(horizontal="center",vertical="center")
    for r,v in RATES_9C.items():
        ws[f"C{r}"]=v
        if isinstance(v,float):ws[f"C{r}"].number_format=PERCENT; ws[f"C{r}"].alignment=Alignment(horizontal="left",vertical="center")
    ws["C54"]="Other rates"
    eco_label = "Section 9(5) e-commerce supplies"
    ws["C55"] = f"{eco_label} (ECO reports)"
    for row in (79, 144):
        cell = ws[f"C{row}"]
        if annotate:
            emphasize_label(cell, f"{eco_label} ", ("(ECO reports, e.g. Swiggy)", orange_bold))
        else:
            cell.value = ws["C55"].value
    ws["C49"]="40%";ws["C50"]="40% (RC)"
    
    blocks=[(3,3,"E"),(4,17,"E"),(19,19,""),(23,23,"E"),
            (27,30,"E"),(36,36,"E"),(40,59,"DEFGH"),(61,61,"EFGH"),
            (65,65,"E"),(69,83,"DEFGH"),(86,88,"D"),(94,94,"D"),
            (98,114,"EGI"),(120,120,""),(124,129,"D"),
            (134,151,"DFG HJ".replace(" ","")),(156,158,"DE")]
    validation=[]
    for first,last,cols in blocks:
        for col in cols:
            for r in range(first,last+1):mark_input(ws,f"{col}{r}")
            validation.append(f"{col}{first}:{col}{last}")
    # Table 5: turnover reconciliation. M,N,O can represent signed adjustments.
    derived(ws,"E18","E3+E4+E5+E6-E7+E8-E9-E10-E11+E12-E13-E14+E15+E16+E17","E3:E17")
    mark_formula(ws,"E19",'=IF(\'GSTR 9\'!D108="","",\'GSTR 9\'!D108)')
    derived(ws,"E20","SUM(E19)-SUM(E18)","E3:E19",check=True)
    derived(ws,"E26","E18","E3:E17")
    derived(ws,"E31","SUM(E26)-SUM(E27:E30)","E3:E30")
    mark_formula(ws,"E32",'=IF(COUNT(\'GSTR 9\'!D19,\'GSTR 9\'!D11,\'GSTR 9\'!D12,\'GSTR 9\'!D104:D105)=0,"",SUM(\'GSTR 9\'!D19,\'GSTR 9\'!D104)-SUM(\'GSTR 9\'!D11:D12,\'GSTR 9\'!D105))')
    derived(ws,"E33","SUM(E32)-SUM(E31)","E26:E32",check=True)
    # Table 9. Rate checks work only for numeric rows with a defined statutory rate.
    for r in range(40,54):
        rate = f"C{r}" if isinstance(RATES_9C[r],float) else (str(RC_RATES[r]))
        derived(ws,f"I{r}",f"ROUND(SUM(E{r}:H{r})-D{r}*{rate},2)",f"D{r}:H{r}",check=True)
    for col in "EFGH":
        derived(ws,f"{col}60",f"SUM({col}40:{col}59)",f"{col}40:{col}59")
        derived(ws,f"{col}62",f"{col}61-SUM({col}60)",f"{col}40:{col}61",check=True)
    # Table 9Q is intentionally entered from GSTR-9 payment reconciliation.
    # Table 9 contains payable and cash/ITC and other payment categories;
    # direct transfer of a single total into tax-head columns is unsafe.
    ws["E61"].comment=Comment("Enter by tax head after reconciling GSTR-9 Tables 9 and 14 and any other applicable payment heads.","Tax working")
    mark_formula(ws,"I61",'=IF(COUNT(E61:H61)=0,"",ROUND(SUM(E61:H61)-SUM(\'GSTR 9\'!J94:J101)-SUM(\'GSTR 9\'!E111:E115),2))',check=True)
    ws["I61"].comment=Comment("Working-only aggregate check; GSTR-9 payment classifications may require manual adjustment. Not a statutory Table 9Q column.","Template guidance")
    ws["J61"] = "Reconcile the amount paid with GSTR-9, including Table 14."
    ws["J61"].font = Font(name="Aptos", size=9, color=MUTED)
    ws["J61"].alignment = Alignment(vertical="center", wrap_text=False)
    for col in "DEFGH":
        derived(ws,f"{col}84",f"SUM({col}69:{col}83)",f"{col}69:{col}83")
    # Table 12: ITC reconciliation.
    derived(ws,"D89","D86+D87-D88","D86:D88")
    mark_formula(ws,"D90",'=IF(COUNT(\'GSTR 9\'!D76:G76)=0,"",SUM(\'GSTR 9\'!D76:G76))')
    derived(ws,"D91","SUM(D90)-SUM(D89)","D86:D90",check=True)
    # Table 14: expense-wise ITC.
    for col in "EGI":
        derived(ws,f"{col}115",f"SUM({col}98:{col}114)",f"{col}98:{col}114")
    derived(ws,"I116","D90","D86:D90")
    derived(ws,"I117","SUM(I116)-SUM(I115)","I98:I116",check=True)
    for r in range(156,159):
        derived(ws,f"F{r}",f"D{r}-E{r}",f"D{r}:E{r}",check=True)

    for r in GSTR9C_TOTAL_ROWS:
        total_row(ws, r, 10 if r in (60,61,62,84,115,116,117) else 5, keep_label_height=r in annotated_rows)
    add_exception_rules(ws,GSTR9C_CHECK_CELLS)
    add_validation(ws,validation)
    ws["E15"].comment=Comment("Signed adjustment permitted: enter an increase as positive and decrease as negative.","Template guidance")
    ws["D86"].comment=Comment("Enter the audited-books ITC; Table 12D and 12F will compute automatically.","Template guidance")


def validate_output(path: Path) -> None:
    """Independent reload and structural validation, without recalculating formulas."""
    book=load_workbook(path,data_only=False)
    assert book.sheetnames == ["GSTR 9","GSTR 9C"], book.sheetnames
    assert len(book.defined_names) == 0, "Unexpected named ranges"
    assert book["GSTR 9"]["D75"].value == '=IF(COUNT(D65:D74)=0,"",SUM(D65:D74))', "7I check failed"
    assert book["GSTR 9C"]["E19"].value.startswith("=IF('GSTR 9'!D108"), "Cross-sheet link missing"
    assert book["GSTR 9C"]["C158"].value=="Integrated tax", "9C Table 17 IGST row absent"
    numeric_inputs=[]
    formulas=0
    for sheet in book:
        for row in sheet:
            for cell in row:
                if cell.data_type=='f':
                    formulas += 1
                    f=cell.value.upper()
                    assert '#REF!' not in f
                    for ban in ("2B CONSO", "3B CONSO", "GSTR1-", "HSN!", "[1]"):
                        assert ban not in f, (sheet.title,cell.coordinate,ban)
                if cell.data_type=='e':raise AssertionError(f"Error cell {sheet.title}!{cell.coordinate}")
                if isinstance(cell.value,(int,float)) and cell.coordinate not in ("B1",):
                    numeric_inputs.append((sheet.title,cell.coordinate,cell.value))
    assert formulas > 150, f"Only {formulas} formulas created"
    assert all(s == "GSTR 9C" and c.startswith("C") for s,c,_ in numeric_inputs),numeric_inputs[:15]
    print(f"Validated: 2 sheets; {formulas} formulas; {len(numeric_inputs)} fixed percentage-rate labels; no client amounts or external references.")


def build(fy: str, output: str | Path) -> Path:
    if not re.fullmatch(r"\d{4}-\d{2}",fy):
        raise ValueError("FY must look like 2025-26")
    start,end=map(int,fy.split("-"))
    if (start+1)%100!=end:
        raise ValueError("FY end must be one year after its start")
    target=Path(output)
    target.parent.mkdir(parents=True,exist_ok=True)
    wb=Workbook()
    nine=wb.active;nine.title="GSTR 9"
    nine_c=wb.create_sheet("GSTR 9C")
    create_gstr9(nine,fy)
    create_gstr9c(nine_c,fy)
    wb.calculation=CalcProperties(calcMode="auto",fullCalcOnLoad=True,forceFullCalc=True)
    wb.active=0
    save_export(wb, target, 'annual', fy=fy)
    validate_output(target)
    return target




import argparse
from copy import copy
from dataclasses import dataclass
from decimal import Decimal, InvalidOperation
from pathlib import Path
import re

from openpyxl import Workbook, load_workbook
from openpyxl.comments import Comment
from openpyxl.formatting.formatting import ConditionalFormattingList
from openpyxl.formatting.rule import FormulaRule
from openpyxl.formula import Tokenizer
from openpyxl.formula.translate import Translator
from openpyxl.worksheet.hyperlink import Hyperlink
from openpyxl.worksheet.cell_range import CellRange, MultiCellRange
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter
from openpyxl.workbook.properties import CalcProperties

import tempfile
from types import SimpleNamespace
core = SimpleNamespace(**globals())
from Application.processing.parsers.gstr9_pdf import EXPECTED_CODES, VALUE_FIELDS, GSTR9ParseError, parse_gstr9_pdf


SYS_BG = "EDF1F5"
SYS_INK = "45566A"
SYS_DASH = "89949F"
GROUP_SYS = "45576E"
GROUP_WORK = "286C73"
GROUP_DIFF = "675E67"
DIFF_BG = "F1F3F5"
ISSUE_BG = "FCEBD5"
ISSUE_INK = "98551C"
THIN_SIDE = Side(style="hair", color=core.BORDER)
FIELDS_5 = ("taxable_value", "cgst", "sgst", "igst", "cess")
FIELDS_4 = ("cgst", "sgst", "igst", "cess")
FIELDS_9 = (
    "tax_payable", "paid_cash", "paid_itc_cgst", "paid_itc_sgst",
    "paid_itc_igst", "paid_itc_cess", "total_tax_paid", "difference",
)


@dataclass(frozen=True)
class Group:
    number: str
    title_row: int
    header_row: int
    first_data: int
    last_data: int
    old_first: int
    work_first: int
    fields: tuple[str, ...]

    @property
    def size(self) -> int:
        return len(self.fields)

    @property
    def system_first(self) -> int:
        return 4  # D, after reference (B) and particulars (C)

    @property
    def diff_first(self) -> int:
        return self.work_first + self.size

    @property
    def last_column(self) -> int:
        return self.diff_first + self.size - 1


GROUPS = (
    Group("4", 3, 4, 5, 19, 4, 9, FIELDS_5),          # D:H | I:M | N:R
    Group("5", 20, 21, 22, 36, 4, 9, FIELDS_5),       # D:H | I:M | N:R
    Group("6", 37, 38, 39, 62, 5, 8, FIELDS_4),       # D:G | H:K | L:O
    Group("8", 77, 78, 79, 90, 5, 8, FIELDS_4),       # D:G | H:K | L:O
    Group("9", 91, 92, 94, 101, 4, 12, FIELDS_9),     # D:K | L:S | T:AA
)

# Visible headers are short enough to remain readable in the wide section 9.
HEADERS = {
    "taxable_value": "Taxable value", "cgst": "CGST", "sgst": "SGST / UTGST",
    "igst": "IGST", "cess": "Cess", "tax_payable": "Tax payable",
    "paid_cash": "Paid: cash", "paid_itc_cgst": "ITC: CGST",
    "paid_itc_sgst": "ITC: SGST", "paid_itc_igst": "ITC: IGST",
    "paid_itc_cess": "ITC: Cess", "total_tax_paid": "Total paid",
    "difference": "Tax payable − paid",
}

# Table 6 repeated classes (merged statutory labels) need unique parsed IDs.
SIX_ROWS = {
    39: "6A", 40: "6A1", 41: "6A2",
    42: "6B_inputs", 43: "6B_capital_goods", 44: "6B_input_services",
    45: "6C_inputs", 46: "6C_capital_goods", 47: "6C_input_services",
    48: "6D_inputs", 49: "6D_capital_goods", 50: "6D_input_services",
    51: "6E_inputs", 52: "6E_capital_goods", 53: "6F", 54: "6G",
    55: "6H", 56: "6I", 57: "6J", 58: "6K", 59: "6L",
    60: "6M", 61: "6N", 62: "6O",
}
SIX_TYPES = {
    42: "Inputs", 43: "Capital goods", 44: "Input services",
    45: "Inputs", 46: "Capital goods", 47: "Input services",
    48: "Inputs", 49: "Capital goods", 50: "Input services",
    51: "Inputs", 52: "Capital goods",
}


def color(value: str) -> PatternFill:
    return PatternFill("solid", fgColor=value)


def copied_cell(ws, source, target) -> None:
    """Move value, style, number format, comment without touching unrelated rows."""
    origin = ws[source]
    dest = ws[target]
    if origin.data_type == "f":
        dest.value = Translator(origin.value, origin=source).translate_formula(target)
    else:
        dest.value = origin.value
    dest._style = copy(origin._style)
    dest.alignment = copy(origin.alignment)
    dest.protection = copy(origin.protection)
    dest.comment = copy(origin.comment) if origin.comment else None


def move_existing_working(ws, group: Group) -> None:
    """Reposition original numerical workings, retaining formulas and input styling."""
    snapshot = []
    for row in range(group.first_data, group.last_data + 1):
        for j in range(group.size):
            old = f"{get_column_letter(group.old_first+j)}{row}"
            new = f"{get_column_letter(group.work_first+j)}{row}"
            c = ws[old]
            snapshot.append((old, new, c.value, copy(c._style), copy(c.alignment),
                             copy(c.protection), copy(c.comment) if c.comment else None))
    for old, *_ in snapshot:
        c = ws[old]
        c.value = None
        c.comment = None
        c._style = None  # group-specific formatting follows below
    for old, new, value, style, align, protection, comment in snapshot:
        c = ws[new]
        c.value = (Translator(value, origin=old).translate_formula(new)
                   if isinstance(value, str) and value.startswith("=") else value)
        c._style = style
        c.alignment = align
        c.protection = protection
        c.comment = comment


def prepare_section(ws, g: Group, fy: str) -> None:
    """Move original middle-block workings, then build compact 3-part band."""
    move_existing_working(ws, g)

    # Existing statutory heading merges into the former value columns.
    for merged in list(ws.merged_cells.ranges):
        if merged.min_row == g.title_row and merged.max_row == g.title_row \
                and merged.min_col <= 3 and merged.max_col >= 4:
            ws.unmerge_cells(str(merged))

    # Discard old column headings (not data). The source table for section 9
    # has a deliberate blank separator at row 93; it is left untouched.
    for col in range(4, g.last_column + 1):
        c = ws.cell(g.header_row, col)
        c.value = None
        c.comment = None
        c._style = None

    # One statutory title in C, three summary bands to the right.
    for left, label, band_color in (
        (g.system_first, "SYSTEM GENERATED", GROUP_SYS),
        (g.work_first, "WORKINGS", GROUP_WORK),
        (g.diff_first, "DIFFERENCE  (W − S)", GROUP_DIFF),
    ):
        right = left + g.size - 1
        ws.merge_cells(start_row=g.title_row, start_column=left,
                       end_row=g.title_row, end_column=right)
        for col in range(left, right + 1):
            cell = ws.cell(g.title_row, col)
            cell.fill = color(band_color)
            cell.border = Border(bottom=Side(style="thin", color="9DAAB7"))
        head = ws.cell(g.title_row, left)
        head.value = label
        head.font = Font(name="Aptos", size=10, color=core.WHITE, bold=True)
        head.alignment = Alignment(horizontal="center", vertical="center")

    title = ws.cell(g.title_row, 3)
    title.font = Font(name="Aptos", size=10, color=core.WHITE, bold=True)
    title.fill = color(core.NAVY)
    title.alignment = Alignment(horizontal="left", vertical="center", indent=1,
                                 wrap_text=True)
    ws.cell(g.title_row, 2).fill = color(core.NAVY)
    label = str(title.value)
    ws.row_dimensions[g.title_row].height = max(36, core.reporting_label_height(label)) if "\n" in label else 36
    ws.row_dimensions[g.header_row].height = 39 if g.number == "9" else 32
    for offset, field in enumerate(g.fields):
        for start, band_color in ((g.system_first, GROUP_SYS),
                                  (g.work_first, GROUP_WORK),
                                  (g.diff_first, GROUP_DIFF)):
            c = ws.cell(g.header_row, start + offset)
            c.value = HEADERS[field]
            c.fill = color(band_color)
            c.font = Font(name="Aptos", size=9, bold=True, color=core.WHITE)
            c.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
            c.border = Border(bottom=Side(style="thin", color=core.BORDER))
    ws.cell(g.header_row, 2).value = "Ref"
    ws.cell(g.header_row, 3).value = "Particulars"
    for col in (2, 3):
        cell = ws.cell(g.header_row, col)
        cell.fill = color(core.SLATE)
        cell.font = Font(name="Aptos", size=9, color=core.WHITE, bold=True)
        cell.alignment = Alignment(horizontal="center" if col == 2 else "left",
                                   vertical="center")

    for row in range(g.first_data, g.last_data + 1):
        for start in (g.system_first, g.diff_first):
            for offset in range(g.size):
                cell = ws.cell(row, start + offset)
                cell.value = None
                cell.fill = color(SYS_BG if start == g.system_first else DIFF_BG)
                cell.font = Font(name="Aptos", size=9, color=SYS_INK)
                cell.alignment = Alignment(horizontal="right", vertical="center")
                cell.number_format = core.MONEY
                cell.border = Border(bottom=THIN_SIDE)
        # Work group is the only place for editable entry figures.
        for col in range(g.work_first, g.work_first + g.size):
            ws.cell(row, col).border = Border(bottom=THIN_SIDE)

    if g.number == "6":
        # Original 'Nature' D column moves into particulars C: D now holds
        # system CGST. Never mistake the nature text for a monetary value.
        for row, subtype in SIX_TYPES.items():
            description = ws.cell(row, 3)
            if fy >= REPORTING_ANNOTATIONS_FROM_FY:
                record = SIX_ROWS[row]
                lead = f"{description.value}\n" if description.value else ""
                prefix = "     - " if record == "6C_inputs" else "     -   "
                if record == "6D_inputs":
                    lead += prefix
                    prefix = ""
                if subtype == "Input services":
                    emphasize_label(description, "", (prefix + subtype + " ", {"color": core.INK, "b": True}),
                                    ("(Optional – may be included in inputs)", {"color": Color(theme=9), "i": True}))
                elif lead:
                    emphasize_label(description, lead, (prefix + subtype, {"color": core.INK, "b": True}))
                    min_height = 33.75 if record == "6E_inputs" else core.reporting_label_height(str(description.value))
                    ws.row_dimensions[row].height = max(ws.row_dimensions[row].height, min_height)
                else:
                    description.value = prefix + subtype
                    font = copy(description.font)
                    font.b = True
                    description.font = font
                if row in (46, 52):
                    description.fill = PatternFill()
                elif row == 47:
                    description.fill = color(core.STRIPE)
            elif description.value:
                description.value = f"{description.value}  |  {subtype}"
            else:
                description.value = f"     {subtype}"
            description.alignment = Alignment(vertical="center", wrap_text=True)
        ws["C39"].comment = Comment(
            "Table 6B–6E are mapped by subtype (Inputs / Capital goods / Input services).",
            "Parser mapping")
    if g.number == "8":
        ws["C79"].comment = Comment(
            "System group for Table 8A is taken ONLY from the draft GSTR-9 PDF."
            " Other Table 8 rows have no PDF system source in this comparison.",
            "PDF source rule")
    # Reduce width of a very wide Table 9 without reducing the description.
    if g.number == "9":
        for col in range(4, g.last_column + 1):
            ws.column_dimensions[get_column_letter(col)].width = 14.6
        for col in ("D", "L", "T"):
            ws.column_dimensions[col].width = 16.5
        for col in ("J", "R", "Z"):
            ws.column_dimensions[col].width = 17.0
    else:
        for col in range(4, g.last_column + 1):
            letter = get_column_letter(col)
            # Keep standard widths for this section. A width set in Table 9
            # applies sheet-wide; setting widths is finalized once below.
            if letter not in ("J", "R"):
                ws.column_dimensions[letter].width = 15.2


def add_difference_reason(ws, group: Group) -> None:
    first = group.last_column + 1
    last = first + 1
    ws.merge_cells(start_row=group.title_row, start_column=first,
                   end_row=group.header_row, end_column=last)
    heading = ws.cell(group.title_row, first, "Reason for difference")
    heading.fill = PatternFill("solid", fgColor=Color(theme=9, tint=0.8))
    heading.font = Font(name="Aptos", size=10, color="000000")
    heading.alignment = Alignment(horizontal="center", vertical="center")
    for row in range(group.first_data, group.last_data + 1):
        ws.merge_cells(start_row=row, start_column=first, end_row=row, end_column=last)
        entry = ws.cell(row, first)
        entry.font = Font(name="Aptos", size=10, color=core.INK)
        entry.alignment = Alignment(vertical="center", wrap_text=True)
        entry.border = Border(bottom=THIN_SIDE)


def source_id(g: Group, row: int) -> str | None:
    if g.number == "6":
        return SIX_ROWS.get(row)
    if g.number == "8":
        return "8A" if row == 79 else None
    code = {"4": {
        5: "A", 6: "B", 7: "C", 8: "D", 9: "E", 10: "F", 11: "G",
        12: "G1", 13: "H", 14: "I", 15: "J", 16: "K", 17: "L",
        18: "M", 19: "N",
    }, "5": {
        22: "A", 23: "B", 24: "C", 25: "C1", 26: "D", 27: "E",
        28: "F", 29: "G", 30: "H", 31: "I", 32: "J", 33: "K",
        34: "L", 35: "M", 36: "N",
    }}
    if g.number in code:
        return g.number + code[g.number].get(row, "")
    if g.number == "9" and 94 <= row <= 101:
        return "9" + chr(ord("A") + row - 94)
    return None


def parse_document(path: Path | None, expected: str, fy: str):
    if path is None:
        return None
    data = parse_gstr9_pdf(path, strict=False)
    if data["document_type"] != expected:
        raise GSTR9ParseError("The selected PDF has the wrong document type.")
    md = data["metadata"]
    if md.get("financial_year") != fy:
        raise ValueError("The PDF financial year does not match the requested year.")
    required = {"4", "5", "6", "9"} if expected == "system_computed" else {"8"}
    for section in required:
        ids = {r["id"] for r in data["tables"].get(section, [])}
        wanted = ({section + code for code in EXPECTED_CODES[section]}
                  if section != "8" else {"8A"})
        missing = wanted - ids
        if missing:
            raise GSTR9ParseError(f"Required rows missing in Table {section}: {', '.join(sorted(missing))}")
        for row in data["tables"].get(section, []):
            if row["id"] in wanted and set(row.get("values", {})) != set(VALUE_FIELDS[section]):
                raise GSTR9ParseError(f"Unexpected fields in Table {section}, row {row['id']}")
    return data



def validate_draft_structure(draft: dict) -> None:
    """Check all known FY 2025-26 draft rows and fields without HSN dependencies."""
    for section, codes in EXPECTED_CODES.items():
        rows = draft["tables"].get(section, [])
        indexed = {row["id"]: row for row in rows}
        if len(indexed) != len(rows):
            raise GSTR9ParseError(f"Duplicate rows in Table {section}")
        missing = {section + code for code in codes} - indexed.keys()
        if missing:
            raise GSTR9ParseError(f"Required draft rows missing in Table {section}: {', '.join(sorted(missing))}")
        for row in rows:
            if set(row.get("values", {})) != set(VALUE_FIELDS[section]):
                raise GSTR9ParseError(f"Unexpected fields in Table {section}, row {row['id']}")


def compare_sources(system: dict, draft: dict, tolerance: Decimal = Decimal("0.01")) -> list[dict]:
    """Compare matching statutory fields; do not infer values for absent cells."""
    if tolerance < 0:
        raise ValueError("Monetary tolerance cannot be negative.")
    def index(document):
        result = {}
        for table in ("4", "5", "6", "9"):
            for row in document["tables"].get(table, []):
                for field, value in row["values"].items():
                    if table == "5" and row["id"] != "5N" and field != "taxable_value":
                        continue
                    key = (table, row["id"], row.get("subtype"), field)
                    if key in result:
                        raise GSTR9ParseError("Duplicate source field mapping")
                    result[key] = (value, row.get("source_page"))
        return result
    left, right = index(system), index(draft)
    results = []
    for key in sorted(left.keys() & right.keys(), key=lambda k: tuple(v or "" for v in k)):
        a, ap = left[key]
        b, bp = right[key]
        if a in (None, "-") and b in (None, "-"):
            status, reason, diff = "NOT_COMPARABLE", "Both source values are unavailable.", None
        elif a in (None, "-") or b in (None, "-"):
            status, reason, diff = "SOURCE_INTEGRITY_WARNING", "One source value may be missing or unpopulated.", None
        else:
            try:
                av, bv = Decimal(a), Decimal(b)
            except (InvalidOperation, TypeError) as exc:
                raise GSTR9ParseError("Invalid source amount") from exc
            diff = str(bv - av)
            if av == bv or (av != 0 and bv != 0 and abs(bv-av) <= tolerance):
                status, reason = "PASS", "Values agree within tolerance."
            elif av == 0 or bv == 0:
                status, reason = "SOURCE_INTEGRITY_WARNING", "A zero may be a missing or unpopulated value."
            else:
                status, reason = "SOURCE_INTEGRITY_FAIL", "Both nonzero source values differ beyond tolerance."
        results.append({"table": key[0], "row": key[1], "subtype": key[2], "field": key[3],
                        "system_value": a, "draft_value": b, "difference": diff, "status": status,
                        "reason": reason, "system_page": ap, "draft_page": bp})
    return results


def validate_draft_arithmetic(draft: dict, tolerance: Decimal = Decimal("0.01")) -> list[dict]:
    """Validate supported draft subtotal relationships when all operands exist."""
    rows = {r["id"]: r for records in draft["tables"].values() for r in records}
    checks = [("4", "4H", [("4" + c, 1) for c in ("A", "B", "C", "D", "E", "F", "G", "G1")]),
              ("6", "6A2", [("6A", 1), ("6A1", -1)])]
    findings = []
    for table, target, components in checks:
        for field, printed in rows.get(target, {}).get("values", {}).items():
            operands = [(rows.get(code, {}).get("values", {}).get(field), sign) for code, sign in components]
            if printed in (None, "-") or any(value in (None, "-") for value, _ in operands):
                continue
            expected = sum((Decimal(value) * sign for value, sign in operands), Decimal(0))
            difference = Decimal(printed) - expected
            if abs(difference) > tolerance:
                findings.append({"table": table, "row": target, "field": field,
                                 "status": "SOURCE_INTEGRITY_WARNING", "reason": "Draft subtotal differs from its components.",
                                 "draft_value": printed, "calculated_value": str(expected),
                                 "difference": str(difference), "draft_page": rows[target].get("source_page")})
    return findings

def matching_pdf_row(pdf: dict | None, table: str, record_id: str | None):
    if pdf is None or record_id is None:
        return None
    matches = [r for r in pdf["tables"].get(table, []) if r["id"] == record_id]
    if len(matches) != 1:
        raise ValueError(f"PDF row mapping failed: table={table} id={record_id} count={len(matches)}")
    return matches[0]


def apply_system_values(ws, system_pdf: dict | None, draft_pdf: dict | None,
                        system_path: Path | None, draft_path: Path | None) -> dict[str, int]:
    counts = {"system_numbers": 0, "system_dashes": 0,
              "draft_8a_numbers": 0, "missing": 0}
    for g in GROUPS:
        pdf = draft_pdf if g.number == "8" else system_pdf
        source = draft_path if g.number == "8" else system_path
        for row in range(g.first_data, g.last_data + 1):
            record_id = source_id(g, row)
            if record_id is None:
                continue  # Table 8: only 8A has an allowed PDF source.
            source_record = matching_pdf_row(pdf, g.number, record_id)
            for offset, field in enumerate(g.fields):
                dest = ws.cell(row, g.system_first + offset)
                raw = None if source_record is None else source_record["values"].get(field)
                if raw is None:
                    counts["missing"] += 1
                    continue
                if raw == "-":
                    dest.value = "-"  # A printed dash is NOT zero.
                    dest.font = Font(name="Aptos", size=9, color=SYS_DASH)
                    counts["system_dashes"] += 1
                else:
                    try:
                        amount = Decimal(raw)
                    except InvalidOperation as exc:
                        raise ValueError(f"Invalid PDF amount {record_id}/{field}: {raw}") from exc
                    if len(amount.as_tuple().digits) > 15:
                        raise ValueError(f"Excel precision exceeded at {record_id}/{field}.")
                    # Validate before conversion to Excel's numeric representation.
                    dest.value = float(amount)
                    dest.font = Font(name="Aptos", size=9, color=SYS_INK)
                    counts["draft_8a_numbers" if g.number == "8" else "system_numbers"] += 1
                dest.comment = Comment(
                    f"Source: {source.name if source else 'none'}\n"
                    f"PDF page: {source_record['source_page']}\n"
                    f"Table/row: {g.number} / {record_id}\n"
                    f"Field: {field}\nPrinted value: {raw}\n"
                    "Values are imported exactly as printed; no reconciliation or correction.",
                    "GSTR-9 PDF parser")
    return counts


def set_comparison_formulas(ws) -> int:
    added = 0
    for g in GROUPS:
        for row in range(g.first_data, g.last_data + 1):
            for offset, field in enumerate(g.fields):
                # Table 5 tax-head comparisons only for Total Turnover (5N),
                # not on exempt rows which have no tax-head values.
                if g.number == "5" and field != "taxable_value" and row != 36:
                    continue
                # Table 8 import source exists for 8A only.
                if g.number == "8" and row != 79:
                    continue
                system_ref = f"{get_column_letter(g.system_first + offset)}{row}"
                working_ref = f"{get_column_letter(g.work_first + offset)}{row}"
                difference = ws.cell(row, g.diff_first + offset)
                difference.value = (f'=IF(AND(ISNUMBER({system_ref}),'
                                    f'ISNUMBER({working_ref})),'
                                    f'{working_ref}-{system_ref},"")')
                difference.fill = color(DIFF_BG)
                difference.font = Font(name="Aptos", color=core.INK, size=9)
                difference.number_format = core.MONEY
                added += 1
    return added


def rewire_cross_section_formulas(nine, nine_c) -> None:
    """All internal references must use WORKINGS, not system PDF figures."""
    # Table 5N was moved from D36 to I36; Table 4N is now I19.
    nine["I36"] = '=IF(COUNT(I19,I35,I11,I12)=0,"",SUM(I19,I35)-SUM(I11:I12))'
    # The four Tax values printed on the 5N PDF row are generated from 4N,
    # excluding 4G and 4G1; they are NOT taken as taxable sales tax on Table 5.
    for j in range(1, 5):
        letter = get_column_letter(9+j)  # J:M (workings CGST..Cess)
        nine[f"{letter}36"] = (f'=IF(COUNT({letter}19,{letter}11,{letter}12)=0,"",'
                                f'SUM({letter}19)-SUM({letter}11:{letter}12))')
        nine[f"{letter}36"].fill = color(core.FORMULA)
        nine[f"{letter}36"].font = Font(name="Aptos", size=9, color=core.INK)
        nine[f"{letter}36"].number_format = core.MONEY
    nine["I36"].fill = color(core.FORMULA)
    nine["I36"].number_format = core.MONEY

    # Outward HSN uses the same Table 5N Workings as the turnover reconciliation.
    nine["C153"] = "Total as per Table 5N"
    nine["C154"] = "Difference (HSN less outward supplies)"
    for hsn_col, turnover_col in zip(HSN_AMOUNT_COLUMNS, "IJKLM"):
        turnover = f"{turnover_col}36"
        subtotal, linked_total = f"{hsn_col}152", f"{hsn_col}153"
        derived(nine, linked_total, turnover, turnover)
        mark_formula(
            nine, f"{hsn_col}154",
            f'=IF(COUNT({subtotal}:{linked_total})<2,"",{subtotal}-{linked_total})',
            check=True,
        )

    # Table 7 uses D:G; Table 6O workings use H:K.
    for j, col in enumerate("DEFG"):
        target_6 = get_column_letter(8 + j)
        nine[f"{col}76"] = (f'=IF(COUNT({target_6}62,{col}75)=0,"",'
                             f'SUM({target_6}62)-SUM({col}75))')
        nine[f"{col}76"].fill = color(core.FORMULA)
    # Table 10-13 was not relocated; link its turnover total to WORKING 5N.
    nine["D108"] = '=IF(COUNT(I36,D104:D105)=0,"",SUM(I36,D104)-D105)'
    nine["D108"].fill = color(core.FORMULA)
    nine["D108"].number_format = core.MONEY

    nine_c["E32"] = (
        '=IF(COUNT(\'GSTR 9\'!I19,\'GSTR 9\'!I11,\'GSTR 9\'!I12,'
        '\'GSTR 9\'!D104:D105)=0,"",'
        'SUM(\'GSTR 9\'!I19,\'GSTR 9\'!D104)-'
        'SUM(\'GSTR 9\'!I11:I12,\'GSTR 9\'!D105))'
    )
    # Table 9 total-paid Workings J -> R after rearranging 8 field columns.
    nine_c["I61"] = (
        '=IF(COUNT(E61:H61)=0,"",ROUND(SUM(E61:H61)-'
        'SUM(\'GSTR 9\'!R94:R101)-SUM(\'GSTR 9\'!E111:E115),2))'
    )
    # The remaining GSTR-9C reference D108 does not move.
    for cell in (nine_c["E32"], nine_c["I61"]):
        cell.fill = color(core.FORMULA)
        cell.number_format = core.MONEY


def reapply_exception_formatting(ws) -> None:
    """Remove old location-based exceptions, attach checks to moved WORKING cells."""
    ws.conditional_formatting = ConditionalFormattingList()
    anchors = []
    anchors += [f"{c}57" for c in "HIJK"]   # Table 6J, moved from E:H
    anchors += [f"{c}82" for c in "HIJK"]   # Table 8D, moved from E:H
    anchors += ["J88"]                       # Table 8I, moved from G88
    anchors += [f"S{r}" for r in range(94,102)]  # Table 9, moved from K
    anchors += [f"F{r}" for r in range(111,116)]
    anchors += [f"L{r}" for r in list(range(132,152))+list(range(157,177))]
    anchors += [f"{col}154" for col in HSN_AMOUNT_COLUMNS]
    anchors += ["F181", "F182"]
    for g in GROUPS:
        for row in range(g.first_data, g.last_data + 1):
            for k in range(g.size):
                if g.number == "8" and row != 79:
                    continue
                if g.number == "5" and k != 0 and row != 36:
                    continue
                anchors.append(f"{get_column_letter(g.diff_first + k)}{row}")
    for anchor in anchors:
        ref = Translator.translate_range(anchor, -1, 0)
        ws.conditional_formatting.add(ref, FormulaRule(
            formula=[f'AND(ISNUMBER({ref}),ABS({ref})>0.005)'],
            fill=color(core.EXCEPTION),
            font=Font(name="Aptos", color=core.RED, bold=True)))


def source_integrity_checks(ws, pdf: dict | None) -> list[str]:
    """Flag visible arithmetic anomalies; never overwrite the portal figures."""
    warnings = []
    if pdf is None:
        return warnings
    lookup = {r["id"]: r for records in pdf["tables"].values() for r in records}
    for k, field in enumerate(FIELDS_4):
        a = lookup["6A"]["values"].get(field)
        a1 = lookup["6A1"]["values"].get(field)
        a2 = lookup["6A2"]["values"].get(field)
        if all(v not in (None, "-") for v in (a, a1, a2)):
            if abs(Decimal(a) - Decimal(a1) - Decimal(a2)) > Decimal("0.01"):
                cell = ws.cell(41, 4+k)
                issue = (f"System PDF Table 6A2 {field}: printed {a2}, whereas "
                         f"6A minus 6A1 = {Decimal(a)-Decimal(a1)}.")
                mark_source_issue(cell, issue)
                warnings.append(issue)

    for i in range(8):
        record = lookup[f"9{chr(ord('A')+i)}"]
        vals = record["values"]
        paid = vals.get("total_tax_paid")
        items = [vals.get(f) for f in FIELDS_9[1:6]]
        observed = [Decimal(v) for v in items if v not in (None, "-")]
        if paid in (None, "-") or not observed:
            continue
        printed = Decimal(paid)
        known = sum(observed, Decimal(0))
        all_present = len(observed) == len(items)
        if known > printed + Decimal("0.01") and all(v >= 0 for v in observed):
            issue = (f"System PDF Table 9{chr(ord('A')+i)}: total tax paid is "
                     f"{printed}, but populated cash/ITC components total at "
                     f"least {known}; missing cells were not treated as zero.")
        elif all_present and abs(printed - known) > Decimal("0.01"):
            issue = (f"System PDF Table 9{chr(ord('A')+i)}: printed paid total "
                     f"{printed} versus sum of paid components {known}.")
        else:
            continue
        # D:K system; J is total_tax_paid.
        mark_source_issue(ws.cell(94+i, 10), issue)
        warnings.append(issue)
    return warnings


def mark_source_issue(cell, detail: str) -> None:
    cell.fill = color(ISSUE_BG)
    cell.font = Font(name="Aptos", size=9, color=ISSUE_INK, bold=True)
    old_comment = cell.comment.text + "\n\n" if cell.comment else ""
    cell.comment = Comment(old_comment + "SOURCE INCONSISTENCY: " + detail,
                           "Independent arithmetic check")


def update_header(nine, md: dict | None, fy: str, issue_count: int) -> None:
    nine.merge_cells("I1:AA1")
    nine["B1"] = (f"{md.get('trade_name') or md.get('legal_name') or ''}  |  GSTR-9  |  FY {fy}  |  GSTIN: {md.get('gstin', '')}"
                  if md else f"GSTR-9  |  FY {fy}")
    identity = "" if md else "REUSABLE GENERAL WORKING PAPER  •  NO CLIENT DATA"
    nine["I1"] = identity
    nine["I1"].font = Font(name="Aptos", size=11, bold=True, color=core.WHITE)
    nine["I1"].alignment = Alignment(vertical="center", horizontal="right", indent=1)
    for col in range(9, 28):
        nine.cell(1, col).fill = color(core.DARK)
    nine["C185"] = None
    nine.sheet_view.zoomScale = 94
    nine.sheet_view.topLeftCell = "A66"
    nine.sheet_view.selection[0].activeCell = "C76"
    nine.sheet_view.selection[0].sqref = "C76"
    nine.print_area = "B1:AA185"
    nine.page_setup.orientation = "landscape"
    nine.page_setup.paperSize = nine.PAPERSIZE_A3
    nine.page_setup.fitToWidth = 2  # Table 9 has 24 numerical columns
    nine.page_setup.fitToHeight = 0
    nine.print_title_cols = "B:C"
    nine.oddFooter.right.text = f"GSTR-9 comparison  |  FY {fy}"
    # Width is global across the sheet. 14.5 keeps Table 9 usable without
    # changing the original narrow audit/check columns on noncomparison rows.
    for col in range(4, 28):
        letter = get_column_letter(col)
        nine.column_dimensions[letter].width = 15
    nine.column_dimensions["C"].width = 70
    nine.column_dimensions["B"].width = 9
    nine.column_dimensions["A"].width = 3


def remove_gstr9_spacer(nine, nine_c) -> None:
    """Remove the legacy spacer after the generator's row-based work is complete."""
    def shifted(rect):
        moved = CellRange(str(rect))
        moved.shift(row_shift=-1)
        return moved

    nine.unmerge_cells("B2:L2")
    nine.move_range(f"A3:AA{nine.max_row}", rows=-1, translate=True)
    nine.merged_cells = MultiCellRange(" ".join(
        str(shifted(rect) if rect.min_row >= 3 else rect)
        for rect in nine.merged_cells.ranges
    ))
    del nine.row_dimensions[2]
    for row in sorted(nine.row_dimensions):
        if row > 2:
            dimension = nine.row_dimensions.pop(row)
            dimension.index = row - 1
            nine.row_dimensions[row - 1] = dimension
    for rule in nine.data_validations.dataValidation:
        rule.sqref = " ".join(str(shifted(rect)) for rect in rule.sqref.ranges)

    gstr9_ref = re.compile(r"('GSTR 9'!)([A-Z]+\d+(?::[A-Z]+\d+)?)")
    for row in nine_c.iter_rows():
        for cell in row:
            if cell.data_type == "f":
                cell.value = gstr9_ref.sub(
                    lambda match: match[1] + Translator.translate_range(match[2], -1, 0),
                    cell.value,
                )


CONSOLIDATION_SHEETS = ("3B Conso", "GSTR 1 Conso", "2B Conso")
EXPORT_SHEETS = ("GSTR 9", "GSTR 9C", "Obv.", *CONSOLIDATION_SHEETS, "Pending demands", ITC_SCENARIOS)


INCLUDE_CHECKPOINTS_BY_DEFAULT = True
ADD_JUMP_SECTIONS_BY_DEFAULT = "yes"


def add_supporting_sheets(book: Workbook, *, include_checkpoints: bool) -> None:
    observations = book.create_sheet("Obv.")
    set_colheads(observations, 2, {
        "A": "No.", "B": "First observed on.", "C": "Observations",
        "D": "Values (if)", "E": "Client reply", "F": "Status",
    })
    for col, width in zip("ABCDEF", (4, 17, 53.3, 11.7, 38.6, 8.7)):
        observations.column_dimensions[col].width = width
    date_entry = DataValidation(
        type="date", operator="greaterThan", formula1="DATE(2026,4,1)",
        allow_blank=True, showErrorMessage=True,
    )
    observations.add_data_validation(date_entry)
    date_entry.add("B3:B7")
    for row in range(3, 8):
        observations[f"B{row}"].number_format = "dd-mmm-yyyy"

    for name in CONSOLIDATION_SHEETS:
        book.create_sheet(name)

    book["2B Conso"]["B3"] = "With SUMIFS columns for GSTR-9 and GSTR-9C"

    book.create_sheet("Pending demands")["B4"] = "Insert payment towards demand screenshot(s) from the portal here"

    if include_checkpoints:
        try:
            from Application.processing.exporters.returns.gstr9_checkpoints import add_checkpoints_sheet

            add_checkpoints_sheet(book)
        except Exception as exc:
            raise ValueError("Could not generate the ITC scenarios sheet.") from exc


# ---- working-paper presentation ---------------------------------------------

NINE = "GSTR 9"
NINE_C = "GSTR 9C"
HEADER_FILLS = {
    "243448": "FFFFFF",
    "354150": "DCE6F0",
    "546679": "EAF0F6",
    "45576E": "E8EDF2",
    "286C73": "D7E7F5",
    "675E67": "E2E9F0",
}
BODY_FILLS = {"EDF1F5": "F2F5F8", "F1F3F5": "F5F7FA"}
CELL_REF = re.compile(r"(\$?[A-Z]{1,3}\$?)([1-9][0-9]*)")
SGST_LABEL = re.compile(r"(?:SGST\s*/\s*UTGST|UTGST|State(?:\s+tax)?\s*/\s*UT\s+tax)", re.I)
JUMPS = (
    ("5N", NINE, "5", "N", "Total turnover"),
    ("6A1", NINE, "6", "A1", "Prior-year ITC availed in the current year"),
    ("8C", NINE, "8", "C", "ITC on inward supplies availed in the next financial year"),
    ("13", NINE, "10–13", "13", "ITC availed in the next financial year"),
    ("GSTR 9C - 5R", NINE_C, "5", "R", "Unreconciled turnover"),
    ("GSTR 9C - 12F", NINE_C, "12", "F", "Unreconciled ITC"),
)


def _fill(rgb):
    return PatternFill("solid", fgColor=rgb)


def mapped_row(insertions, row):
    return row + bisect_right(insertions, row)


def mapped_reference(reference, sheet, layouts):
    prefix, separator, cells = reference.rpartition("!")
    if separator:
        sheet = prefix.strip("'").replace("''", "'")
    insertions = layouts.get(sheet, ())
    endpoints = cells.split(":")
    if insertions and all(CELL_REF.fullmatch(cell) for cell in endpoints):
        cells = ":".join(
            CELL_REF.sub(lambda m: m[1] + str(mapped_row(insertions, int(m[2]))), cell)
            for cell in endpoints
        )
    return prefix + separator + cells


def _formula(value, sheet, layouts):
    return "".join(
        mapped_reference(token.value, sheet, layouts)
        if token.type == "OPERAND" and token.subtype == "RANGE" else token.value
        for token in Tokenizer(value).items
    )


def _range_for_rows(rect: CellRange, first: int, last: int, insertions):
    return CellRange(
        min_col=rect.min_col, max_col=rect.max_col,
        min_row=mapped_row(insertions, first), max_row=mapped_row(insertions, last),
    )


def _validation_ranges(rect, insertions):
    cuts = [rect.min_row, *(row for row in insertions if rect.min_row < row <= rect.max_row), rect.max_row + 1]
    return [_range_for_rows(rect, start, end - 1, insertions) for start, end in zip(cuts, cuts[1:])]


def _relocate_sheet(sheet, layouts):
    insertions = layouts[sheet.title]
    ranges = sheet.merged_cells.ranges
    formatting = sheet.conditional_formatting
    for row in reversed(insertions):
        sheet.insert_rows(row)
    for row in sorted(sheet.row_dimensions, reverse=True):
        dimension = sheet.row_dimensions.pop(row)
        destination = mapped_row(insertions, row)
        dimension.index = destination
        sheet.row_dimensions[destination] = dimension
    for row in insertions:
        sheet.row_dimensions[mapped_row(insertions, row) - 1].height = 9

    sheet.merged_cells = MultiCellRange(
        " ".join(str(_range_for_rows(rect, rect.min_row, rect.max_row, insertions)) for rect in ranges)
    )
    for validation in sheet.data_validations.dataValidation:
        validation.sqref = " ".join(
            str(shifted) for rect in validation.sqref.ranges for shifted in _validation_ranges(rect, insertions)
        )
    sheet.conditional_formatting = ConditionalFormattingList()
    for area in formatting:
        ranges = " ".join(
            str(_range_for_rows(rect, rect.min_row, rect.max_row, insertions)) for rect in area.sqref.ranges
        )
        for rule in formatting[area]:
            if rule.formula:
                rule.formula = [_formula("=" + term, sheet.title, layouts) for term in rule.formula]
            sheet.conditional_formatting.add(ranges, rule)
    if sheet.print_area:
        sheet.print_area = mapped_reference(sheet.print_area.rsplit("!", 1)[1], sheet.title, layouts)
    if sheet.sheet_view.pane and sheet.sheet_view.pane.topLeftCell:
        pane = sheet.sheet_view.pane
        pane.topLeftCell = mapped_reference(pane.topLeftCell, sheet.title, layouts)


def _format_rows(sheet, headings, label_height):
    for row in range(3, sheet.max_row + 1):
        label = sheet.cell(row, 3)
        if row in headings or label.value is None or not label.alignment.wrap_text:
            continue
        dimension = sheet.row_dimensions[row]
        height = dimension.height or sheet.sheet_format.defaultRowHeight
        dimension.height = max(20 if height == 22.5 else height, label_height(str(label.value)))

    insertions = [2] if sheet.title == NINE else []
    for heading in headings[1:]:
        previous = sheet[heading - 1]
        if any(cell.value is not None or cell.fill.fgColor.value == "00EDF4FF" for cell in previous):
            insertions.append(heading)
        else:
            sheet.row_dimensions[heading - 1].height = 9
            for cell in previous:
                cell.fill = PatternFill()
                cell.border = Border()
    return tuple(insertions)


def _format_colors(sheet):
    title_rule = Side(style="thin", color="A7BACD")
    for row in sheet.iter_rows(min_col=2):
        for cell in row:
            color = cell.fill.fgColor
            if cell.fill.patternType != "solid" or color.type != "rgb":
                continue
            original = color.rgb[-6:]
            if original in BODY_FILLS:
                cell.fill = _fill(BODY_FILLS[original])
            if original not in HEADER_FILLS:
                continue
            cell.fill = _fill(HEADER_FILLS[original])
            if cell.value is not None:
                font_color = cell.font.color
                if font_color is not None and font_color.type == "rgb" and font_color.rgb[-6:] == WHITE:
                    font = copy(cell.font)
                    font.color = INK
                    cell.font = font
                if cell.data_type in ("s", "inlineStr") and not isinstance(cell.value, str):
                    for run in cell.value:
                        color = run.font.color if hasattr(run, "font") else None
                        if color and color.type == "theme" and color.theme == 9:
                            run.font.color = Color(rgb="994412")
            if original == "243448":
                border = copy(cell.border)
                border.bottom = title_rule
                cell.border = border


def _format_tax_payment(sheet, group):
    divider = Side(style="thin", color="B5C5D4")
    header = group.header_row - 1
    sheet.row_dimensions[header].height = 32
    for start in (group.system_first, group.work_first, group.diff_first):
        for offset in (1, 2, 6):
            for row in (header, *range(group.first_data - 1, group.last_data)):
                cell = sheet.cell(row, start + offset)
                border = copy(cell.border)
                border.left = divider
                cell.border = border


def _reference_rows(sheet, headings):
    section = None
    locations = {}
    for row in range(1, sheet.max_row + 1):
        reference = str(sheet.cell(row, 2).value or "").strip()
        if not reference or not sheet.cell(row, 3).value:
            continue
        if reference in headings:
            section = reference
        elif section is not None:
            locations.setdefault((section, reference), row)
    return locations


def _review_header(book, section_ids, *, add_jump_sections):
    nine = book[NINE]
    nine.merge_cells("B2:C2")
    nine.row_dimensions[2].height = 17
    nine["B2"] = (" " * 32).join(("Prepared by:", "Reviewed by:", "on:"))
    nine["B2"].font = Font(name="Aptos", size=10, italic=True, color=INK)
    nine["B2"].alignment = Alignment(vertical="center", shrink_to_fit=True)
    if add_jump_sections == "no":
        return

    locations = {
        name: _reference_rows(book[name], headings) for name, headings in section_ids.items()
    }
    for column in range(4, 28):
        nine.cell(2, column).fill = _fill("D6E7F3")
    edge = Side(style="thin", color="728FAB")
    nine["D2"] = "Jump to:"
    for column, (label, name, table, reference, tip) in enumerate(JUMPS, 5):
        row = locations[name].get((table, reference))
        if row is None:
            raise ValueError(f"Could not find the jump destination for {label}.")
        cell = nine.cell(2, column, label)
        cell.hyperlink = Hyperlink(ref=cell.coordinate, location=f"'{name}'!B{row}", tooltip=f"{label}: {tip}")
    for column in range(4, 11):
        cell = nine.cell(2, column)
        cell.fill = _fill("C7DBEC")
        cell.border = Border(left=edge, right=edge, top=edge, bottom=edge)
        cell.alignment = Alignment(horizontal="center", vertical="center", shrink_to_fit=True)
        cell.font = Font(name="Aptos", size=10, italic=True, color="215BA5" if cell.hyperlink else INK,
                         underline="single" if cell.hyperlink else None)


def apply_review_layout(book, headings, tax_payment_group, label_height, *, add_jump_sections):
    """Format the working paper and move all existing references with the rows."""
    if add_jump_sections not in ("yes", "no"):
        raise ValueError("add_jump_sections must be 'yes' or 'no'.")
    layouts = {
        name: _format_rows(book[name], tuple(sections), label_height)
        for name, sections in headings.items()
    }
    _format_tax_payment(book[NINE], tax_payment_group)
    for name in layouts:
        _format_colors(book[name])
        _relocate_sheet(book[name], layouts)
    for sheet in book:
        for row in sheet.iter_rows():
            for cell in row:
                if cell.data_type == "f":
                    cell.value = "=" + _formula(cell.value, sheet.title, layouts)
                elif isinstance(cell.value, str) and SGST_LABEL.fullmatch(cell.value):
                    cell.value = "SGST"
    _review_header(
        book, {name: {item[0] for item in sections.values()} for name, sections in headings.items()},
        add_jump_sections=add_jump_sections,
    )
    nine = book[NINE]
    nine.sheet_view.topLeftCell = "A1"
    nine.sheet_view.pane.topLeftCell = "D1"
    nine.sheet_view.selection[0].activeCell = nine.sheet_view.selection[0].sqref = "D5"
    return layouts


def validate_result(path: Path, system_pdf, draft_pdf, counts, layouts) -> None:
    b = load_workbook(path, data_only=False)
    expected_sheets = EXPORT_SHEETS if counts["checkpoints_included"] else EXPORT_SHEETS[:-1]
    if tuple(b.sheetnames) != expected_sheets:
        raise ValueError('Generated workbook failed integrity validation.')
    ws, nine_c = b["GSTR 9"], b["GSTR 9C"]
    if not not b.defined_names:
        raise ValueError('Generated workbook failed integrity validation.')
    for sheet, coordinate, references in (
        (ws, "I12", ("I4:I11",)), (ws, "H40", ("H38",)), (ws, "I35", ("I18",)),
        (ws, "D75", ("H61",)), (ws, "D107", ("I35",)),
        (nine_c, "E32", ("'GSTR 9'!I18",)), (nine_c, "I61", ("'GSTR 9'!R93:R100",)),
        (ws, "N4", ("I4", "D4")), (ws, "L78", ("H78", "D78")), (ws, "T94", ("L94", "D94")),
    ):
        cell = sheet[mapped_reference(coordinate, sheet.title, layouts)]
        expected = [mapped_reference(ref, sheet.title, layouts) for ref in references]
        if cell.data_type != "f" or "-".join(expected) not in cell.value:
            raise ValueError('Generated workbook failed integrity validation.')
    if nine_c[mapped_reference("C158", nine_c.title, layouts)].value != "Integrated tax":
        raise ValueError('Generated workbook failed integrity validation.')
    if not isinstance(ws[mapped_reference("C131", ws.title, layouts)].value, (str, type(None))):
        raise ValueError('Generated workbook failed integrity validation.')
    for group in GROUPS:
        source_pdf = draft_pdf if group.number == '8' else system_pdf
        if source_pdf is None:
            continue
        for row in range(group.first_data, group.last_data + 1):
            record_id = source_id(group, row)
            if record_id is None:
                continue
            record = matching_pdf_row(source_pdf, group.number, record_id)
            for offset, field in enumerate(group.fields):
                original = record['values'].get(field)
                stored = ws.cell(mapped_row(layouts[ws.title], row - 1), group.system_first + offset).value
                if original in (None, '-'):
                    if not stored == original:
                        raise ValueError('Generated workbook failed integrity validation.')
                elif not Decimal(str(stored)) == Decimal(original):
                    raise ValueError('Generated workbook failed integrity validation.')
    for sheet in b:
        for row in sheet:
            for c in row:
                if c.data_type == 'f':
                    f = c.value
                    if not '#REF!' not in f:
                        raise ValueError('Generated workbook failed integrity validation.')
                    if not '[1]' not in f:
                        raise ValueError('Generated workbook failed integrity validation.')
                elif c.data_type == 'e':
                    raise AssertionError((sheet.title, c.coordinate, c.value))


def working_paper_filename(fy: str, metadata: dict | None = None) -> str:
    metadata = metadata or {}
    for field in ("trade_name", "legal_name"):
        name = re.sub(r'[<>:"/\\|?*\x00-\x1f]', " ", metadata.get(field) or "")
        name = " ".join(name.split()).strip(" .")
        if name:
            if len(name) > 45:
                prefix = name[:45]
                name = prefix if name[45].isspace() else (prefix.rsplit(" ", 1)[0] if " " in prefix else prefix)
            return f"GSTR-9 & 9C Workings - {fy} - {name.rstrip(' .')}.xlsx"
    return f"GSTR-9 & 9C Workings - {fy}.xlsx"


def publish_named_working_paper(temporary_path: Path, output: Path) -> Path:
    for index in range(1, 1000):
        candidate = output if index == 1 else output.with_stem(f"{output.stem} ({index})")
        try:
            if os.name == "nt":
                temporary_path.rename(candidate)
            else:
                os.link(temporary_path, candidate)
        except FileExistsError:
            continue
        return candidate
    raise ValueError("Too many working papers with this name.")


def build(
    fy: str, output: Path, sys_path: Path | None, draft_path: Path | None, *,
    named_output: bool = False, expected_gstin: str | None = None,
    include_source_comments: bool = False, validate_full_draft: bool = False,
    monetary_tolerance: Decimal = Decimal("0.01"), validation_report: dict | None = None,
    include_checkpoints: bool = INCLUDE_CHECKPOINTS_BY_DEFAULT,
    require_matching_legal_name: bool = True,
    add_jump_sections: str = ADD_JUMP_SECTIONS_BY_DEFAULT,
) -> tuple[Path, int]:
    """Generate a new working paper and return its path and source-warning count."""
    if fy != "2025-26":
        raise ValueError("FY should be YYYY-YY, e.g. 2025-26")
    if (sys_path is None) != (draft_path is None):
        raise ValueError("Both system and draft PDFs are required for a populated workbook.")
    sys = parse_document(sys_path, "system_computed", fy)
    draft = parse_document(draft_path, "draft", fy)
    if sys and draft:
        fields = ("gstin", "legal_name") if require_matching_legal_name else ("gstin",)
        for field in fields:
            if sys["metadata"].get(field) != draft["metadata"].get(field):
                raise ValueError(f"PDF {field} mismatch; refusing to mix taxpayers")
    if sys and expected_gstin and sys["metadata"].get("gstin") != expected_gstin:
        raise ValueError("PDF GST registration does not match the selected client.")
    if validate_full_draft and not (sys and draft):
        raise ValueError("Full draft validation requires both PDFs.")
    report = {"full_draft_validation": validate_full_draft, "comparisons": [], "draft_arithmetic": [], "source_warnings": [], "provenance": []}
    for group in GROUPS:
        document = draft if group.number == "8" else sys
        if document is None:
            continue
        for row in range(group.first_data, group.last_data + 1):
            record_id = source_id(group, row)
            if record_id is None:
                continue
            record = matching_pdf_row(document, group.number, record_id)
            for field in group.fields:
                report["provenance"].append({"table": group.number, "row": record_id,
                    "subtype": record.get("subtype"), "field": field, "value": record["values"].get(field),
                    "page": record.get("source_page"), "source": "draft" if group.number == "8" else "system"})
    if validate_full_draft:
        validate_draft_structure(draft)
        report["comparisons"] = compare_sources(sys, draft, monetary_tolerance)
        report["draft_arithmetic"] = validate_draft_arithmetic(draft, monetary_tolerance)
    metadata = (sys or draft or {}).get("metadata")
    report["suggested_filename"] = working_paper_filename(fy, metadata)
    if named_output:
        output = output.with_name(report["suggested_filename"])
    wb = Workbook()
    ws = wb.active
    ws.title = "GSTR 9"
    nine_c = wb.create_sheet("GSTR 9C")
    core.create_gstr9(ws, fy)
    core.create_gstr9c(nine_c, fy)
    add_supporting_sheets(wb, include_checkpoints=include_checkpoints)
    for g in GROUPS:
        prepare_section(ws, g, fy)
        if g.number == "4":
            add_difference_reason(ws, g)
    rewire_cross_section_formulas(ws, nine_c)
    comparisons = set_comparison_formulas(ws)
    counts = apply_system_values(ws, sys, draft, sys_path, draft_path)
    counts["checkpoints_included"] = include_checkpoints
    issues = source_integrity_checks(ws, sys)
    report["source_warnings"] = issues
    update_header(ws, metadata, fy, len(issues))
    remove_gstr9_spacer(ws, nine_c)
    reapply_exception_formatting(ws)
    if not include_source_comments:
        for sheet in wb:
            for row in sheet:
                for cell in row:
                    if cell.comment is not None:
                        cell.comment = None
    nine_c.sheet_view.pane.topLeftCell = "D79"
    nine_c.page_setup.fitToWidth = None
    nine_c["B1"] = (f"{metadata.get('trade_name') or metadata.get('legal_name') or ''}  |  GSTR-9C  |  FY {fy}  |  GSTIN: {metadata.get('gstin', '')}"
                    if metadata else f"GSTR-9C  |  FY {fy}")
    nine_c["B1"].alignment = Alignment(vertical="center", indent=1, shrink_to_fit=True)
    layouts = apply_review_layout(
        wb, {ws.title: {r - 1: heading for r, heading in core.GSTR9_HEADINGS.items()},
             nine_c.title: core.GSTR9C_HEADINGS},
        GROUPS[-1], core.reporting_label_height, add_jump_sections=add_jump_sections,
    )
    wb.calculation = CalcProperties(calcMode="auto", forceFullCalc=True, fullCalcOnLoad=True)
    wb.active = 0
    output.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(suffix=".xlsx", prefix="gstr9-", dir=output.parent, delete=False) as temporary:
        temporary_path = Path(temporary.name)
    try:
        save_export(wb, temporary_path, 'annual', fy=fy, names=(company_name((metadata or {}).get("trade_name"), (metadata or {}).get("legal_name")),))
        validate_result(temporary_path, sys, draft, counts, layouts)
        if named_output:
            output = publish_named_working_paper(temporary_path, output)
        else:
            temporary_path.replace(output)
    finally:
        temporary_path.unlink(missing_ok=True)
    if validation_report is not None:
        validation_report.clear()
        validation_report.update(report)
    return output, len(issues)


def generate_working_paper(fy: str, output: Path, sys_path: Path | None, draft_path: Path | None, **options) -> dict:
    """Generate a workbook and return its path and structured validation report."""
    report = {}
    path, warning_count = build(fy, output, sys_path, draft_path, validation_report=report, **options)
    return {"path": path, "source_warning_count": warning_count, "validation": report}




def main() -> None:
    parser = argparse.ArgumentParser(description="Generate a GSTR-9 / 9C working paper.")
    parser.add_argument("--fy", default="2025-26")
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--system", type=Path)
    parser.add_argument("--draft", type=Path)
    parser.add_argument("--validate_full_draft", action="store_true")
    parser.add_argument("--include_source_comments", action="store_true")
    parser.add_argument("--no-checkpoints", dest="include_checkpoints", action="store_false",
                        default=INCLUDE_CHECKPOINTS_BY_DEFAULT, help="Omit the ITC scenarios sheet.")
    parser.add_argument("--add-jump-sections", choices=("yes", "no"), default=ADD_JUMP_SECTIONS_BY_DEFAULT)
    args = parser.parse_args()
    result = generate_working_paper(args.fy, args.out, args.system, args.draft,
                                    validate_full_draft=args.validate_full_draft,
                                    include_source_comments=args.include_source_comments,
                                    include_checkpoints=args.include_checkpoints, add_jump_sections=args.add_jump_sections)
    report = result["validation"]
    print(f"Workbook generated; {result['source_warning_count']} system arithmetic warnings, "
          f"{sum(item['status'] == 'SOURCE_INTEGRITY_WARNING' for item in report['comparisons'])} source comparison warnings, "
          f"{sum(item['status'] == 'SOURCE_INTEGRITY_FAIL' for item in report['comparisons'])} source comparison discrepancies.")


if __name__ == "__main__":
    main()
