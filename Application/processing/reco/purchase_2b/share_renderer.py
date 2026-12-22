"""Canonical letter content and deterministic plain/HTML presentation."""
from __future__ import annotations

from decimal import ROUND_HALF_UP, Decimal
from html import escape

from Application.business_rules.gstin_validation import validate_supplier_gstin
from ...clients.folders import is_valid_gstin
from .doc_types import B2B, CREDIT_NOTE

SHARE_BRANDING_ENABLED = True
DEFAULT_OPENING = "Dear"
BRANDING = "Prepared with Fulminate"
PAY_ON_TIME = "We pay on time when you file on time. Compliance is a 2-way street!"
COLUMNS = {"invoice_no": "Inv. No.", "date": "Date", "gstin": "GSTIN", "supplier": "Supplier",
           "invoice_value": "Inv. Value", "gst": "GST"}
AMOUNTS = {"invoice_value", "gst"}
CURRENCY_SUFFIX = " (₹)"
PAISE = Decimal("0.01")
DEFAULT_COLUMNS = {"client": tuple(COLUMNS), "supplier": tuple(k for k in COLUMNS if k != "supplier")}
UNIDENTIFIED = "Supplier not identified"
NO_GSTIN_WARNING = ("Some suppliers have no valid GSTIN; their rows are grouped by exact supplier name, "
                    "or kept separate when unnamed. Verify recipients before sharing.")


def _single_line(value):
    return " ".join(str(value or "").split())


def _paise(value):
    """Portal-style half-up rounding, so Excel float noise never reaches a message."""
    return None if value is None else value.quantize(PAISE, rounding=ROUND_HALF_UP)


def _money(value):
    if value is None:
        return ""
    value = _paise(value)
    whole, _, fraction = format(abs(value), "f").partition(".")
    tail = whole[-3:]
    prefix = whole[:-3]
    while prefix:
        tail = prefix[-2:] + "," + tail
        prefix = prefix[:-2]
    return ("-" if value < 0 else "") + tail + "." + fraction


def valid_gstin(row):
    """The row's GSTIN when it is a valid GSTIN; placeholders and blanks give ""."""
    gstin = _single_line(row["gstin"]).upper()
    return gstin if is_valid_gstin(gstin) or validate_supplier_gstin(gstin).is_valid else ""


def supplier_key(row, fallback):
    """Valid GSTIN, else the exact supplier name (case and spacing ignored), else the row alone.
    Different valid GSTINs are never merged, and no fuzzy matching is used."""
    if gstin := valid_gstin(row):
        return ("gstin", gstin)
    name = _single_line(row["supplier"]).casefold()
    return ("name", name) if name else ("row", fallback)


def group_suppliers(rows):
    groups = {}
    for index, row in enumerate(rows):
        groups.setdefault(supplier_key(row, index), []).append(row)
    return list(groups.values())


def _shows_doc_type(row):
    return bool(row["doc_type"]) and row["doc_type"] != B2B


def gst_total(rows):
    """Signed GST total as text, or "" when any row lacks GST; a partial sum must not look complete."""
    if any(r["gst"] is None for r in rows):
        return ""
    return _rupees(_paise(sum((r["gst"] for r in rows), Decimal(0))))


def _cell(row, key):
    return valid_gstin(row) if key == "gstin" else _single_line(row[key])


def _display_keys(rows, columns):
    keys = list(columns)
    if any(_shows_doc_type(row) for row in rows):
        keys.insert(keys.index("date") + 1 if "date" in keys else 0, "doc_type")
    return keys


def _totals(rows, keys, missing):
    if len(rows) < 2:
        return {}
    # Sum source values and round once; a partial sum must not masquerade as complete.
    return {key: _paise(sum((row[key] for row in rows), Decimal(0)))
            for key in keys if key in AMOUNTS and COLUMNS[key] not in missing}


