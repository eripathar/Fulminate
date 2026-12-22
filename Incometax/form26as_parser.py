
"""
Form 26AS PDF -> Excel Converter v5 (dynamic-schema, robust multi-header)
================================================================
Design goals (per requirements):
 - NO hardcoded column lists. Every column header in every Part sheet is
   read directly from the PDF's own table header rows.
 - Part titles that wrap across multiple physical lines (e.g. "PART A2 -
   Details of Tax Deducted at Source on Sale of Immovable Property u/s
   194IA/ TDS on Rent of Property u/s 194IB / TDS on payment to resident
   contractors and professionals u/s 194M (For Seller/Landlord...)") are
   merged into one full title string, regardless of how many lines they
   wrap onto, and regardless of Part-naming scheme (I,II,III / A,B,C /
   A1,A2 / mixed).
 - Tables spanning multiple PDF pages are stitched using a position-
   ordered event stream (headings + tables merged by vertical coordinate),
   so a table that continues after a page break is not lost or duplicated.
 - The repeating per-page footer ("Assessee PAN: ... Assessment Year: ...")
   is detected and discarded everywhere it appears.
 - "No Transactions Present" Parts are explicitly retained and clearly
   marked in the Summary sheet (not silently dropped, not missing).
 - The "Annual Tax Statement" title, PAN/Name/FY/AY, and Address block
   appear ONLY on the Summary sheet. Part sheets carry only a short
   Part title so the assessee header is not repeated on every sheet.
 - Each logical sub-table ("block") inside a Part -- e.g. an entity/
   deductor header+row, followed by its own nested transaction header+
   rows, followed possibly by a challan-details sub-block -- is rendered
   exactly as it appears in the PDF, using that block's own column names.
 - For entity blocks (blocks whose header contains "Name of ...") that are
   followed by a transaction block, we add our own extra columns after
   the PDF's real columns: a formula-driven computed total (SUM of the
   transaction rows immediately below) and a Validation flag comparing
   it to the PDF's own stated total. These synthetic columns are always
   prefixed "[CHK]" so they are never confused with real PDF columns.
 - Top-of-block subtotal formulas (not bottom), because the entity/
   total row always appears above its transaction detail rows in the
   PDF's own layout -- exactly matching TRACES' own convention.
================================================================
"""

import re
import sys
import argparse
import glob
from pathlib import Path
if __name__ == "__main__" and not __package__:
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from Application.excel_metadata import save_export

import pdfplumber
from openpyxl import Workbook
from openpyxl.styles import Font, PatternFill, Alignment, Border, Side
from openpyxl.utils import get_column_letter

# ---------------------------------------------------------------------------
# Regex patterns (generic, position-independent)
# ---------------------------------------------------------------------------
TAN_RE    = re.compile(r'^[A-Z]{4}\d{5}[A-Z]$')
PAN_RE    = re.compile(r'^[A-Z]{5}\d{4}[A-Z]$')
AMOUNT_RE = re.compile(r'^\(?-?[\d,]+\.\d{1,2}\)?$')

# Matches "PART A -", "PART-I -", "PART A2 -", "Part D -", "PART VIII-" etc.
PART_HEAD_RE = re.compile(r'^PART[\s\-]*([A-Z0-9]+)\s*[-:]?\s*(.*)$', re.IGNORECASE)
# Same pattern but applied to the *whole page text* (DOTALL) so a multi-line
# title is captured in one shot, up to the next "Sr. No." style header line.
PART_BLOCK_RE = re.compile(
    r'PART[\s\-]*([A-Z0-9]+)\s*[-:]?\s*(.*?)(?=\n\s*Sr\.?\s*No\.?\s|\n\s*PART[\s\-]|$)',
    re.IGNORECASE | re.DOTALL
)
FOOTER_RE      = re.compile(r'Assessee\s+PAN\s*:.*Assessment\s+Year\s*:', re.IGNORECASE)
NO_TXN_RE      = re.compile(r'No\s+Transactions\s+Present', re.IGNORECASE)
NAME_HEADER_RE = re.compile(r'Name\s+of\s+', re.IGNORECASE)
SRNO_HEADER_RE = re.compile(r'^Sr\.?\s*No\.?$', re.IGNORECASE)
GROSS_TOTAL_RE = re.compile(r'Gross\s+Total\s+Across', re.IGNORECASE)
STOP_SECTION_RE= re.compile(r'^(Legend|Glossary|Contact\s+Information|Notes:)', re.IGNORECASE)

def clean_amount(v):
    if v is None:
        return None
    s = str(v).strip().replace(',', '')
    if s in ('', '-'):
        return None
    neg = s.startswith('(') and s.endswith(')')
    s = s.strip('()')
    try:
        val = float(s)
        return -val if neg else val
    except ValueError:
        return None

def is_amount(v):
    return bool(v) and bool(AMOUNT_RE.match(str(v).strip()))

def is_tan(v):
    return bool(v) and bool(TAN_RE.match(str(v).strip()))

def is_pan(v):
    return bool(v) and bool(PAN_RE.match(str(v).strip()))

def norm_ws(s):
    return re.sub(r'\s+', ' ', (s or '')).strip()

def row_cells(row):
    """Collapse a pdfplumber table row (list, possibly containing None
    merge-fillers) into a compact list of trimmed, non-empty strings,
    preserving left-to-right order. This keeps header cells and data
    cells aligned consistently because both go through the same collapse."""
    out = []
    for c in row:
        if c is None:
            continue
        c = str(c).replace('\n', ' ').strip()
        if c != '':
            out.append(c)
    return out


# ---------------------------------------------------------------------------
# STEP 1: Extract raw tables + build a position-ordered event stream
# ---------------------------------------------------------------------------
TITLE_CONTINUATION_STOP_RE = re.compile(
    r'^(Sr\.?\s*No\.?|No\.?$|No\s+Transactions\s+Present|Gross\s+Total|'
    r'\(All\s+amount|All\s+amount|Notes?:|\d+\.|\*Notes?:)',
    re.IGNORECASE
)

def _next_table_top_after(table_rows, y):
    tops = [tbl['bbox'][1] for tbl in table_rows if tbl['bbox'][1] > y]
    return min(tops) if tops else None

