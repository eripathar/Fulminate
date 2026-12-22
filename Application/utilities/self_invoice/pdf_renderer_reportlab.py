"""Pure-Python A4 PDF rendering for validated RCM self-invoices."""

from __future__ import annotations

from decimal import Decimal
from html import escape
from pathlib import Path
from typing import Mapping, Sequence

from reportlab.lib import colors
from reportlab.lib.enums import TA_CENTER, TA_LEFT, TA_RIGHT
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.lib.units import mm
from reportlab.platypus import (
    BaseDocTemplate,
    Frame,
    Image,
    KeepTogether,
    PageTemplate,
    Paragraph,
    Spacer,
    Table,
    TableStyle,
)
from reportlab.lib.utils import ImageReader


PAGE_WIDTH, PAGE_HEIGHT = A4
MARGIN = 24
FRAME_WIDTH = PAGE_WIDTH - (2 * MARGIN)
EXCEL_COLUMN_RATIOS = (14, 8, 24, 10, 12, 11, 10, 16)
NAVY = colors.HexColor("#17324D")
PALE_BLUE = colors.HexColor("#EBF3F8")
LIGHT_GREY = colors.HexColor("#F4F7FA")
MUTED = colors.HexColor("#65788B")
RULE = colors.HexColor("#CCDAE8")
COLUMN_WIDTHS = tuple(FRAME_WIDTH * ratio / sum(EXCEL_COLUMN_RATIOS) for ratio in EXCEL_COLUMN_RATIOS)


def _text(value: object) -> str:
    return str(value or "").strip()


def _money(value: object) -> str:
    return f"{Decimal(str(value or 0)):,.2f}"


def _image(path: Path | None, max_width: float, max_height: float) -> Image | str:
    if not path:
        return ""
    reader = ImageReader(str(path))
    width, height = reader.getSize()
    scale = min(max_width / width, max_height / height, 1)
    return Image(str(path), width=width * scale, height=height * scale)


def _p(value: object, style: ParagraphStyle) -> Paragraph:
    escaped = escape(_text(value))
    for tag in ("b", "/b", "br/"):
        escaped = escaped.replace(f"&lt;{tag}&gt;", f"<{tag}>")
    return Paragraph(escaped.replace("\n", "<br/>"), style)


def _build_styles():
    styles = getSampleStyleSheet()
    return {
        "title": ParagraphStyle("InvoiceTitle", parent=styles["Normal"], fontName="Helvetica-Bold",
                                fontSize=22, leading=28, alignment=TA_LEFT, textColor=colors.white),
        "subtitle": ParagraphStyle("InvoiceSubtitle", parent=styles["Normal"], fontName="Helvetica",
                                   fontSize=10, leading=14, alignment=TA_LEFT, textColor=colors.HexColor("#CBDAE8")),
        "body": ParagraphStyle("InvoiceBody", parent=styles["Normal"], fontName="Helvetica",
                               fontSize=9, leading=12, alignment=TA_LEFT, textColor=NAVY),
        "bold": ParagraphStyle("InvoiceBold", parent=styles["Normal"], fontName="Helvetica-Bold",
                               fontSize=9, leading=12, alignment=TA_LEFT, textColor=NAVY),
        "right": ParagraphStyle("InvoiceRight", parent=styles["Normal"], fontName="Helvetica",
                                fontSize=9, leading=12, alignment=TA_RIGHT, textColor=NAVY),
        "right_bold": ParagraphStyle("InvoiceRightBold", parent=styles["Normal"], fontName="Helvetica-Bold",
                                     fontSize=17, leading=21, alignment=TA_RIGHT, textColor=colors.white),
        "center": ParagraphStyle("InvoiceCenter", parent=styles["Normal"], fontName="Helvetica",
                                 fontSize=8, leading=10, alignment=TA_CENTER, textColor=NAVY),
    }


def _grid(table: Table, *, outer: float = 0.8, inner: float = 0.4) -> Table:
    table.setStyle(TableStyle([
        ("LINEBELOW", (0, -1), (-1, -1), inner, RULE),
        ("LEFTPADDING", (0, 0), (-1, -1), 3),
        ("RIGHTPADDING", (0, 0), (-1, -1), 3),
        ("TOPPADDING", (0, 0), (-1, -1), 2.5),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 2.5),
        ("VALIGN", (0, 0), (-1, -1), "TOP"),
    ]))
    return table


