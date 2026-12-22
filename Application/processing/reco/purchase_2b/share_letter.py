"""Combined Share letters: several findings, and matched pairs that still differ, in one message.

A single Not-in-2B or Not-in-books list is rendered by share_renderer.compose_message.
Combined letters reuse that renderer for wording, notes and tables.
"""
from __future__ import annotations

from html import escape

from . import share_renderer
from .doc_types import B2B, books_doc_type
from .share_reader import MISMATCH, SHARE_FINDINGS
from .share_renderer import (AMOUNTS, BRANDING, COLUMNS, DEFAULT_COLUMNS, PAY_ON_TIME, _html_table, _money, _paise, _rupees,
                             _shows_doc_type, _single_line, _text_rupees, _whatsapp_list, compose_message, group_heading, group_suppliers,
                             letter_opening, supplier_key, valid_gstin)

CA_LABEL = "Need help? Talk to my CA:"
LEGEND = "Difference = Books minus GSTR-2B."
UNAVAILABLE_NOTE = "Note: Some values are unavailable in the workbook; those were not compared."
TITLES = {"client": {"books_only": "In books, not in GSTR-2B", "two_b_only": "In GSTR-2B, not in books", MISMATCH: "Mismatches"},
          "supplier": {"books_only": "Not reflected in our GSTR-2B", "two_b_only": "Not recorded in our books", MISMATCH: "Details differ"}}
MISMATCH_CLOSING = {
    "client": "Kindly verify the above differences and arrange for the necessary corrections in the books, "
              "or follow up with the concerned suppliers, as applicable.",
    # Neutral: the difference may be in our own books.
    "supplier": "Kindly verify the above details against your records and let us know if a correction is needed on either side.",
}


def normalize_findings(values):
    """One canonical, duplicate-free order for every caller."""
    values = [str(value) for value in values]
    if not values:
        raise ValueError("Choose at least one list to share.")
    if len(set(values)) != len(values):
        raise ValueError("Choose each list only once.")
    if set(values) - set(SHARE_FINDINGS):
        raise ValueError("Unsupported reconciliation finding.")
    return [finding for finding in SHARE_FINDINGS if finding in values]


def letter_groups(sections, recipient):
    """Client: one letter. Supplier: one per supplier across lists, keyed exactly as group_suppliers keys them,
    and pairs without a confirmed shared identity stay in the client letter only."""
    if recipient == "client":
        kept = [(finding, rows) for finding, rows in sections if rows]
        return [kept] if kept else []
    letters = {}
    for finding, rows in sections:
        for index, row in enumerate(rows):
            if row.get("client_only"):
                continue
            letters.setdefault(supplier_key(row, (finding, index)), {}).setdefault(finding, []).append(row)
    return [[(finding, found[finding]) for finding in SHARE_FINDINGS if finding in found] for found in letters.values()]


def client_only_warning(sections):
    count = sum(bool(row.get("client_only")) for finding, rows in sections if finding == MISMATCH for row in rows)
    return f"{count} mismatched pair(s) were excluded from supplier communications and are shared with the client only." if count else ""


def compose_share(sections, **options):
    """One letter: today's renderer for a single source-only list, the combined letter otherwise."""
    sections = [(finding, rows) for finding, rows in sections if rows]
    if len(sections) == 1 and sections[0][0] != MISMATCH:
        message = compose_message(sections[0][1], finding=sections[0][0], **options)
    else:
        message = compose_letter(sections, **options)
    message["sections"] = [{"finding": finding, "count": len(rows)} for finding, rows in sections]
    return message


def _amount_texts(values):
    """Whole rupees only when every value is whole, so rounding never hides or distorts a difference."""
    if all(_paise(value) == _paise(value).to_integral_value() for value in values):
        return [_text_rupees(value) for value in values]
    return [_rupees(_paise(value)) for value in values]


def _difference_line(item):
    if item["difference"] is None:
        return f"{item['label']}: Books {_single_line(item['books'])} · 2B {_single_line(item['two_b'])}"
    books, two_b, gap = _amount_texts((item["books"], item["two_b"], item["difference"]))
    return f"{item['label']}: Books {books} · 2B {two_b} · Diff. {gap}"


def _pair_side(pair, recipient):
    """Client letters cite the books' document; supplier letters cite the supplier's own (as in GSTR-2B)."""
    return pair["books"] if recipient == "client" else pair["two_b"]


