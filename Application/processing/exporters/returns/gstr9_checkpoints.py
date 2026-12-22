"""Editable FY 2025-26 checklist for the GSTR-9 / 9C working paper."""

from copy import copy

from openpyxl import Workbook
from openpyxl.cell.cell import Cell
from openpyxl.cell.rich_text import CellRichText, TextBlock
from openpyxl.cell.text import InlineFont
from openpyxl.styles import Alignment, Border, Font, PatternFill
from openpyxl.xml.functions import fromstring

SHEET_NAME = "ITC scenarios"
MAX_ROW = 1008
MAX_COL = 26
DEFAULT_CELL_STYLE = 1
DEFAULT_ROW_HEIGHT = 13.2

# Edit the text and formulas by cell address. Rich text uses (font ID, text)
# pairs whose font IDs refer to RICH_FONT_XML.
CELL_CONTENT = {
    'B1': {'runs': [(0,
                     'Table 8A covers documents dated FY 2025-26 (01/04/2025 to 31/03/2026) appearing in GSTR-2B '
                     'from April 2025 through October 2026 '),
                    (1, '(19 return periods, subject to the applicable reporting and ITC cut-off)')]},
    'B3': 'For clients/transactions not using the Reversal & Reclaim Ledger',
    'B5': '#',
    'D5': 'Particulars',
    'E5': 'Disclosure',
    'F5': 'Notes',
    'G5': 'Where to get this?',
    'B6': 1,
    'C6': 'GSTR9',
    'D6': {'runs': [(2, 'Prior year spillovers:'),
                    (3, '\n2024-25 ITC(invoice date), \nbut '),
                    (4, 'originally claimed'),
                    (5, ' '),
                    (3, 'in 2025-26 \n(upto Oct'),
                    (5, ' 25'),
                    (3, ' Return period)')]},
    'E6': {'runs': [(3, 'Disclose in 6A1 \n(and check if it matches with 8C and 13 of '),
                    (5, 'GSTR 9 of 2024-25'),
                    (3, ')')]},
    'F6': {'runs': [(3, '-available in '),
                    (5, '2Bs of 2025-26 (if vendor filed late)'),
                    (3, ' \n-available in '),
                    (5, '2Bs of 2024-25 (if claimed late in 3B by us - cross check their 3B filings of 2024-25)'),
                    (3, '\nbut not there in 8A of 2025-26')]},
    'G6': {'runs': [(1, '8A vs 2B vs 3B\n\ncompare:\n'),
                    (3, '1. 8A of 2025-26\n2. 2B of 3 years'),
                    (5, '\n'),
                    (3, '3. claim in GSTR 3B')]},
    'I6': 'Not in 8A of 2025-26',
    'B7': 2,
    'C7': 'GSTR9',
    'D7': {'runs': [(2, 'Current year spillovers:'),
                    (6, '\n'),
                    (3, '2025-26 ITC, but '),
                    (4, 'originally'),
                    (7, ' '),
                    (4, 'claimed'),
                    (3, ' in 2026-27 (upto Oct '),
                    (5, '26 '),
                    (3, 'Return period)')]},
    'E7': {'runs': [(3, 'Disclose in '), (5, '8C'), (3, ' and'), (5, ' 13')]},
    'F7': 'available in 8A of 2025-26, but\n'
          '-available in 2Bs of 2025-26  (if claimed late in 3B by us)\n'
          '-available in 2Bs of 2026-27 (Apr to Oct-26)(if vendor filed late)\n',
    'B9': 'For Reversal & Reclaim Ledger users (temp. reversal under GSTR-3B 4(B)(2))',
    'B10': 'For GSTR-9, report eligible RCM ITC in the year the RCM tax is paid and the credit is availed. '
           'Report Rule 37/37A reclaims in Table 6H for the year of reclaim.',
    'I9': 'As per FAQ, reclaimed ITC will be considered as ITC of the reclaim year',
    'C11': 'GSTR9',
    'D11': 'Actual ITC of 2025-26, claimed in 2B of same month (normal claim)',
    'E11': 'Disclose in 6B',
    'B12': 3,
    'C12': 'GSTR9',
    'D12': {'runs': [(2, 'Temp. rev of 2025-26 ITC(current yr):'), (3, '\nreclaimed in same current year 2025-26')]},
    'E12': {'runs': [(3, 'Disclose in 6B, 6H and'), (5, ' 7A/A1/H')]},
    'F12': '6B for breakup & OG claim in current yr, \n7 for reversing,\n6H for reclaiming ',
    'B13': '=B12+1',
    'C13': 'GSTR9',
    'D13': {'runs': [(2, 'Temp. rev of 2025-26 ITC(current yr):'),
                     (5, '\n'),
                     (3, 'but reclaimed in 2026-27 (upto Oct 26 Return period)')]},
    'E13': {'runs': [(3, 'Disclose in 6B, 7\n'),
                     (5, 'Disclose in Table 13 if reversal was for reasons other than Rule 37/37A.'),
                     (3, ' \n(If Rule 37, DO NOT report in Table 13)\n\n'),
                     (5, 'In any case, DO NOT DISCLOSE IN 8C')]},
    'G13': '8C and 13 should not match for clients who uses always Reversal & Reclaim ledger  ',
    'H13': '(!)',
    'B14': '=B13+1',
    'C14': 'GSTR9',
    'D14': {'runs': [(2, 'Temp. rev of 2025-26 ITC(current yr):'),
                     (5, '\n'),
                     (3, 'but reclaimed and permanently reversed in 2026-27 (upto Oct 26 Return period)')]},
    'E14': {'runs': [(5, 'If reversal was for reasons other than Rule 37/37A:'),
                     (3, '\nDisclose in 6B, 7H and 13.\n\n'),
                     (5, 'If reversal was for Rule 37/37A:'),
                     (3, '\nReport in 6B, 7A/7A1 \n(DO NOT report in Table 13)')]},
    'B15': '=B14+1',
    'C15': 'GSTR9',
    'D15': {'runs': [(2, 'Temp. rev of 2025-26 ITC(current yr):'), (5, '\n'), (3, 'but not reclaimed yet (parked)')]},
    'E15': 'Disclose in 6B, and 7H\n',
    'B17': '=B15+1',
    'C17': 'GSTR9',
    'D17': {'runs': [(2, 'Temp. rev of 2024-25 (prev. yr.):\n'),
                     (3, '2024-25 ITC originally claimed then, reversed and reclaimed in 2025-26')]},
    'E17': 'Disclose in 6H - Rule 37/37A\n(OR)\nDisclose in 6A1 - Other than 37/37A',
    'B18': '=B17+1',
    'C18': 'GSTR9',
    'D18': {'runs': [(2, 'Temp. rev of 2024-25 (prev. yr.):\n'),
                     (3, '2024-25 ITC, originally reclaimed in 2025-26 and temp. reversed ')]},
    'E18': 'Disclose in 6A1',
    'D22': 'previous years itc claimed now and did permanent reversal now: only in 6A1 and not in 6B-6H or 7A-7H '
           '(Addl FAQ)',
    'C25': 'Table 6: ITC Availed (Current Year + Spillovers)',
    'C27': 'Table',
    'D27': 'Description',
    'E27': 'Disclosure Requirements',
    'C28': '6A',
    'D28': 'Total ITC per GSTR-3B',
    'E28': 'Auto-populated. Includes Current Year ITC + Prior Year Spillovers + Reclaims.',
    'C29': '6A1',
    'D29': 'Prior Year Spillover (FY 24-25 ITC claimed in FY 25-26)',
    'E29': 'Report Gross ITC of FY 24-25 claimed in FY 25-26 here. \n'
           'Do NOT report reclaims under Rule 37/37A here (report those in 6H). ',
    'C30': '6A2',
    'D30': 'Net ITC of Current Year (6A - 6A1)',
    'E30': 'Auto-calculated . This ensures the remaining tables (6B-6H) contain only ITC pertaining to FY 2025-26.',
    'C31': '6B',
    'D31': 'Current Year ITC (Original Claim)',
    'E31': 'Report: ITC on invoices dated FY 2025-26 claimed for the first time in FY 2025-26 returns. \n'
           'Excludes: Imports, RCM, and Prior Year Spillovers.',
    'C32': '6C',
    'D32': 'Current Year RCM (Unregistered)',
    'E32': 'ITC availed on RCM paid to unregistered suppliers in FY 2025-26.',
    'C33': '6D',
    'D33': 'Current Year RCM (Registered)',
    'E33': 'ITC availed on RCM paid to registered suppliers in FY 2025-26.',
    'C34': '6E',
    'D34': 'Current Year Import',
    'E34': 'IGST credit availed on imports (Inputs/Capital Goods) in FY 2025-26. ',
    'C35': '6H',
    'D35': 'Reclaims (Current & Prior)',
    'E35': 'Reclaims made in FY 2025-26 (Rule 37, 37A, or same-year reversal/reclaims). \n'
           'Reclaims for reasons other than 37/37A - do not report here; use 6A1 instead.',
    'C38': 'Table 7: ITC Reversals',
    'C41': 'Table',
    'D41': 'Category',
    'E41': 'Disclosure Requirements',
    'C42': '7A,7A1',
    'D42': 'Temporary / Reclaimable Reversals',
    'E42': 'Includes:\n'
           '• Rule 37: Reversal for non-payment to supplier within 180 days. \n'
           '• Rule 37A: Reversal for non-payment of tax by supplier. \n'
           'Note: These are temporary. When reclaimed later, they go to Table 6H. ',
    'C43': '7B to 7E',
    'D43': 'Permanent / Ineligible Reversals',
    'E43': 'Includes:\n'
           '• Rule 38: Banking/NBFC. \n'
           '• Rule 39: ISD Credit Note reversal. \n'
           '• Rule 42/43: Reversal for exempt/non-business use.\n'
           '• Section 17(5): Blocked Credits. ',
    'C44': '7H',
    'D44': 'Other Reversals',
    'E44': 'Includes: Reversals for reasons like "Goods not received" (Circular 170) or other inadvertent errors. \n'
           'Do not report reversals of Prior Year ITC here (if that ITC was claimed in 6A1), as it creates a '
           'mismatch in Table 6J. ',
}