def _header(invoice: Mapping[str, object], styles, logo_path: Path | None) -> Sequence[object]:
    company_lines = "\n".join(invoice.get("company_address_lines", []) or [])
    issuer = _p(
        f"<b>{_text(invoice.get('form_heading'))}</b>\n{company_lines}\n"
        f"State Name: {_text(invoice.get('company_state'))}, Code: {_text(invoice.get('company_state_code'))}\n"
        f"GSTIN/UIN: {_text(invoice.get('company_gstin'))}",
        styles["body"],
    )
    logo = _image(logo_path, COLUMN_WIDTHS[0] - 6, 65)
    left = Table([[logo, issuer]], colWidths=[COLUMN_WIDTHS[0], sum(COLUMN_WIDTHS[1:4])])
    left.setStyle(TableStyle([
        ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
        ("BACKGROUND", (0, 0), (-1, -1), PALE_BLUE),
        ("LEFTPADDING", (0, 0), (-1, -1), 3),
        ("RIGHTPADDING", (0, 0), (-1, -1), 3),
        ("TOPPADDING", (0, 0), (-1, -1), 2.5),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 2.5),
    ]))
    right = Table([
        [_p("<b>Invoice No.</b>", styles["body"]), _p(invoice.get("invoice_number"), styles["body"])],
        [_p("<b>Dated</b>", styles["body"]), _p(invoice.get("invoice_date_display"), styles["body"])],
        [_p("<b>Place of Supply</b>", styles["body"]),
         _p(f"{_text(invoice.get('place_of_supply'))}, Code: {_text(invoice.get('place_of_supply_code'))}", styles["body"])],
    ], colWidths=[sum(COLUMN_WIDTHS[4:6]), sum(COLUMN_WIDTHS[6:8])])
    _grid(right, outer=0.4, inner=0.4)
    right.setStyle(TableStyle([("BACKGROUND", (0, 0), (-1, -1), LIGHT_GREY),
                               ("LINEBELOW", (0, 0), (-1, 1), 0.4, RULE)]))
    block = Table([[left, right]], colWidths=[sum(COLUMN_WIDTHS[:4]), sum(COLUMN_WIDTHS[4:])])
    _grid(block)
    block.setStyle(TableStyle([
        ("LEFTPADDING", (0, 0), (-1, -1), 0),
        ("RIGHTPADDING", (0, 0), (-1, -1), 0),
        ("TOPPADDING", (0, 0), (-1, -1), 0),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 0),
    ]))
    title = Table([[_p("Tax Invoice", styles["title"])],
                   [_p("(Self-generated tax Invoice under RCM)", styles["subtitle"])]],
                  colWidths=[FRAME_WIDTH])
    title.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, -1), NAVY),
        ("LEFTPADDING", (0, 0), (-1, -1), 8),
        ("TOPPADDING", (0, 0), (-1, -1), 4),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 4),
    ]))
    return [title, Spacer(1, 6), block]


def _party_block(invoice: Mapping[str, object], styles) -> Table:
    supplier_lines = "\n".join(invoice.get("supplier_address_lines", []) or [])
    supplier_gstin = _text(invoice.get("supplier_gstin")) or "Unregistered"
    supplier = (
        f"<b>Supplier</b><br/><b>{_text(invoice.get('supplier_name'))}</b><br/>"
        f"{supplier_lines.replace(chr(10), '<br/>')}<br/>"
        f"GSTIN/UIN: {supplier_gstin}<br/>"
        f"State Name: {_text(invoice.get('state'))}, Code: {_text(invoice.get('supplier_state_code'))}"
    )
    recipient = (
        f"<b>Recipient: Self</b><br/>{_text(invoice.get('form_heading'))}<br/>"
        f"GSTIN/UIN: {_text(invoice.get('company_gstin'))}"
    )
    recipient_block = Table([
        [_p(recipient, styles["bold"])],
        [_p(f"Terms of Delivery\n{_text(invoice.get('terms')) or '-'}", styles["body"])],
    ], colWidths=[sum(COLUMN_WIDTHS[4:]) - 6])
    recipient_block.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, 0), PALE_BLUE),
        ("BACKGROUND", (0, 1), (-1, 1), LIGHT_GREY),
        ("TOPPADDING", (0, 0), (-1, -1), 6),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 6),
    ]))
    table = Table([[_p(supplier, styles["body"]), recipient_block]],
                  colWidths=[sum(COLUMN_WIDTHS[:4]), sum(COLUMN_WIDTHS[4:])])
    _grid(table)
    table.setStyle(TableStyle([
        ("RIGHTPADDING", (0, 0), (0, -1), 3),
        ("LEFTPADDING", (1, 0), (1, -1), 3),
        ("RIGHTPADDING", (1, 0), (1, -1), 3),
    ]))
    return table