def _table(rows, columns):
    keys = _display_keys(rows, columns)
    headers = ["#", *(COLUMNS[key] + CURRENCY_SUFFIX if key in AMOUNTS else COLUMNS.get(key, "Doc. Type") for key in keys)]
    cells = [[str(i), *(_money(row[key]) if key in AMOUNTS else _cell(row, key) for key in keys)]
             for i, row in enumerate(rows, 1)]
    missing = [COLUMNS[key] for key in keys if key in AMOUNTS and any(row[key] is None for row in rows)]
    sums = _totals(rows, keys, missing)
    totals = ["Total", *(_money(sums[key]) if key in sums else "" for key in keys)] if sums else []
    return headers, cells, totals, missing


def _rupees(value):
    return ("-" if value < 0 else "") + "₹" + _money(abs(value))


def _text_rupees(value):
    """WhatsApp amounts: whole rupees without decimals, otherwise two (₹1,180 · ₹1,18,000.50 · -₹1,250.50)."""
    shown = _rupees(_paise(value))
    return shown[:-3] if shown.endswith(".00") else shown


def _party_lines(row, columns):
    """Bold supplier name, then its GSTIN, each only when selected and available."""
    lines = [f"*{name}*"] if "supplier" in columns and (name := _single_line(row["supplier"])) else []
    if "gstin" in columns and (gstin := valid_gstin(row)):
        lines.append(f"[GSTIN: {gstin}]")
    return lines


def group_heading(row, columns):
    """Supplier block heading; a row with neither a name nor a valid GSTIN is marked rather than left under the previous supplier."""
    lines = _party_lines(row, columns)
    if not lines and {"supplier", "gstin"} & set(columns) and not valid_gstin(row) and not _single_line(row["supplier"]):
        lines = [f"*{UNIDENTIFIED}*"]
    return lines


def _whatsapp_list(groups, columns, missing, *, headed):
    """Labelled lines per document, grouped by supplier; no tables, so it reads the same on any phone."""
    blocks, serial = [], 0
    for group in groups:
        if headed and (heading := group_heading(group[0], columns)):
            blocks.append("\n".join(heading))
        for row in group:
            serial += 1  # Numbering continues across suppliers.
            number = _single_line(row["invoice_no"]) if "invoice_no" in columns else ""
            lines = [f"*{serial}. {number}*" if number else f"*{serial}.*"]
            if "date" in columns and (value := _single_line(row["date"])):
                lines.append(f"Date: {value}")
            if _shows_doc_type(row):
                lines.append(f"Doc. Type: {_single_line(row['doc_type'])}")
            lines += [f"{COLUMNS[key]}: {_text_rupees(row[key])}" for key in COLUMNS
                      if key in AMOUNTS and key in columns and row[key] is not None]
            blocks.append("\n".join(lines))
    sums = _totals([row for group in groups for row in group], columns, missing)
    if sums:
        blocks.append("\n".join(["*Total*", *(f"{COLUMNS[key]}: {_text_rupees(value)}" for key, value in sums.items())]))
    return "\n\n".join(blocks)


def _html_table(headers, cells, totals):
    def tr(row, tag):
        return "<tr>" + "".join(f'<{tag} style="border-bottom:1px solid #ddd;padding:5px 8px;'
                                f'text-align:{"right" if headers[i].endswith(CURRENCY_SUFFIX) else "left"}">'
                                f'{escape(value)}</{tag}>' for i, value in enumerate(row)) + "</tr>"
    footer = '<tfoot>' + tr(totals, "th") + '</tfoot>' if totals else ""
    return ('<table style="border-collapse:collapse;font-size:inherit"><thead>' + tr(headers, "th") +
            '</thead><tbody>' + "".join(tr(row, "td") for row in cells) + '</tbody>' + footer + '</table>')