COL_WIDTHS = {'A': 3.77734375,
 'B': 1.88671875,
 'C': 8.6640625,
 'D': 31.33203125,
 'E': 38.6640625,
 'F': 51.6640625,
 'G': 18.109375,
 'H': 13.33203125,
 'I': 7.88671875}

ROW_HEIGHT_EXCEPTIONS = {6: 52.8, 7: 52.8, 10: 22, 11: 26.4, 12: 52.8, 13: 79.2, 14: 92.25, 15: 39.6, 17: 39.6, 18: 39.6, 29: 26.4}

MERGED_RANGES = ['B1:G1',
 'B3:G3',
 'B9:G9',
 'B10:G10',
 'E27:F27',
 'E28:F28',
 'E29:F29',
 'E30:F30',
 'E31:F31',
 'E32:F32',
 'E33:F33',
 'E34:F34',
 'E35:F35',
 'E41:F41',
 'E42:F42',
 'E43:F43',
 'E44:F44',
 'G6:G7']

# Row -> (first column, last column, style ID) runs.
STYLE_RUNS = {
    1: ((2, 2, 34), (3, 7, 25)),
    2: ((2, 5, 2),),
    3: ((1, 1, 3), (2, 2, 26), (3, 7, 25), (8, 26, 3)),
    4: ((1, 1, 3), (2, 6, 4), (7, 7, 5), (8, 26, 3)),
    5: ((1, 1, 3), (2, 6, 6), (7, 7, 7), (8, 26, 3)),
    6: ((2, 3, 8), (4, 6, 9), (7, 7, 35), (8, 8, 10), (9, 9, 11), (10, 26, 10)),
    7: ((2, 2, 12), (3, 3, 8), (4, 5, 9), (6, 6, 13), (7, 7, 36), (8, 8, 11), (9, 9, 14)),
    8: ((2, 3, 15),),
    9: ((2, 2, 26), (3, 7, 25)),
    10: ((2, 3, 15),),
    11: ((2, 3, 8), (4, 6, 9), (7, 7, 8)),
    12: ((2, 3, 8), (4, 6, 9), (7, 7, 8)),
    13: ((2, 3, 8), (4, 6, 9), (7, 7, 8), (8, 8, 16)),
    14: ((2, 3, 8), (4, 6, 9), (7, 7, 8)),
    15: ((2, 3, 8), (4, 5, 9), (6, 6, 13), (7, 7, 8)),
    16: ((2, 2, 15), (3, 3, 11), (4, 5, 10), (6, 6, 17), (7, 7, 11)),
    17: ((2, 2, 12), (3, 3, 8), (4, 5, 9), (6, 6, 13), (7, 7, 8)),
    18: ((2, 2, 12), (3, 3, 8), (4, 5, 9), (6, 6, 13), (7, 7, 8)),
    19: ((2, 3, 15),),
    20: ((2, 3, 15),),
    25: ((3, 3, 18),),
    27: ((3, 5, 19), (6, 6, 37)),
    28: ((3, 3, 20), (4, 4, 21), (5, 5, 20), (6, 6, 37)),
    29: ((3, 3, 20), (4, 4, 22), (5, 5, 38), (6, 6, 37)),
    30: ((3, 3, 20), (4, 4, 21), (5, 5, 38), (6, 6, 37)),
    31: ((3, 3, 20), (4, 4, 22), (5, 5, 38), (6, 6, 37)),
    32: ((3, 3, 20), (4, 4, 22), (5, 5, 38), (6, 6, 37)),
    33: ((3, 3, 20), (4, 4, 22), (5, 5, 38), (6, 6, 37)),
    34: ((3, 3, 20), (4, 4, 22), (5, 5, 38), (6, 6, 37)),
    35: ((3, 3, 20), (4, 4, 21), (5, 5, 38), (6, 6, 37)),
    38: ((3, 3, 18),),
    41: ((3, 4, 23), (5, 5, 19), (6, 6, 37)),
    42: ((3, 3, 24), (4, 4, 20), (5, 5, 23), (6, 6, 37)),
    43: ((3, 3, 24), (4, 4, 20), (5, 5, 23), (6, 6, 37)),
    44: ((3, 3, 24), (4, 4, 20), (5, 5, 23), (6, 6, 37)),
}