def _items_table(invoice: Mapping[str, object], styles) -> Table:
    headings = ["Description of Goods/Services", "HSN/SAC", "Quantity", "Rate", "per", "Amount"]
    header_style = ParagraphStyle("ItemHeading", parent=styles["center"],
                                  fontName="Helvetica-Bold", textColor=colors.white)
    rows = [[_p(value, header_style) for value in headings]]
    rows.append(["", "", "", "", "", _p("(Rs.)", styles["right"])])
    items = list(invoice.get("items", []) or [])
    for item in items:
        rows.append([
            _p(item.get("description"), styles["body"]),
            _p(item.get("hsn_sac"), styles["center"]),
            _p(item.get("quantity_display") or "-", styles["center"]),
            _p(_money(item.get("rate")) if item.get("rate") is not None else "-", styles["right"]),
            _p(item.get("unit") or "-", styles["center"]),
            _p(_money(item.get("taxable")), styles["right"]),
        ])
    blank_height = max(0, 120 - (20 * len(items)))
    if blank_height:
        rows.append([_p("", styles["body"]) for _ in range(6)])
    widths = [sum(COLUMN_WIDTHS[:3]), COLUMN_WIDTHS[3], COLUMN_WIDTHS[4],
              COLUMN_WIDTHS[5], COLUMN_WIDTHS[6], COLUMN_WIDTHS[7]]
    row_heights = [28, 16] + [max(27, max(value.wrap(width - 6, 10000)[1] for value, width in zip(cell, widths)) + 8)
                                   for cell in rows[2:2+len(items)]]
    if blank_height:
        row_heights.append(blank_height)
    table = Table(rows, colWidths=widths, rowHeights=row_heights, repeatRows=2, splitByRow=1)
    _grid(table)
    table.setStyle(TableStyle([
        ("FONTNAME", (0, 0), (-1, 0), "Helvetica-Bold"),
        ("ALIGN", (1, 0), (-1, 0), "CENTER"),
        ("BACKGROUND", (0, 0), (-1, 0), NAVY),
        ("BACKGROUND", (0, 1), (-1, 1), PALE_BLUE),
        ("ROWBACKGROUNDS", (0, 2), (-1, -1), [colors.HexColor("#F9FBFC"), colors.white]),
        ("VALIGN", (0, 0), (-1, -1), "TOP"),
    ]))
    return table