def letter_opening(rows, recipient, columns, *, salutation="", name="", opening="", header="", subheader=""):
    """Greeting, supplier identity and heading for every letter, so recipient identity is decided in one place."""
    supplier = next((r["supplier"] for r in rows if r["supplier"]), "") if recipient == "supplier" else ""
    personal = " ".join(filter(None, (_single_line(salutation), _single_line(name)))) if name.strip() else ""
    contact = personal or _single_line(supplier) or "Sir/Madam"
    supplier_identity = _single_line(supplier) if personal and personal.rstrip(",") != _single_line(supplier) else ""
    opening = _single_line(opening) or DEFAULT_OPENING  # The editable greeting word; blank keeps "Dear".
    greeting = f"{opening} {contact.rstrip(',')},"
    # Only presentation markup is added; workbook strings are data, not instructions.
    body_greeting = f"{opening} *{contact.rstrip(',')}*," if recipient == "supplier" else greeting
    identity_columns = (*columns, "supplier") if supplier_identity else columns
    if recipient == "supplier" and rows and (identity := _party_lines({**rows[0], "supplier": supplier}, identity_columns)):
        # The supplier appears once: a name block above a personalised greeting, or GSTIN under a greeting that names it.
        if contact.rstrip(",") == _single_line(supplier):
            identity = [line for line in identity if line.startswith("[GSTIN")]
        if identity and identity[0].startswith("*"):
            body_greeting = "\n".join(identity) + "\n\n" + body_greeting
        elif identity:
            body_greeting = "\n".join([body_greeting, *identity])
    header = _single_line(header)
    subheader = _single_line(subheader) if header else ""
    heading = [f"*{header}*" + (f"\n{subheader}" if subheader else "")] if header else []
    return {"supplier": supplier, "contact": contact, "greeting": greeting, "body_greeting": body_greeting,
            "header": header, "subheader": subheader, "heading": heading, "supplier_identity": supplier_identity,
            "document_greeting": "\n".join(filter(None, (supplier_identity, greeting)))}