# Resolve source theme colors locally so the working paper keeps its theme.
RICH_FONT_XML = ['<RPrElt><rFont val="Google Sans Text"/><b val="1"/><i val="1"/><color rgb="FF000000"/><sz '
 'val="10"/></RPrElt>',
 '<RPrElt><rFont val="Google Sans Text"/><i val="1"/><color rgb="FF000000"/><sz val="10"/></RPrElt>',
 '<RPrElt><rFont val="Google Sans Text"/><b val="1"/><i val="1"/><color rgb="FF0000FF"/><sz '
 'val="10"/></RPrElt>',
 '<RPrElt><rFont val="Google Sans Text"/><color rgb="FF000000"/><sz val="10"/></RPrElt>',
 '<RPrElt><rFont val="Google Sans Text"/><b val="1"/><color rgb="FFFF6D01"/><sz val="10"/></RPrElt>',
 '<RPrElt><rFont val="Google Sans Text"/><b val="1"/><color rgb="FF000000"/><sz val="10"/></RPrElt>',
 '<RPrElt><rFont val="Google Sans Text"/><i val="1"/><color rgb="FF0000FF"/><sz val="10"/></RPrElt>',
 '<RPrElt><rFont val="Google Sans Text"/><color rgb="FFFF6D01"/><sz val="10"/></RPrElt>']