def _part_title_from_lines(text_lines, idx, table_rows):
    """Build a part title from the heading line plus wrapped continuation lines.

    This avoids the old regex over-capture problem where a wrapped table header
    such as `Sr.\nNo.` caused the title to swallow table text.
    """
    tl = text_lines[idx]
    line = tl['text'].strip()
    m = PART_HEAD_RE.match(line)
    if not m:
        return None

    label = m.group(1).upper()
    pieces = [norm_ws(m.group(2))]
    boundary_y = _next_table_top_after(table_rows, tl['top'])

    j = idx + 1
    while j < len(text_lines):
        nxt = text_lines[j]
        nxt_text = nxt['text'].strip()
        if not nxt_text:
            break
        if boundary_y is not None and nxt['top'] >= boundary_y - 1:
            break
        if PART_HEAD_RE.match(nxt_text) or STOP_SECTION_RE.match(nxt_text):
            break
        if TITLE_CONTINUATION_STOP_RE.match(nxt_text):
            break
        # Continuation lines for long PART A2 / PART F titles usually begin
        # with a section number or parenthetical text. Keep them; ignore generic
        # page notes that are clearly not part of the heading.
        pieces.append(norm_ws(nxt_text))
        j += 1

    return {'type': 'heading', 'y': tl['top'], 'label': label, 'title': norm_ws(' '.join(pieces))}

def extract_raw(pdf_path):
    pages_data = []
    with pdfplumber.open(pdf_path) as pdf:
        for pno, page in enumerate(pdf.pages):
            full_text = page.extract_text() or ""
            text_lines = page.extract_text_lines() or []
            tables = page.find_tables()
            table_rows = []
            for t in tables:
                table_rows.append({'bbox': t.bbox, 'rows': t.extract()})
            table_rows.sort(key=lambda x: x['bbox'][1])

            events = []
            for idx, tl in enumerate(text_lines):
                line_stripped = tl['text'].strip()
                if STOP_SECTION_RE.match(line_stripped):
                    events.append({'type': 'stop', 'y': tl['top']})
                    continue
                if PART_HEAD_RE.match(line_stripped):
                    heading = _part_title_from_lines(text_lines, idx, table_rows)
                    if heading:
                        events.append(heading)

                # Some no-transaction lines are not captured by pdfplumber as a
                # table row. Add them as page-positioned events so the Summary
                # can retain those Parts without creating empty Part sheets.
                if NO_TXN_RE.search(line_stripped):
                    events.append({'type': 'no_txn', 'y': tl['top']})

            for tbl in table_rows:
                events.append({'type': 'table', 'y': tbl['bbox'][1], 'rows': tbl['rows']})
            events.sort(key=lambda e: e['y'])

            pages_data.append({
                'page_no': pno + 1,
                'text': full_text,
                'tables': table_rows,
                'events': events,
            })
    return pages_data

# ---------------------------------------------------------------------------
# STEP 2: Assessee header info (PAN, Name, Address, FY, AY) -- Summary only
# ---------------------------------------------------------------------------
def extract_assessee_info(pages_data):
    info = {'pan': '', 'name': '', 'address': '', 'status': '', 'fy': '', 'ay': ''}
    for t in pages_data[0]['tables']:
        for row in t['rows']:
            cells = row_cells(row)
            if not cells:
                continue
            if cells[0].startswith('Permanent Account Number'):
                for i in range(0, len(cells) - 1, 2):
                    label, val = cells[i], cells[i + 1] if i + 1 < len(cells) else ''
                    if 'PAN' in label and 'Status' not in label:
                        info['pan'] = val
                    elif 'Status' in label:
                        info['status'] = val
                    elif 'Financial Year' in label:
                        info['fy'] = val
                    elif 'Assessment Year' in label:
                        info['ay'] = val
            elif cells[0].startswith('Name of Assessee'):
                info['name'] = cells[1] if len(cells) > 1 else ''
            elif cells[0].startswith('Address of Assessee'):
                raw = row[1] if len(row) > 1 and row[1] else (cells[1] if len(cells) > 1 else '')
                info['address'] = raw.strip() if raw else ''
    return info


# ---------------------------------------------------------------------------
# STEP 3A: Robust table/header normalization
# ---------------------------------------------------------------------------
HEADER_WORDS = {
    'sr', 'no', 'name', 'tan', 'pan', 'gstin', 'arn', 'date', 'amount',
    'tax', 'tds', 'tcs', 'deposited', 'deducted', 'collected', 'status',
    'booking', 'remarks', 'section', 'total', 'number', 'serial', 'challan',
    'acknowledgement', 'certificate', 'transaction', 'financial', 'year',
    'assessment', 'mode', 'refund', 'issued', 'nature', 'interest', 'major',
    'minor', 'head', 'surcharge', 'education', 'cess', 'penalty', 'others',
    'bsr', 'turnover', 'return', 'period', 'application', 'reference', 'default',
    'payment', 'demand', 'seller', 'buyer', 'deductor', 'deductee', 'collector',
}

DATE_RE = re.compile(r'^\d{1,2}-[A-Za-z]{3}-\d{2,4}$')
SECTION_CODE_RE = re.compile(r'^(\d{3}[A-Z]{0,3}|\d{4}[A-Z]?)$')
SRNO_ANY_RE = re.compile(r'^Sr\.?\s*No\.?$', re.IGNORECASE)


def clean_grid_cell(v):
    if v is None:
        return ''
    return norm_ws(str(v).replace('\n', ' '))


def make_grid(raw_rows):
    if not raw_rows:
        return []
    width = max(len(r or []) for r in raw_rows)
    grid = []
    for r in raw_rows:
        row = [clean_grid_cell(c) for c in (r or [])]
        row += [''] * (width - len(row))
        grid.append(row)
    return grid


def nonempty_cells(row):
    return [c for c in row if clean_grid_cell(c)]


def first_nonempty(row):
    for c in row:
        c = clean_grid_cell(c)
        if c:
            return c
    return ''


def is_blank_grid_row(row):
    return not any(clean_grid_cell(c) for c in row)


def is_srno_cell(v):
    return bool(SRNO_ANY_RE.match(clean_grid_cell(v)))


def is_no_txn_grid_row(row):
    return NO_TXN_RE.search(' '.join(nonempty_cells(row)) or '') is not None


def is_footer_grid_row(row):
    return GROSS_TOTAL_RE.search(' '.join(nonempty_cells(row)) or '') is not None