def _pair_list(groups, columns, recipient):
    blocks, serial = [], 0
    for group in groups:
        if recipient == "client" and (heading := group_heading(group[0], columns)):
            blocks.append("\n".join(heading))
        for pair in group:
            serial += 1
            side = _pair_side(pair, recipient)
            number = _single_line(side["invoice_no"]) if "invoice_no" in columns else ""
            lines = [f"*{serial}. {number}*" if number else f"*{serial}.*"]
            date_differs = any(item["label"] == "Date" for item in pair["differences"])
            if "date" in columns and not date_differs and (value := _single_line(side["date"])):
                lines.append(f"Date: {value}")
            if _shows_doc_type(pair):
                lines.append(f"Doc. Type: {_single_line(pair['doc_type'])}")
            lines += [_difference_line(item) for item in pair["differences"]]
            blocks.append("\n".join(lines))
    return "\n\n".join(blocks)


def _pair_table(pairs, columns, recipient):
    """One row per pair; the differences are stacked lines inside the last four cells."""
    keys = [key for key in ("invoice_no", "date") if key in columns]
    if any(_shows_doc_type(pair) for pair in pairs):
        keys.append("doc_type")
    keys += [key for key in ("gstin", "supplier") if key in columns]
    headers = ["#", *(COLUMNS.get(key, "Doc. Type") for key in keys), "Difference in", "Books", "GSTR-2B", "Difference (₹)"]
    rows = []
    for serial, pair in enumerate(pairs, 1):
        side = _pair_side(pair, recipient)
        values = {"invoice_no": side["invoice_no"], "date": side["date"], "doc_type": pair["doc_type"],
                  "gstin": valid_gstin(pair), "supplier": pair["supplier"]}
        items = pair["differences"]
        shown = [(item["label"], *((_single_line(item["books"]), _single_line(item["two_b"]), "") if item["difference"] is None
                                   else (_money(item["books"]), _money(item["two_b"]), _money(item["difference"])))) for item in items]
        rows.append([str(serial), *(_single_line(values[key]) for key in keys),
                     *("\n".join(line[at] for line in shown) for at in range(4))])
    numeric = [False] * (len(headers) - 3) + [True] * 3
    return {"headers": headers, "rows": rows, "totals": [], "numeric": numeric}


def _pair_table_html(table):
    def cell(tag, value, right):
        return (f'<{tag} style="border-bottom:1px solid #ddd;padding:5px 8px;vertical-align:top;'
                f'text-align:{"right" if right else "left"}">' + "<br>".join(escape(line) for line in value.split("\n")) + f"</{tag}>")
    numeric = table["numeric"]
    head = "".join(cell("th", value, numeric[at]) for at, value in enumerate(table["headers"]))
    body = "".join("<tr>" + "".join(cell("td", value, numeric[at]) for at, value in enumerate(row)) + "</tr>" for row in table["rows"])
    return f'<table style="border-collapse:collapse;font-size:inherit"><thead><tr>{head}</tr></thead><tbody>{body}</tbody></table>'


def _mismatch_section(pairs, recipient, columns):
    groups = group_suppliers(pairs) if recipient == "client" else [pairs]
    pairs = [pair for group in groups for pair in group]
    noun = "invoices" if all(books_doc_type({"Document type": pair["doc_type"]}) == B2B for pair in pairs) else "documents"
    introduction = (f"The following {noun} in your purchase books differ from GSTR-2B" if recipient == "client"
                    else f"The details of the following {noun} in our purchase books differ from our GSTR-2B")
    paragraphs = []
    if any(item["difference"] is not None for pair in pairs for item in pair["differences"]):
        paragraphs.append((LEGEND, False))
    if any(pair["unavailable"] for pair in pairs):
        paragraphs.append((UNAVAILABLE_NOTE, False))
    paragraphs.append((MISMATCH_CLOSING[recipient], False))
    table = _pair_table(pairs, columns, recipient)
    return {"introduction": introduction, "list": _pair_list(groups, columns, recipient), "table": table,
            "html_table": _pair_table_html(table), "paragraphs": paragraphs, "missing": []}


def _list_section(finding, rows, recipient, columns):
    # The same renderer as a single-list letter, so its wording, IMS rule, notes and table are reused as-is.
    message = compose_message(rows, finding=finding, recipient=recipient, columns=columns, include_compliance=False)
    document = message["document"]
    shown = [key for key in COLUMNS if key in columns and not (key in AMOUNTS and all(row[key] is None for row in rows))]
    groups = group_suppliers(rows) if recipient == "client" else [rows]
    table = document["table"]
    return {"introduction": document["introduction"].removesuffix(":"),
            "list": _whatsapp_list(groups, shown, message["missing"], headed=recipient == "client"),
            "table": table, "html_table": _html_table(table["headers"], table["rows"], table["totals"]),
            "paragraphs": [(p["text"], p["bold"]) for p in document["paragraphs"]],
            "missing": message["missing"]}