def _totals(invoice: Mapping[str, object], styles, signature_path: Path | None) -> KeepTogether:
    lines: list[tuple[str, object]] = [
        ("Taxable Value", invoice.get("taxable_total")),
        ("CGST", invoice.get("cgst_total")),
        ("SGST", invoice.get("sgst_total")),
        ("IGST", invoice.get("igst_total")),
        ("Compensation Cess", invoice.get("cess_total")),
    ]
    if Decimal(str(invoice.get("round_off") or 0)) != 0:
        lines.append(("Round Off", invoice.get("round_off")))
    rows = [[_p(label, styles["right"]), "", _p(_money(value), styles["right"])]
            for label, value in lines if Decimal(str(value or 0)) != 0 or label == "Taxable Value"]
    total_label = ParagraphStyle("TotalLabel", parent=styles["bold"],
                                 fontSize=12, leading=18, textColor=colors.white)
    rows.append([_p("Total", total_label),
                 _p(f"<b>{_money(invoice.get('final_total'))}</b>", styles["right_bold"]), ""])
    totals = Table(rows, colWidths=[sum(COLUMN_WIDTHS[:6]), *COLUMN_WIDTHS[6:]])
    _grid(totals)
    totals.setStyle(TableStyle([("SPAN", (0, row), (1, row)) for row in range(len(rows)-1)]
                               + [("SPAN", (1, -1), (2, -1))]))
    totals.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, -2), LIGHT_GREY),
        ("BACKGROUND", (0, -1), (-1, -1), NAVY),
        ("TOPPADDING", (0, -1), (-1, -1), 10),
        ("BOTTOMPADDING", (0, -1), (-1, -1), 10),
    ]))
    words = _grid(Table([
        [_p("<b>Amount (in words)</b>", styles["body"])],
        [_p(invoice.get("amount_words"), styles["bold"])],
    ], colWidths=[FRAME_WIDTH]))
    words.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, 0), PALE_BLUE),
        ("BACKGROUND", (0, 1), (-1, 1), LIGHT_GREY),
        ("TOPPADDING", (0, 0), (-1, -1), 8),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 8),
    ]))
    sign = _image(signature_path, 100, 35)
    footer = Table([
        [_p("*Amount of Tax is Subject to Reverse Charge", styles["body"]), "",
         Table([[_p("E. & O.E", styles["right"])],
                [_p(f"for {_text(invoice.get('form_heading'))}", styles["bold"])],
                [sign], [_p("Authorised Signatory", styles["right"])]],
               colWidths=[sum(COLUMN_WIDTHS[4:]) - 6])],
    ], colWidths=[sum(COLUMN_WIDTHS[:3]), COLUMN_WIDTHS[3], sum(COLUMN_WIDTHS[4:])])
    footer.setStyle(TableStyle([("BACKGROUND", (0, 0), (0, 0), PALE_BLUE)]))
    return KeepTogether([totals, words, _grid(footer)])


def render_invoice_pdf(
    invoice: Mapping[str, object],
    output_path: Path,
    *,
    logo_path: Path | None = None,
    signature_path: Path | None = None,
) -> Path:
    """Render one validated invoice to a separate A4 portrait PDF."""
    output_path = Path(output_path).expanduser().resolve()
    output_path.parent.mkdir(parents=True, exist_ok=True)
    temp_path = output_path.with_name(f".{output_path.stem}.tmp.pdf")
    styles = _build_styles()
    continuation_top = 42
    frame = Frame(MARGIN, MARGIN, FRAME_WIDTH, PAGE_HEIGHT - MARGIN - continuation_top,
                  leftPadding=0, rightPadding=0, topPadding=0, bottomPadding=0)
    document = BaseDocTemplate(
        str(temp_path),
        pagesize=A4,
        leftMargin=MARGIN,
        rightMargin=MARGIN,
        topMargin=MARGIN,
        bottomMargin=MARGIN,
        title=_text(invoice.get("invoice_number")),
    )
    def draw_continuation_header(canvas, doc):
        if doc.page <= 1:
            return
        canvas.saveState()
        canvas.setFont("Helvetica-Bold", 8)
        canvas.drawString(MARGIN, PAGE_HEIGHT - 24, "Tax Invoice - Continued")
        canvas.setFont("Helvetica", 8)
        canvas.drawRightString(
            PAGE_WIDTH - MARGIN,
            PAGE_HEIGHT - 24,
            f"Invoice No. {_text(invoice.get('invoice_number'))} | "
            f"Dated {_text(invoice.get('invoice_date_display'))}",
        )
        canvas.line(MARGIN, PAGE_HEIGHT - 29, PAGE_WIDTH - MARGIN, PAGE_HEIGHT - 29)
        canvas.restoreState()

    document.addPageTemplates([
        PageTemplate(id="invoice", frames=[frame], onPage=draw_continuation_header)
    ])
    story: list[object] = []
    story.extend(_header(invoice, styles, logo_path))
    story.append(_party_block(invoice, styles))
    story.append(_items_table(invoice, styles))
    story.append(_totals(invoice, styles, signature_path))
    try:
        document.build(story)
        temp_path.replace(output_path)
    finally:
        if temp_path.exists():
            temp_path.unlink()
    return output_path


__all__ = ["render_invoice_pdf", "A4", "COLUMN_WIDTHS"]