def is_footer_or_note_grid_row(row):
    text = ' '.join(nonempty_cells(row))
    return bool(GROSS_TOTAL_RE.search(text))


def token_set(text):
    return set(re.findall(r'[a-z0-9]+', str(text).lower()))


def header_keyword_count(row):
    toks = token_set(' '.join(nonempty_cells(row)))
    return len(toks & HEADER_WORDS)


def amountish_count(row):
    return sum(1 for c in nonempty_cells(row) if is_amount(c))


def dateish_count(row):
    return sum(1 for c in nonempty_cells(row) if DATE_RE.match(c))


def idish_count(row):
    vals = nonempty_cells(row)
    return sum(1 for c in vals if is_pan(c) or is_tan(c) or SECTION_CODE_RE.match(c))


def row_is_data_like(row):
    """Heuristic: true for transaction/entity rows, false for schema/header rows."""
    vals = nonempty_cells(row)
    if not vals:
        return False
    first = vals[0]
    first_is_number = bool(re.match(r'^\d+$', first))
    if first_is_number and (amountish_count(row) or dateish_count(row) or idish_count(row)):
        return True
    # Rows of all numbers/dates/amounts should be data even if first is not a serial.
    numericish = amountish_count(row) + dateish_count(row) + idish_count(row)
    if numericish >= max(2, len(vals) // 2) and header_keyword_count(row) <= 1:
        return True
    return False


def row_is_header_like(row):
    if is_blank_grid_row(row) or is_no_txn_grid_row(row) or is_footer_grid_row(row):
        return False
    if row_is_data_like(row):
        return False
    vals = nonempty_cells(row)
    if not vals:
        return False
    if is_srno_cell(first_nonempty(row)):
        return True
    return header_keyword_count(row) >= 2


def row_is_header_start(row):
    """A logical new header usually begins with Sr No, but fallback to score."""
    if not row_is_header_like(row):
        return False
    if is_srno_cell(first_nonempty(row)):
        return True
    # Fallback for one-off tables whose first column is e.g. `Section`.
    return header_keyword_count(row) >= 3 and amountish_count(row) == 0 and dateish_count(row) == 0


def row_has_merged_span_signal(row):
    """True when a row visually contains a group header spanning blank cells."""
    for i, c in enumerate(row[:-1]):
        if clean_grid_cell(c) and not clean_grid_cell(row[i + 1]):
            # At least one following blank before the next real label is a span signal.
            return True
    return False


def is_header_child_row(candidate, parent_rows):
    """Return True if `candidate` is a second/third visual header row.

    Important: a new row starting with `Sr. No.` is normally a fresh block, not
    a child row. Multi-level headers in 26AS usually have a blank first cell in
    the child row, e.g. parent `Challan Details` and child `BSR Code | Date ...`.
    """
    if not row_is_header_like(candidate):
        return False
    first = first_nonempty(candidate)
    # A second `Sr. No.` row is almost always a new sub-table, not a child.
    if is_srno_cell(first):
        return False
    # If the previous/header group has no span signal, merging is risky.
    if not any(row_has_merged_span_signal(r) for r in parent_rows):
        return False
    return True


def fill_parent_spans(row):
    """Fill group headers across blank cells until the next real label.

    This is used only for deriving labels, not for deciding which physical
    columns should be emitted.
    """
    out = []
    current = ''
    for c in row:
        c = clean_grid_cell(c)
        if c:
            current = c
            out.append(c)
        else:
            out.append(current)
    return out


def normalize_header_label(parts):
    """Join header levels, removing duplicate/equivalent text."""
    cleaned = []
    seen = set()
    for p in parts:
        p = norm_ws(p)
        if not p:
            continue
        key = _norm_header(p)
        if not key or key in seen:
            continue
        # Avoid parent+child like `Total Amount - Total Amount`.
        if cleaned and (_norm_header(cleaned[-1]) == key or key in _norm_header(cleaned[-1])):
            continue
        seen.add(key)
        cleaned.append(p)
    if not cleaned:
        return ''
    return ' - '.join(cleaned)


def build_normalized_header(header_rows):
    """Return (header, positions, warnings) from one or more visual header rows.

    `positions` maps each logical output column back to the original pdfplumber
    grid column. Single-row headers emit only real non-empty header cells, so
    merged filler columns are not duplicated. Multi-row headers emit columns
    that have a real label in any header row; parent group labels are expanded
    over child labels.
    """
    warnings = []
    if not header_rows:
        return [], [], ['missing header rows']
    width = max(len(r) for r in header_rows)
    hrows = [r + [''] * (width - len(r)) for r in header_rows]
    parent_fill = fill_parent_spans(hrows[0])

    positions = []
    for c in range(width):
        real_here = any(clean_grid_cell(hr[c]) for hr in hrows)
        if real_here:
            positions.append(c)

    if not positions:
        warnings.append('header normalization produced no columns')
        return [], [], warnings

    header = []
    for c in positions:
        parts = []
        # Parent/group level. If the real top cell is blank but a child label is
        # present, use the filled group label so `Challan Details - BSR Code`
        # survives.
        top_real = clean_grid_cell(hrows[0][c])
        top = top_real or (parent_fill[c] if len(hrows) > 1 else '')
        if top:
            parts.append(top)
        for hr in hrows[1:]:
            child = clean_grid_cell(hr[c])
            if child:
                parts.append(child)
        label = normalize_header_label(parts)
        if not label:
            label = f'Unlabeled Column {c + 1}'
            warnings.append(f'unlabeled output column at PDF grid col {c + 1}')
        header.append(label)

    if len(header_rows) > 1:
        warnings.append(f'normalized {len(header_rows)}-row header')
    return header, positions, warnings


def compact_row_by_positions(row, positions):
    """Project a raw pdfplumber grid row onto normalized header positions."""
    vals = []
    used = set(positions or [])
    for c in positions or []:
        vals.append(clean_grid_cell(row[c]) if c < len(row) else '')
    # Keep non-empty data from dropped/unlabeled cells at the end rather than
    # losing it silently. The writer will place extras in an overflow column.
    extras = [clean_grid_cell(v) for i, v in enumerate(row) if i not in used and clean_grid_cell(v)]
    if extras:
        vals.extend(extras)
    return vals


def normalize_multiline_headers(table_rows):
    """Normalize one pdfplumber table into logical row events.

    Returned events are dictionaries:
      - {'kind': 'header', 'header': [...], 'positions': [...], 'warnings': [...]}
      - {'kind': 'row', 'cells': [...]}
      - {'kind': 'footer', 'cells': [...]}
      - {'kind': 'no_txn'}

    The function is intentionally generic. It does not special-case Part V/IX;
    it detects consecutive visual header rows and expands parent group labels
    over child labels while preserving original column alignment.
    """
    grid = make_grid(table_rows)
    events = []
    i = 0
    current_positions = None
    while i < len(grid):
        row = grid[i]
        if is_blank_grid_row(row):
            i += 1
            continue
        joined = ' '.join(nonempty_cells(row))
        if FOOTER_RE.search(joined):
            i += 1
            continue
        if is_no_txn_grid_row(row):
            events.append({'kind': 'no_txn'})
            i += 1
            continue
        if is_footer_grid_row(row):
            events.append({'kind': 'footer', 'cells': row_cells(row)})
            i += 1
            continue

        if row_is_header_start(row):
            header_rows = [row]
            j = i + 1
            # Merge only immediate child header rows. Do not skip blank rows here;
            # a blank followed by another `Sr No` is a new sub-table in 26AS.
            while j < len(grid) and is_header_child_row(grid[j], header_rows):
                header_rows.append(grid[j])
                j += 1
            header, positions, warnings = build_normalized_header(header_rows)
            current_positions = positions
            events.append({
                'kind': 'header',
                'header': header,
                'positions': positions,
                'warnings': warnings,
            })
            i = j
            continue

        # Data or stray row. Use the current table's normalized positions when
        # available; otherwise fall back to compact non-empty cells so page
        # continuations without a repeated header still attach correctly.
        if current_positions:
            cells = compact_row_by_positions(row, current_positions)
            # If the projection yields only blanks but the raw row has data,
            # fall back to compact cells.
            if not any(clean_grid_cell(c) for c in cells):
                cells = row_cells(row)
        else:
            cells = row_cells(row)
        if cells:
            events.append({'kind': 'row', 'cells': cells})
        i += 1
    return events

# ---------------------------------------------------------------------------
# STEP 3: Parse each Part into an ordered list of dynamic "blocks".
# A block = (header_cells, is_entity, rows[list of raw-cell-lists]).
# Header cells are taken verbatim from the PDF -- nothing hardcoded.
# ---------------------------------------------------------------------------
def parse_parts(pages_data):
    parts = {}
    part_order = []
    current_part_label = None
    current_block = None
    stop_parsing = False

    def start_part(label, title):
        if label not in parts:
            parts[label] = {'title': title or label, 'blocks': [], 'no_txn': False, 'warnings': []}
            part_order.append(label)
        elif title and len(title) > len(parts[label]['title']):
            parts[label]['title'] = title
        return label

    def start_block(part, header, warnings=None):
        is_entity = any(NAME_HEADER_RE.search(h or '') for h in header)
        block = {
            'header': header,
            'is_entity': is_entity,
            'rows': [],
            'footer_rows': [],
            'warnings': warnings or [],
        }
        part['blocks'].append(block)
        return block

    for page in pages_data:
        if stop_parsing:
            break
        for ev in page['events']:
            if ev['type'] == 'stop':
                stop_parsing = True
                break
            if ev['type'] == 'heading':
                current_part_label = start_part(ev['label'], ev['title'])
                current_block = None
                continue
            if current_part_label is None:
                continue
            part = parts[current_part_label]
            if ev['type'] == 'no_txn':
                part['no_txn'] = True
                current_block = None
                continue
            if ev['type'] != 'table':
                continue

            for nev in normalize_multiline_headers(ev['rows']):
                kind = nev['kind']
                if kind == 'no_txn':
                    part['no_txn'] = True
                    current_block = None
                    continue
                if kind == 'header':
                    header = nev.get('header') or []
                    warnings = nev.get('warnings') or []
                    current_block = start_block(part, header, warnings)
                    if warnings:
                        part['warnings'].extend(warnings)
                    continue
                if kind == 'footer':
                    if current_block is not None:
                        current_block['footer_rows'].append(nev.get('cells') or [])
                    continue
                if kind == 'row':
                    cells = nev.get('cells') or []
                    if not cells:
                        continue
                    if current_block is None:
                        current_block = start_block(part, [], ['data row appeared before a header'])
                        part['warnings'].append('data row appeared before a header')
                    current_block['rows'].append(cells)
                    continue
        if stop_parsing:
            break
    return parts, part_order

# ---------------------------------------------------------------------------
# STEP 4: column-matching helpers for validation formulas
# ---------------------------------------------------------------------------
def find_col(header, must_have_all, must_not_have=()):
    for i, h in enumerate(header):
        hl = h.lower()
        if all(k in hl for k in must_have_all) and not any(k in hl for k in must_not_have):
            return i
    return None

def amount_like_cols(header):
    """Return list of column indices in `header` that represent monetary
    amount fields, keyed loosely so it works whether the PDF calls it
    'Amount Paid/Credited', 'Amount Paid/Debited', 'Total Tax Deducted#',
    'TDS Deposited', 'Total Transaction Amount', etc."""
    idxs = []
    for i, h in enumerate(header):
        hl = h.lower()
        if any(k in hl for k in ('amount', 'tax', 'deposited', 'total')):
            idxs.append(i)
    return idxs



def _norm_header(h):
    return re.sub(r'[^a-z0-9]+', ' ', str(h or '').lower()).strip()

def _has_any(text, words):
    return any(w in text for w in words)

def _score_header_for_role(header_text, role):
    """Score a PDF header for one summary role.

    The scoring is intentionally generic: it does not depend on Part letters.
    It prefers explicit `Total ...` columns over detail columns and avoids date /
    status / remarks columns. Only one source column is selected per role.
    """
    h = _norm_header(header_text)
    if not h:
        return None
    if _has_any(h, ('date', 'status', 'booking', 'remark', 'section', 'serial', 'sr no', 'number', 'tan', 'pan', 'gstin', 'arn')):
        # `TDS Certificate Number` and `Date of Deposit` are not monetary.
        if not ('amount' in h or 'tax' in h or 'turnover' in h or 'deposited' in h):
            return None
        if 'date' in h:
            return None

    if role == 'amount':
        # GSTR-3B: prefer Total Turnover over Taxable Turnover.
        if 'total turnover' in h:
            return 120
        if 'turnover' in h and 'taxable' not in h:
            return 100
        if 'taxable turnover' in h:
            return 55
        if 'amount deposited' in h:
            return None
        if 'amount' in h and not _has_any(h, ('tax', 'tds', 'tcs', 'deposited', 'surcharge', 'cess', 'penalty', 'interest', 'fee')):
            score = 75
            if 'total' in h:
                score += 25
            if 'transaction' in h:
                score += 10
            if _has_any(h, ('paid', 'credited', 'debited', 'refund')):
                score += 5
            return score
        return None

    if role == 'tax':
        if _has_any(h, ('deposited', 'deposit')):
            return None
        if 'total tax' in h:
            return 120
        if 'tax deducted' in h or 'tax collected' in h:
            return 105 if 'total' in h else 90
        # Generic Part C style column: `Tax`; also keep fallback for PDFs that
        # call it simply `Tax` without the word Total.
        if h == 'tax' or h.endswith(' tax') or h.startswith('tax '):
            return 75
        return None

    if role == 'deposited':
        if 'date' in h:
            return None
        if 'deposited' in h or 'amount deposited' in h:
            score = 95
            if 'total' in h:
                score += 20
            if _has_any(h, ('tds', 'tcs')):
                score += 5
            return score
        return None

    return None

def choose_role_col(header, role):
    candidates = []
    for idx, h in enumerate(header or []):
        score = _score_header_for_role(h, role)
        if score is not None:
            candidates.append((score, idx, h))
    if not candidates:
        return None
    # Highest score wins; leftmost wins ties for stable behavior.
    candidates.sort(key=lambda x: (-x[0], x[1]))
    return candidates[0][1]

def choose_role_cols(header):
    return {role: choose_role_col(header, role) for role in ('amount', 'tax', 'deposited')}

def role_label(role):
    return {'amount': 'Amount', 'tax': 'Tax', 'deposited': 'Deposited'}[role]

def quote_sheet(sheet_name):
    return "'" + str(sheet_name).replace("'", "''") + "'"

def col_range(sheet_name, col_letter):
    s = quote_sheet(sheet_name)
    return f"{s}!${col_letter}:${col_letter}"

def selected_role_notes(role_cols, header):
    notes = []
    for role in ('amount', 'tax', 'deposited'):
        idx = role_cols.get(role)
        if idx is not None and idx < len(header):
            notes.append(f"{role_label(role)}: {header[idx]}")
    return '; '.join(notes) if notes else 'No suitable amount/tax/deposited column found'

def needs_caution(part_title, role_cols, header):
    """Flag non-credit style summary sources.

    We avoid Part-letter rules. The caution is based on the selected columns and
    title: generic tax / turnover / tax-paid tables are not necessarily TDS/TCS.
    """
    title = _norm_header(part_title)
    selected = ' '.join(_norm_header(header[idx]) for idx in role_cols.values() if idx is not None and idx < len(header))
    if 'turnover' in selected or 'gstr' in title:
        return True
    if 'tax paid' in title or 'other than tds' in title or 'refund' in title:
        return True
    if role_cols.get('tax') is not None:
        tax_header = _norm_header(header[role_cols['tax']])
        if not _has_any(tax_header, ('tds', 'tcs', 'deducted', 'collected')):
            return True
    return False

def has_any_data_rows(part):
    return any(b.get('rows') for b in part.get('blocks', []))

# ---------------------------------------------------------------------------
# STEP 5: Excel writer
# ---------------------------------------------------------------------------
HEADER_FILL = PatternFill("solid", fgColor="1F4E78")
HEADER_FONT = Font(bold=True, color="FFFFFF")
BLOCKHDR_FILL = PatternFill("solid", fgColor="8EA9DB")
TOTAL_FILL  = PatternFill("solid", fgColor="D9E1F2")
BAD_FILL    = PatternFill("solid", fgColor="FFC7CE")
OK_FONT     = Font(color="006100")
BAD_FONT    = Font(color="9C0006")
CHK_FONT    = Font(italic=True, color="404040")
THIN = Side(style="thin", color="B0B0B0")
BORDER = Border(left=THIN, right=THIN, top=THIN, bottom=THIN)

def sheet_title_for(label):
    return f"Part-{label}"[:31]

def autofit(ws, ncols, base_widths=None):
    for ci in range(1, ncols + 1):
        w = base_widths[ci - 1] if base_widths and ci - 1 < len(base_widths) else 16
        ws.column_dimensions[get_column_letter(ci)].width = w


def write_part_sheet(wb, label, part):
    """Write a populated Part sheet and return metadata for Summary formulas.

    The visible PDF-extracted content stays dynamic: headers are copied from the
    PDF. Hidden [SYS] columns are added at the far right so the Summary can use
    SUMIFS without hardcoded row ranges or copied totals.
    """
    ws = wb.create_sheet(sheet_title_for(label))
    sheet_name = ws.title
    ws['A1'] = f"Part {label}: {part['title']}"
    ws['A1'].font = Font(bold=True, size=11)
    ws.merge_cells('A1:H1')
    ws.row_dimensions[1].height = 18

    r = 3
    max_cols_used = 1
    if not has_any_data_rows(part):
        return None

    # First pass: write the original PDF-extracted blocks and remember exact rows.
    for block in part['blocks']:
        header = block['header']
        rows = block['rows']
        block['_excel_header_row'] = None
        block['_excel_data_start'] = None
        block['_excel_data_end'] = None
        block['_excel_footer_start'] = None
        block['_excel_footer_end'] = None
        block['_chk_cols_by_role'] = {}
        block['_chk_validation_col'] = None

        if not header and not rows:
            continue

        if header:
            block['_excel_header_row'] = r
            for ci, colname in enumerate(header, start=1):
                cell = ws.cell(row=r, column=ci, value=colname)
                cell.font = HEADER_FONT
                cell.fill = BLOCKHDR_FILL if not block['is_entity'] else HEADER_FILL
                cell.border = BORDER

            if block['is_entity']:
                role_cols = choose_role_cols(header)
                chk_col = len(header) + 1
                for role in ('amount', 'tax', 'deposited'):
                    idx = role_cols.get(role)
                    if idx is None:
                        continue
                    block['_chk_cols_by_role'][role] = chk_col
                    c = ws.cell(row=r, column=chk_col, value=f"[CHK] Computed {role_label(role)}: {header[idx]}")
                    c.font = HEADER_FONT
                    c.fill = HEADER_FILL
                    c.border = BORDER
                    chk_col += 1
                block['_chk_validation_col'] = chk_col
                vc = ws.cell(row=r, column=chk_col, value="[CHK] Validation")
                vc.font = HEADER_FONT
                vc.fill = HEADER_FILL
                vc.border = BORDER
                max_cols_used = max(max_cols_used, chk_col)
            r += 1

        if rows:
            block['_excel_data_start'] = r
            for row_vals in rows:
                vals = row_vals
                n = min(len(header), len(vals)) if header else len(vals)
                for ci in range(1, n + 1):
                    v = vals[ci - 1]
                    cell = ws.cell(row=r, column=ci, value=clean_amount(v) if is_amount(v) else v)
                    if is_amount(v):
                        cell.number_format = '#,##0.00'
                    cell.border = BORDER
                if len(vals) > n:
                    overflow_col = (len(header) if header else n) + 50
                    ws.cell(row=r, column=overflow_col,
                            value="EXTRA: " + " | ".join(vals[n:])).font = CHK_FONT
                    max_cols_used = max(max_cols_used, overflow_col)
                r += 1
            block['_excel_data_end'] = r - 1

        if block['footer_rows']:
            block['_excel_footer_start'] = r
            for foot in block['footer_rows']:
                for ci, v in enumerate(foot, start=1):
                    cell = ws.cell(row=r, column=ci, value=clean_amount(v) if is_amount(v) else v)
                    cell.font = Font(italic=True)
                    cell.border = BORDER
                r += 1
            block['_excel_footer_end'] = r - 1

        max_cols_used = max(max_cols_used, len(header) if header else 0)
        r += 1

    # Second pass: add entity-vs-detail validation formulas. Role-based matching
    # avoids off-by-one and wrong-column comparisons.
    for bi, block in enumerate(part['blocks']):
        if not block.get('is_entity') or not block.get('rows'):
            continue
        header = block['header']
        role_cols = choose_role_cols(header)
        entity_start = block.get('_excel_data_start')
        entity_end = block.get('_excel_data_end')
        if not entity_start or not entity_end:
            continue

        next_block = part['blocks'][bi + 1] if bi + 1 < len(part['blocks']) else None
        comparable = (
            next_block and next_block.get('rows') and not next_block.get('is_entity')
            and next_block.get('_excel_data_start') and next_block.get('_excel_data_end')
        )
        detail_role_cols = choose_role_cols(next_block['header']) if comparable else {}
        detail_start = next_block.get('_excel_data_start') if comparable else None
        detail_end = next_block.get('_excel_data_end') if comparable else None

        for entity_row in range(entity_start, entity_end + 1):
            comparisons = []
            for role in ('amount', 'tax', 'deposited'):
                stated_idx = role_cols.get(role)
                chk_col = block['_chk_cols_by_role'].get(role)
                detail_idx = detail_role_cols.get(role) if comparable else None
                if stated_idx is None or chk_col is None:
                    continue
                chk_cell_ref = f"{get_column_letter(chk_col)}{entity_row}"
                stated_cell_ref = f"{get_column_letter(stated_idx + 1)}{entity_row}"
                cell = ws.cell(row=entity_row, column=chk_col)
                if detail_idx is not None and detail_start and detail_end and detail_end >= detail_start:
                    detail_col_letter = get_column_letter(detail_idx + 1)
                    cell.value = f"=SUM({detail_col_letter}{detail_start}:{detail_col_letter}{detail_end})"
                    comparisons.append(f"ABS({stated_cell_ref}-{chk_cell_ref})<1")
                else:
                    cell.value = "n/a"
                cell.number_format = '#,##0.00'
                cell.fill = TOTAL_FILL
                cell.border = BORDER

            vcol = block.get('_chk_validation_col')
            if vcol:
                if comparisons:
                    vformula = f'=IF(AND({",".join(comparisons)}),"Match","Mismatch")'
                    vcell = ws.cell(row=entity_row, column=vcol, value=vformula)
                    vcell.font = OK_FONT
                else:
                    vcell = ws.cell(row=entity_row, column=vcol, value="No comparable txn rows")
                    vcell.font = CHK_FONT
                vcell.fill = TOTAL_FILL
                vcell.border = BORDER
                max_cols_used = max(max_cols_used, vcol)

    # Third pass: add hidden system columns consumed by the Summary sheet.
    sys_start = max_cols_used + 2
    sys_cols = {
        'include': sys_start,
        'source': sys_start + 1,
        'amount': sys_start + 2,
        'tax': sys_start + 3,
        'deposited': sys_start + 4,
        'validation': sys_start + 5,
        'note': sys_start + 6,
    }
    sys_headers = {
        'include': '[SYS] Include In Summary',
        'source': '[SYS] Summary Source',
        'amount': '[SYS] Summary Amount',
        'tax': '[SYS] Summary Tax',
        'deposited': '[SYS] Summary Deposited',
        'validation': '[SYS] Summary Validation',
        'note': '[SYS] Summary Note',
    }
    sys_header_row = 2
    for key, col in sys_cols.items():
        c = ws.cell(row=sys_header_row, column=col, value=sys_headers[key])
        c.font = HEADER_FONT
        c.fill = HEADER_FILL
        c.border = BORDER
        ws.column_dimensions[get_column_letter(col)].hidden = True

    source_notes = []
    caution = False
    summary_source = None
    used_any = False

    entity_blocks = [b for b in part['blocks'] if b.get('is_entity') and b.get('rows')]
    if entity_blocks:
        summary_source = 'entity'
        for block in entity_blocks:
            header = block['header']
            role_cols = choose_role_cols(header)
            if not any(idx is not None for idx in role_cols.values()):
                continue
            note = selected_role_notes(role_cols, header)
            if note not in source_notes:
                source_notes.append(note)
            caution = caution or needs_caution(part.get('title', ''), role_cols, header)
            validation_col = block.get('_chk_validation_col')
            for row in range(block['_excel_data_start'], block['_excel_data_end'] + 1):
                used_any = True
                ws.cell(row=row, column=sys_cols['include'], value=1)
                ws.cell(row=row, column=sys_cols['source'], value='ENTITY')
                for role in ('amount', 'tax', 'deposited'):
                    idx = role_cols.get(role)
                    target_col = sys_cols[role]
                    if idx is not None:
                        src_ref = f"{get_column_letter(idx + 1)}{row}"
                        ws.cell(row=row, column=target_col, value=f"=IFERROR({src_ref},0)")
                    else:
                        ws.cell(row=row, column=target_col, value=0)
                    ws.cell(row=row, column=target_col).number_format = '#,##0.00'
                if validation_col:
                    ws.cell(row=row, column=sys_cols['validation'], value=f"={get_column_letter(validation_col)}{row}")
                else:
                    ws.cell(row=row, column=sys_cols['validation'], value="No validation")
                ws.cell(row=row, column=sys_cols['note'], value=note)
    else:
        summary_source = 'table'
        for block in part['blocks']:
            if not block.get('rows') or block.get('is_entity'):
                continue
            header = block['header']
            role_cols = choose_role_cols(header)
            if not any(idx is not None for idx in role_cols.values()):
                continue
            note = selected_role_notes(role_cols, header)
            if note not in source_notes:
                source_notes.append(note)
            caution = caution or needs_caution(part.get('title', ''), role_cols, header)
            for row in range(block['_excel_data_start'], block['_excel_data_end'] + 1):
                used_any = True
                ws.cell(row=row, column=sys_cols['include'], value=1)
                ws.cell(row=row, column=sys_cols['source'], value='TABLE')
                for role in ('amount', 'tax', 'deposited'):
                    idx = role_cols.get(role)
                    target_col = sys_cols[role]
                    if idx is not None:
                        src_ref = f"{get_column_letter(idx + 1)}{row}"
                        ws.cell(row=row, column=target_col, value=f"=IFERROR({src_ref},0)")
                    else:
                        ws.cell(row=row, column=target_col, value=0)
                    ws.cell(row=row, column=target_col).number_format = '#,##0.00'
                ws.cell(row=row, column=sys_cols['validation'], value="")
                ws.cell(row=row, column=sys_cols['note'], value=note)

    if not source_notes:
        source_notes = ['No suitable amount/tax/deposited column found']
    base_note = f"Used {summary_source or 'no'} rows via SUMIFS. " + ' | '.join(source_notes)
    all_warnings = []
    for w in part.get('warnings', []):
        if w and w not in all_warnings:
            all_warnings.append(w)
    for b in part.get('blocks', []):
        for w in b.get('warnings', []):
            if w and w not in all_warnings:
                all_warnings.append(w)
    if all_warnings:
        base_note += ". Parser notes: " + '; '.join(all_warnings[:5])
    if caution:
        base_note += ". Not TDS / TCS, proceed with caution."

    autofit(ws, max(sys_start - 1, 8))
    ws.freeze_panes = "A2"
    return {
        'sheet_name': sheet_name,
        'sys_cols': {k: get_column_letter(v) for k, v in sys_cols.items()},
        'notes': base_note,
        'has_summary_source': used_any,
        'source_kind': summary_source,
    }

def _excel_string_literal(text):
    return '"' + str(text).replace('"', '""') + '"'

def write_summary(wb, info, parts, part_order, pdf_name, part_sheet_meta):
    ws = wb.create_sheet("Summary", 0)
    ws['A1'] = "Form 26AS Summary"
    ws['A1'].font = Font(bold=True, size=14)
    ws.merge_cells('A1:H1')

    ws['A2'] = "PAN"; ws['B2'] = info['pan']
    ws['C2'] = "Name"; ws['D2'] = info['name']
    ws['E2'] = "FY"; ws['F2'] = info['fy']
    ws['G2'] = "AY"; ws['H2'] = info['ay']
    for c in ('A2', 'C2', 'E2', 'G2'):
        ws[c].font = Font(bold=True)

    ws['A3'] = "Address"; ws['A3'].font = Font(bold=True)
    ws['B3'] = info['address']
    ws['B3'].alignment = Alignment(wrap_text=True)
    ws.merge_cells('B3:H3')
    ws.row_dimensions[3].height = 30

    header_row = 5
    cols = ['Part', 'Title', 'Status', 'Entity Count',
            'Total Amount (Rs.)', 'Total Tax (Rs.)', 'Total Deposited (Rs.)', 'Notes']
    for ci, col in enumerate(cols, start=1):
        cell = ws.cell(row=header_row, column=ci, value=col)
        cell.font = HEADER_FONT
        cell.fill = HEADER_FILL
        cell.border = BORDER

    r = header_row + 1
    for label in part_order:
        part = parts[label]
        meta = part_sheet_meta.get(label)
        status = "Has Data" if has_any_data_rows(part) else "No Transactions Present"
        entity_count = sum(len(b.get('rows', [])) for b in part['blocks'] if b.get('is_entity'))

        ws.cell(row=r, column=1, value=f"Part-{label}")
        ws.cell(row=r, column=2, value=part['title'][:160])
        ws.cell(row=r, column=3, value=status)
        ws.cell(row=r, column=4, value=entity_count)

        if meta and meta.get('has_summary_source'):
            sheet = meta['sheet_name']
            sc = meta['sys_cols']
            include_range = col_range(sheet, sc['include'])
            for ci, role in ((5, 'amount'), (6, 'tax'), (7, 'deposited')):
                sum_range = col_range(sheet, sc[role])
                formula = f"=IFERROR(SUMIFS({sum_range},{include_range},1),0)"
                cell = ws.cell(row=r, column=ci, value=formula)
                cell.number_format = '#,##0.00'

            validation_range = col_range(sheet, sc['validation'])
            note_literal = _excel_string_literal(meta['notes'])
            note_formula = (
                f"=IF(COUNTIF({validation_range},\"Mismatch\")>0,"
                f"\"Validation mismatch found; \"&{note_literal},"
                f"IF(COUNTIF({validation_range},\"No comparable*\")>0,"
                f"\"Validation not available for some rows; \"&{note_literal},"
                f"{note_literal}))"
            )
            ws.cell(row=r, column=8, value=note_formula)
        else:
            for ci in (5, 6, 7):
                ws.cell(row=r, column=ci, value=0).number_format = '#,##0.00'
            if status == "No Transactions Present":
                note = "No Transactions Present. No separate Part sheet created."
            else:
                note = "Has data, but no suitable amount/tax/deposited column was identified."
            ws.cell(row=r, column=8, value=note)

        for ci in range(1, 9):
            ws.cell(row=r, column=ci).border = BORDER
            if status == "No Transactions Present":
                ws.cell(row=r, column=ci).fill = PatternFill("solid", fgColor="F2F2F2")
        r += 1

    autofit(ws, 8, [10, 62, 24, 13, 18, 18, 18, 70])
    ws.freeze_panes = "A6"


# ---------------------------------------------------------------------------
# MAIN / BATCH DRIVER
# ---------------------------------------------------------------------------
def next_available_path(path):
    """Return path, or path_v2/path_v3/... if the target already exists."""
    p = Path(path)
    if not p.exists():
        return p
    for version in range(2, 10000):
        candidate = p.with_name(f"{p.stem}_v{version}{p.suffix}")
        if not candidate.exists():
            return candidate
    raise RuntimeError(f"Could not find an available output name for {p}")

def build_26as_excel_path(pdf_path, pan=None, assessment_year=None):
    pdf = Path(pdf_path)
    pan_value = str(pan or "").strip().upper()
    ay_value = str(assessment_year or "").strip()
    if pan_value and ay_value:
        return pdf.with_name(f"{pan_value}-{ay_value}-26AS.xlsx")
    if pan_value:
        return pdf.with_name(f"{pan_value}-26AS.xlsx")
    return pdf.with_suffix(".xlsx")

def convert(pdf_path, out_path=None, overwrite=False):
    pdf_path = Path(pdf_path)
    if out_path is None:
        out_path = pdf_path.with_suffix('.xlsx')
    else:
        out_path = Path(out_path)
    if not overwrite:
        out_path = next_available_path(out_path)

    pages_data = extract_raw(str(pdf_path))
    parts, part_order = parse_parts(pages_data)
    first_page = pages_data[0]["text"] if pages_data else ""
    if not parts and not re.search(r"(?im)^\s*(?:form\s+(?:no\.?\s*)?26as|annual tax statement)\b", first_page):
        raise ValueError("The PDF could not be recognized as Form 26AS.")
    info = extract_assessee_info(pages_data)
    wb = Workbook()
    wb.remove(wb.active)

    # Do NOT create empty/no-transaction Part sheets. Keep those Parts in the
    # Summary only, per user requirement.
    part_sheet_meta = {}
    for label in part_order:
        part = parts[label]
        if has_any_data_rows(part):
            meta = write_part_sheet(wb, label, part)
            if meta:
                part_sheet_meta[label] = meta

    write_summary(wb, info, parts, part_order, str(pdf_path), part_sheet_meta)
    # Ask Excel/LibreOffice to recalculate formula-driven Summary totals and
    # validation notes when the workbook is opened.
    try:
        wb.calculation.calcMode = 'auto'
        wb.calculation.fullCalcOnLoad = True
        wb.calculation.forceFullCalc = True
    except Exception:
        pass
    save_export(wb, str(out_path), '26as', names=(info["name"],), fy=info["fy"])
    return str(out_path)

def convert_26as_pdf_to_excel(pdf_path, out_path=None, pan=None, assessment_year=None):
    if out_path is None:
        out_path = build_26as_excel_path(pdf_path, pan=pan, assessment_year=assessment_year)
    return Path(convert(pdf_path, out_path, overwrite=True))

def convert_folder(folder_path, pan=None, assessment_year=None, overwrite=True):
    folder = Path(folder_path)
    outputs = []
    for pdf_path in sorted(folder.glob("*.pdf")):
        out_path = build_26as_excel_path(pdf_path, pan=pan, assessment_year=assessment_year)
        outputs.append(Path(convert(pdf_path, out_path, overwrite=overwrite)))
    return outputs

def resolve_pdf_inputs(inputs, recursive=False):
    """Resolve file, folder, or glob arguments into a de-duplicated PDF list.

    Only PDFs are considered. Existing .xlsx files are intentionally ignored.
    """
    if not inputs:
        inputs = ['.']

    pdfs = []
    for item in inputs:
        p = Path(item)
        if p.is_file():
            if p.suffix.lower() == '.pdf':
                pdfs.append(p)
            continue
        if p.is_dir():
            iterator = p.rglob('*.pdf') if recursive else p.glob('*.pdf')
            pdfs.extend(sorted(iterator))
            continue
        for match in glob.glob(item, recursive=recursive):
            mp = Path(match)
            if mp.is_file() and mp.suffix.lower() == '.pdf':
                pdfs.append(mp)

    seen = set()
    unique = []
    for p in pdfs:
        key = str(p.resolve())
        if key not in seen:
            seen.add(key)
            unique.append(p)
    return unique

def convert_many(inputs=None, out_dir=None, recursive=False, overwrite=False):
    pdfs = resolve_pdf_inputs(inputs or ['.'], recursive=recursive)
    if out_dir is not None:
        out_dir = Path(out_dir)
        out_dir.mkdir(parents=True, exist_ok=True)

    outputs = []
    for pdf in pdfs:
        if out_dir is None:
            out_path = pdf.with_suffix('.xlsx')
        else:
            out_path = out_dir / f"{pdf.stem}.xlsx"
        outputs.append(convert(str(pdf), str(out_path), overwrite=overwrite))
    return outputs

def main(argv=None):
    parser = argparse.ArgumentParser(
        description="Convert Form 26AS PDF file(s) to Excel. Pass a PDF, folder, or glob."
    )
    parser.add_argument(
        'inputs', nargs='*',
        help="PDF file(s), folder(s), or glob(s). Defaults to the current folder."
    )
    parser.add_argument(
        '--out-dir', default=None,
        help="Optional folder for generated .xlsx files. Defaults beside each PDF."
    )
    parser.add_argument(
        '--recursive', action='store_true',
        help="When an input is a folder or ** glob, include PDFs recursively."
    )
    parser.add_argument(
        '--overwrite', action='store_true',
        help="Overwrite existing .xlsx outputs. By default, _v2/_v3 names are used instead."
    )
    args = parser.parse_args(argv)

    outputs = convert_many(
        args.inputs or ['.'],
        out_dir=args.out_dir,
        recursive=args.recursive,
        overwrite=args.overwrite,
    )
    if not outputs:
        print("No PDF files found.", file=sys.stderr)
        return 1
    for out in outputs:
        print(f"Saved: {out}")
    return 0

if __name__ == "__main__":
    raise SystemExit(main())