FONTS_XML = ['<font><name val="Arial"/><color rgb="FF000000"/><sz val="10"/></font>',
 '<font><name val="Google Sans Text"/><color rgb="FF000000"/><sz val="10"/></font>',
 '<font><name val="Google Sans Text"/><b val="1"/><color rgb="FF000000"/><sz val="10"/></font>',
 '<font><name val="Google Sans Text"/><i val="1"/><color rgb="FF000000"/><sz val="10"/></font>',
 '<font><name val="Google Sans Text"/><b val="1"/><i val="1"/><color rgb="FF000000"/><sz val="10"/></font>',
 '<font><name val="Arial"/><family val="2"/><sz val="10"/></font>',
 '<font><name val="&quot;Google Sans Text&quot;"/><b val="1"/><color rgb="FF1F1F1F"/><sz '
 'val="10"/></font>',
 '<font><name val="&quot;Google Sans Text&quot;"/><i val="1"/><color rgb="FF1F1F1F"/><sz '
 'val="10"/></font>',
 '<font><name val="&quot;Google Sans Text&quot;"/><color rgb="FF1F1F1F"/><sz val="10"/></font>',
 '<font><name val="Google Sans Text"/><b val="1"/><i val="1"/><color rgb="FF0000FF"/><sz '
 'val="10"/></font>',
 '<font><name val="Google Sans Text"/><b val="1"/><color rgb="FFFF6D01"/><sz val="10"/></font>',
 '<font><name val="Google Sans Text"/><i val="1"/><color rgb="FF0000FF"/><sz val="10"/></font>',
 '<font><name val="Google Sans Text"/><color rgb="FFFF6D01"/><sz val="10"/></font>']