def _para(text, bold=False, part=""):
    return f'<p data-part="{part}">' + ("<strong>" + escape(text) + "</strong>" if bold else escape(text).replace(
        CA_LABEL, "Need help? <strong>Talk to my CA:</strong>")) + "</p>"


def _plain(text, bold):
    return f"*{text}*" if bold else text.replace(CA_LABEL, "Need help? *Talk to my CA:*")


def compose_letter(sections, *, recipient, columns=None, salutation="", name="", ca_contact="", header="", period="",
                   subheader="", opening="", include_compliance=True):
    """Render one letter with Not in 2B, Not in books and Mismatches sections, in that order."""
    if recipient not in DEFAULT_COLUMNS:
        raise ValueError("Unsupported recipient or finding.")
    selected = DEFAULT_COLUMNS[recipient] if columns is None else tuple(columns)
    if not selected or set(selected) - COLUMNS.keys() or len(set(selected)) != len(selected):
        raise ValueError("Choose unique supported columns.")
    selected = [key for key in COLUMNS if key in selected]
    sections = [(finding, rows) for finding, rows in sections if rows]
    if not sections or [finding for finding, _ in sections] != normalize_findings([finding for finding, _ in sections]):
        raise ValueError("Unsupported reconciliation finding.")
    parts = [(finding, _mismatch_section(rows, recipient, selected) if finding == MISMATCH
              else _list_section(finding, rows, recipient, selected), len(rows)) for finding, rows in sections]
    rows = [row for _, found in sections for row in found]
    opened = letter_opening(rows, recipient, selected, salutation=salutation, name=name, opening=opening,
                            header=header, subheader=subheader)
    period_text = " for " + _single_line(period) if period.strip() else ""
    single = len(parts) == 1
    if single:
        introduction = parts[0][1]["introduction"] + period_text + ":"
    elif recipient == "client":
        introduction = f"Please find below the results of the reconciliation of your purchase books with GSTR-2B{period_text}:"
    else:
        introduction = f"Please find below the differences noticed while reconciling our purchase books with GSTR-2B{period_text}:"
    closings = []
    if recipient == "supplier":
        if include_compliance and any(finding == "books_only" for finding, _, _ in parts):
            closings.append((PAY_ON_TIME, True))
        if ca_contact.strip():
            closings.append((f"{CA_LABEL} {_single_line(ca_contact)}", False))
    body = [*opened["heading"], opened["body_greeting"], introduction]
    html = ((_para(opened["header"], True, "header") if opened["header"] else "")
            + (_para(opened["subheader"], part="subheader") if opened["subheader"] else "")
            + (_para(opened["supplier_identity"], True, "supplier-identity") if opened["supplier_identity"] else "")
            + _para(opened["greeting"], part="greeting") + _para(introduction, part="introduction"))
    document_sections = []
    for finding, part, count in parts:
        title = "" if single else f"{TITLES[recipient][finding]} ({count})"
        intro = "" if single else part["introduction"] + ":"
        if title:
            body += [f"*{title}*", intro]
            html += _para(title, True, f"{finding}-title") + _para(intro, part=f"{finding}-intro")
        body.append(part["list"])
        body += [_plain(text, bold) for text, bold in part["paragraphs"]]
        html += part["html_table"] + "".join(_para(text, bold, f"{finding}-p{at}") for at, (text, bold) in enumerate(part["paragraphs"]))
        document_sections.append({"key": finding, "title": title, "introduction": intro, "table": part["table"],
                                  "paragraphs": [{"text": text, "bold": bold} for text, bold in part["paragraphs"]]})
    body += [_plain(text, bold) for text, bold in closings]
    html += "".join(_para(text, bold, f"p{at}") for at, (text, bold) in enumerate(closings))
    branding = BRANDING if share_renderer.SHARE_BRANDING_ENABLED else ""
    if branding:
        body.append(f"*{branding}*")
        html += f'<p style="text-align:right;color:#777;font-size:11px">{branding}</p>'
    document = {"header": opened["header"], "subheader": opened["subheader"], "greeting": opened["document_greeting"],
                "introduction": introduction, "sections": document_sections,
                "paragraphs": [{"text": text, "bold": bold} for text, bold in closings], "branding": branding}
    return {"recipient": opened["contact"], "gstin": valid_gstin(rows[0]) if recipient == "supplier" else "",
            "supplier": _single_line(opened["supplier"]), "count": len(rows), "gst_total": "",
            "body": "\n\n".join(body), "html": html, "missing": sorted({m for _, part, _ in parts for m in part["missing"]}),
            "document": document}