def compose_message(rows, *, finding, recipient, columns=None, salutation="", name="", ca_contact="", header="", period="",
                    subheader="", opening="", include_compliance=True):
    """Render one letter from already-selected rows. No workbook or application dependency."""
    if recipient not in DEFAULT_COLUMNS or finding not in {"books_only", "two_b_only"}:
        raise ValueError("Unsupported recipient or finding.")
    selected = DEFAULT_COLUMNS[recipient] if columns is None else tuple(columns)
    if not selected or set(selected) - COLUMNS.keys() or len(set(selected)) != len(selected):
        raise ValueError("Choose unique supported columns.")
    # An amount the workbook lacks for every row is dropped rather than shown as an empty column, but still noted.
    unavailable = [COLUMNS[key] for key in COLUMNS if key in selected and key in AMOUNTS and rows and all(row[key] is None for row in rows)]
    columns = [key for key in COLUMNS if key in selected and COLUMNS[key] not in unavailable]
    # Client letters list documents supplier by supplier; every rendering uses this order so numbers agree.
    groups = group_suppliers(rows) if recipient == "client" else [rows]
    rows = [row for group in groups for row in group]
    opened = letter_opening(rows, recipient, columns, salutation=salutation, name=name, opening=opening,
                            header=header, subheader=subheader)
    supplier, contact, greeting = opened["supplier"], opened["contact"], opened["greeting"]
    header, subheader = opened["header"], opened["subheader"]
    noun ="invoices" if all(r["doc_type"] == B2B for r in rows) else "documents"
    if finding == "books_only":
        introduction = (f"The following {noun} were found in your purchase books but were not reflected in GSTR-2B"
                        if recipient == "client" else f"The following {noun} were not reflected in our GSTR-2B")
        closing = ("Kindly follow up with the concerned suppliers and arrange for the necessary corrections at the earliest."
                   if recipient == "client" else "Kindly verify the above and arrange for the necessary corrections at the earliest.")
    else:
        introduction = f"The following {noun} were reflected in {'our ' if recipient == 'supplier' else ''}GSTR-2B but were not recorded in {'our' if recipient == 'supplier' else 'your'} purchase books"
        closing = ("Kindly share the corresponding documents and confirm their details at the earliest." if recipient == "supplier"
                   else f"Kindly confirm whether ITC can be availed on the above {noun} and arrange for their recording in the books, wherever applicable."
                   if noun == "invoices" else  # Credit notes are not additional claimable ITC.
                   "Kindly confirm the ITC treatment of the above documents and arrange for their recording in the books, wherever applicable.")
    introduction += (" for " + _single_line(period) if period.strip() else "") + ":"
    paragraphs = [(closing, False)]
    if finding == "two_b_only" and recipient == "client" and any(r["doc_type"] == CREDIT_NOTE for r in rows):
        paragraphs.append(("Kindly also verify the IMS status of the above credit notes, wherever applicable.", False))
    if recipient == "supplier" and finding == "books_only":
        if include_compliance:
            paragraphs.append((PAY_ON_TIME, True))
        if ca_contact.strip():
            paragraphs.append(("Need help? Talk to my CA: " + _single_line(ca_contact), False))
    headers, cells, totals, missing = _table(rows, columns)
    if missing:
        paragraphs.insert(0, ("Note: " + ", ".join(missing) + " unavailable for some rows; totals omitted for those columns.", False))
    if unavailable:
        paragraphs.insert(0, ("Note: " + ", ".join(unavailable) + " unavailable in the workbook; not shown.", False))
    missing = [label for key, label in COLUMNS.items() if label in missing or label in unavailable]
    body_parts = [*opened["heading"], opened["body_greeting"], introduction,
                  _whatsapp_list(groups, columns, missing, headed=recipient == "client"),
                  *(f"*{p}*" if bold else p.replace("Need help? Talk to my CA:", "Need help? *Talk to my CA:*") for p, bold in paragraphs)]
    if SHARE_BRANDING_ENABLED:
        body_parts.append(f"*{BRANDING}*")
    def para(p, bold=False, part=""):
        # data-part lets a host map edited prose back to the structured letter; tables are never parts.
        return f'<p data-part="{part}">' + ("<strong>" + escape(p) + "</strong>" if bold else escape(p).replace(
            "Need help? Talk to my CA:", "Need help? <strong>Talk to my CA:</strong>")) + "</p>"
    html = ((para(header, True, "header") if header else "") + (para(subheader, part="subheader") if subheader else "")
            + (para(opened["supplier_identity"], True, "supplier-identity") if opened["supplier_identity"] else "")
            + para(greeting, part="greeting") + para(introduction, part="introduction") + _html_table(headers, cells, totals))
    html += "".join(para(p, bold, f"p{i}") for i, (p, bold) in enumerate(paragraphs))
    if SHARE_BRANDING_ENABLED:
        html += f'<p style="text-align:right;color:#777;font-size:11px">{BRANDING}</p>'
    # Structured letter for host renderers (the app's image copy); same content as body and html.
    document = {"header": header, "subheader": subheader, "greeting": opened["document_greeting"], "introduction": introduction,
                "table": {"headers": headers, "rows": cells, "totals": totals,
                          "numeric": [label.endswith(CURRENCY_SUFFIX) for label in headers]},
                "paragraphs": [{"text": p, "bold": bold} for p, bold in paragraphs],
                "branding": BRANDING if SHARE_BRANDING_ENABLED else ""}
    return {"recipient": contact, "gstin": valid_gstin(rows[0]) if recipient == "supplier" and rows else "",
            "supplier": _single_line(supplier), "count": len(rows), "gst_total": gst_total(rows),
            "body": "\n\n".join(body_parts), "html": html, "missing": missing, "document": document}


def html_document(messages):
    """A self-contained document. Copy controls belong to the host UI, not the letter."""
    return ('<!doctype html><html lang="en"><meta charset="utf-8"><meta name="viewport" '
            'content="width=device-width,initial-scale=1"><title>Reconciliation communications</title>'
            '<body style="font:14px/1.55 system-ui,sans-serif;color:#222;max-width:1000px;margin:24px auto;padding:16px">'
            + '<hr style="margin:32px 0;border:0;border-top:1px solid #ddd">'.join(
                '<article style="overflow-x:auto;overflow-wrap:anywhere">' + message["html"] + '</article>' for message in messages)
            + '</body></html>')