FILLS_XML = ['<fill><patternFill/></fill>',
 '<fill><patternFill patternType="gray125"/></fill>',
 '<fill><patternFill patternType="solid"><fgColor rgb="FFFFFF00"/><bgColor '
 'rgb="FFFFFF00"/></patternFill></fill>']

BORDERS_XML = ['<border><left/><right/><top/><bottom/><diagonal/></border>',
 '<border><left style="thin"><color rgb="FF000000"/></left><right style="thin"><color '
 'rgb="FF000000"/></right><top style="thin"><color rgb="FF000000"/></top><bottom style="thin"><color '
 'rgb="FF000000"/></bottom><diagonal/></border>',
 '<border><left style="thin"><color rgb="FF000000"/></left><right style="thin"><color '
 'rgb="FF000000"/></right><top/><bottom style="thin"><color rgb="FF000000"/></bottom><diagonal/></border>',
 '<border><left style="thin"><color rgb="FF000000"/></left><right style="thin"><color '
 'rgb="FF000000"/></right><top style="thin"><color rgb="FF000000"/></top><bottom/><diagonal/></border>',
 '<border><left style="thin"><color rgb="FF000000"/></left><right/><top style="thin"><color '
 'rgb="FF000000"/></top><bottom style="thin"><color rgb="FF000000"/></bottom><diagonal/></border>',
 '<border><left/><right style="thin"><color rgb="FF000000"/></right><top style="thin"><color '
 'rgb="FF000000"/></top><bottom style="thin"><color rgb="FF000000"/></bottom><diagonal/></border>',
 '<border><left/><right/><top style="thin"><color rgb="FF000000"/></top><bottom/><diagonal/></border>',
 '<border><left/><right style="thin"><color rgb="FF000000"/></right><top style="thin"><color '
 'rgb="FF000000"/></top><bottom/><diagonal/></border>',
 '<border><left style="thin"><color rgb="FF000000"/></left><right/><top/><bottom/><diagonal/></border>',
 '<border><left style="thin"><color rgb="FF000000"/></left><right style="thin"><color '
 'rgb="FF000000"/></right><top/><bottom/><diagonal/></border>']

ALIGNMENTS_XML = ['<alignment/>',
 '<alignment horizontal="center"/>',
 '<alignment horizontal="center" vertical="center" wrapText="1"/>',
 '<alignment horizontal="left" vertical="top" wrapText="1"/>',
 '<alignment horizontal="center" vertical="center"/>',
 '<alignment horizontal="left" vertical="top"/>',
 '<alignment vertical="center"/>',
 '<alignment vertical="center" wrapText="1"/>',
 '<alignment horizontal="left"/>',
 '<alignment horizontal="left" vertical="center" wrapText="1"/>']

# Style ID -> (font, fill, border, alignment) indices in the lists above.
CELL_STYLES = (
    (0, 0, 0, 0), (1, 0, 0, 0), (2, 0, 0, 0), (1, 0, 0, 1),
    (2, 0, 0, 1), (3, 0, 0, 1), (2, 0, 1, 1), (3, 0, 1, 1),
    (1, 0, 1, 2), (1, 0, 1, 3), (1, 0, 0, 3), (1, 0, 0, 2),
    (1, 0, 1, 4), (1, 0, 1, 5), (1, 0, 0, 6), (1, 0, 0, 4),
    (3, 2, 0, 2), (1, 0, 0, 5), (6, 0, 0, 6), (7, 0, 1, 0),
    (6, 0, 1, 6), (8, 0, 1, 7), (6, 0, 1, 7), (8, 0, 1, 0),
    (6, 0, 1, 0), (0, 0, 0, 0), (4, 2, 0, 8), (1, 0, 3, 9),
    (5, 0, 2, 0), (7, 0, 4, 0), (5, 0, 5, 0), (6, 0, 4, 6),
    (8, 0, 4, 6), (8, 0, 4, 0), (3, 2, 0, 1), (1, 0, 1, 9),
    (0, 0, 2, 0), (0, 0, 5, 0), (8, 0, 1, 6),
)


def _rich_value(runs, fonts):
    # Excel rejects a rich text run containing only whitespace. Keep every
    # character, attaching spaces and line breaks to a neighboring text run.
    combined = []
    leading = ""
    for font_id, text in runs:
        if text.strip():
            combined.append((font_id, leading + text))
            leading = ""
        elif combined:
            previous_font, previous_text = combined[-1]
            combined[-1] = previous_font, previous_text + text
        else:
            leading += text
    if not combined:
        return leading
    return CellRichText([
        TextBlock(fonts[font_id], text) if font_id >= 0 else text
        for font_id, text in combined
    ])


def add_checkpoints_sheet(book: Workbook) -> None:
    """Render the checklist using the destination workbook's style tables."""
    sheet = book.create_sheet(SHEET_NAME)
    sheet.sheet_format.baseColWidth = 8
    sheet.sheet_format.defaultColWidth = 12.6640625
    sheet.sheet_format.defaultRowHeight = 15.75
    sheet.sheet_format.customHeight = True
    sheet.sheet_properties.outlinePr.summaryBelow = False
    sheet.sheet_properties.outlinePr.summaryRight = False
    sheet.sheet_view.selection[0].activeCell = "B1"
    sheet.sheet_view.selection[0].sqref = "B1:G1"

    fonts = [Font.from_tree(fromstring(xml)) for xml in FONTS_XML]
    fills = [PatternFill.from_tree(fromstring(xml)) for xml in FILLS_XML]
    borders = [Border.from_tree(fromstring(xml)) for xml in BORDERS_XML]
    alignments = [Alignment.from_tree(fromstring(xml)) for xml in ALIGNMENTS_XML]
    styles = []
    for font, fill, border, alignment in CELL_STYLES:
        # Bind each style to the existing workbook once.
        style_cell = Cell(sheet)
        style_cell.font = fonts[font]
        style_cell.fill = fills[fill]
        style_cell.border = borders[border]
        style_cell.alignment = alignments[alignment]
        styles.append(style_cell._style)

    for column, width in COL_WIDTHS.items():
        dimension = sheet.column_dimensions[column]
        dimension.width = width
        dimension._style = copy(styles[0])
    for row in range(1, MAX_ROW + 1):
        dimension = sheet.row_dimensions[row]
        dimension.height = ROW_HEIGHT_EXCEPTIONS.get(row, DEFAULT_ROW_HEIGHT)
        dimension._style = copy(styles[0])
    for merged_range in MERGED_RANGES:
        sheet.merge_cells(merged_range)

    for row in sheet.iter_rows(min_row=1, max_row=MAX_ROW, min_col=1, max_col=MAX_COL):
        for cell in row:
            cell._style = copy(styles[DEFAULT_CELL_STYLE])
    for row, runs in STYLE_RUNS.items():
        for first, last, style in runs:
            for column in range(first, last + 1):
                sheet.cell(row, column)._style = copy(styles[style])

    rich_fonts = [InlineFont.from_tree(fromstring(xml)) for xml in RICH_FONT_XML]
    sheet["B10"].font = Font(name="Aptos", size=10, color="263446")
    sheet["B10"].alignment = Alignment(vertical="center", wrap_text=True)
    for coordinate, value in CELL_CONTENT.items():
        if isinstance(value, dict):
            value = _rich_value(value["runs"], rich_fonts)
        sheet[coordinate] = value
