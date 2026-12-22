"""Map detailed filed GSTR-1 PDF rows to reconciliation components."""

from __future__ import annotations

from dataclasses import dataclass
from .pdf_detail import PdfDetailRow


@dataclass(frozen=True)
class Component:
    key: str
    label: str
    section: str
    sign: int = 1
    applicable: tuple[str, ...] = ("value", "igst", "cgst", "sgst", "cess")


_ALL = ("value", "igst", "cgst", "sgst", "cess")
_INTERSTATE = ("value", "igst", "cess")
_VALUE = ("value",)
COMPONENTS = (
    Component("4A", "4A B2B regular", "3.1(a)"),
    Component("5", "5 B2C large", "3.1(a)", applicable=_INTERSTATE),
    Component("6C", "6C Deemed exports", "3.1(a)"),
    Component("7", "7 B2C small", "3.1(a)"),
    Component("9A_4A", "9A B2B amendment", "3.1(a)"),
    Component("9A_5", "9A B2C large amendment", "3.1(a)", applicable=_INTERSTATE),
    Component("9A_6C", "9A Deemed export amendment", "3.1(a)"),
    Component("10", "10 B2C small amendment", "3.1(a)"),
    Component("9B_4A", "9B Registered B2B notes", "3.1(a)"),
    Component("9B_6C", "9B Deemed export notes", "3.1(a)"),
    Component("9B_5", "9B B2C large notes", "3.1(a)", applicable=_INTERSTATE),
    Component("9C_4A", "9C Registered B2B note amendment", "3.1(a)"),
    Component("9C_6C", "9C Deemed export note amendment", "3.1(a)"),
    Component("9C_5", "9C B2C large note amendment", "3.1(a)", applicable=_INTERSTATE),
    Component("11A", "11A Advances received", "3.1(a)"),
    Component("11B", "11B Advances adjusted", "3.1(a)", sign=-1),
    Component("11AM", "11A Advances amendment", "3.1(a)"),
    Component("11BM", "11B Adjustment amendment", "3.1(a)", sign=-1),
    Component("6A", "6A Exports", "3.1(b)", applicable=_INTERSTATE),
    Component("6B", "6B SEZ supplies", "3.1(b)", applicable=_INTERSTATE),
    Component("9A_6A", "9A Exports amendment", "3.1(b)", applicable=_INTERSTATE),
    Component("9A_6B", "9A SEZ amendment", "3.1(b)", applicable=_INTERSTATE),
    Component("9B_6B", "9B SEZ notes", "3.1(b)", applicable=_INTERSTATE),
    Component("9B_EXPWP", "9B Export notes with payment", "3.1(b)", applicable=_INTERSTATE),
    Component("9B_EXPWOP", "9B Export notes without payment", "3.1(b)", applicable=_VALUE),
    Component("9C_6B", "9C SEZ note amendment", "3.1(b)", applicable=_INTERSTATE),
    Component("9C_EXPWP", "9C Export note amendment with payment", "3.1(b)", applicable=_INTERSTATE),
    Component("9C_EXPWOP", "9C Export note amendment without payment", "3.1(b)", applicable=_VALUE),
    Component("8_NIL", "8 Nil rated", "3.1(c)", applicable=_VALUE),
    Component("8_EXEMPT", "8 Exempt", "3.1(c)", applicable=_VALUE),
    Component("8_NONGST", "8 Non-GST", "3.1(e)", applicable=_VALUE),
    Component("15", "15 ECO liable under 9(5)", "3.1.1(i)"),
    Component("15AI", "15A(I) ECO registered amendment", "3.1.1(i)"),
    Component("15AII", "15A(II) ECO unregistered amendment", "3.1.1(i)"),
    Component("14B", "14(b) Supplier via ECO", "3.1.1(ii)", applicable=_VALUE),
    Component("14BA", "14A(b) Supplier via ECO amendment", "3.1.1(ii)", applicable=_VALUE),
)


def _matches(rows: list[PdfDetailRow], heading: str, desc: str, subsection: str = "") -> list[PdfDetailRow]:
    return [r for r in rows if r.heading.lower().startswith(heading.lower())
            and desc.lower() in r.description.lower()
            and subsection.lower() in r.subsection.lower()]


def _one(rows: list[PdfDetailRow], heading: str, desc: str, subsection: str = "") -> PdfDetailRow | None:
    found = _matches(rows, heading, desc, subsection)
    return found[0] if len(found) == 1 else None


def select_components(rows: list[PdfDetailRow]) -> dict[str, PdfDetailRow | None]:
    """Select only unique, identified PDF rows; ambiguity stays unavailable."""
    out: dict[str, PdfDetailRow | None] = {}
    def choose(key: str, heading: str, desc: str, subsection: str = "") -> None:
        out[key] = _one(rows, heading, desc, subsection)

    for key, heading in (("4A", "4A -"), ("5", "5 -"), ("6A", "6A"),
                         ("6B", "6B -"), ("6C", "6C -"), ("7", "7")):
        choose(key, heading, "Total")
    for key, heading in (("9A_4A", "9A - Amendment to taxable outward supplies made to registered person"),
                         ("9A_5", "9A - Amendment to Inter-State"),
                         ("9A_6A", "9A - Amendment to Export"),
                         ("9A_6B", "9A - Amendment to supplies made to SEZ"),
                         ("9A_6C", "9A - Amendment to Deemed")):
        found = _matches(rows, heading, "Net differential")
        if key == "9A_4A":
            found = [r for r in found if "regular" in r.heading.lower()]
        out[key] = found[0] if len(found) == 1 else None
    choose("10", "10 -", "Net differential")
    for section in ("9B", "9C"):
        for key, sub in (("4A", "B2B Regular"), ("6B", "table 6B"), ("6C", "table 6C")):
            choose(f"{section}_{key}", f"{section} -", "Net total", sub)
        for key, desc in (("5", "- B2CL"), ("EXPWP", "- EXPWP"), ("EXPWOP", "- EXPWOP")):
            choose(f"{section}_{key}", f"{section} -", desc, "Unregistered Type")
    for key, heading, desc in (("11A", "11A(1)", "Total"), ("11B", "11B(1)", "Total"),
                               ("11AM", "11A - Amendment", "Total"), ("11BM", "11B - Amendment", "Total")):
        found = _matches(rows, heading, desc)
        found = [r for r in found if "amended amount" not in r.description.lower()]
        out[key] = found[0] if len(found) == 1 else None
    for key, desc in (("8_NIL", "- Nil"), ("8_EXEMPT", "- Exempted"), ("8_NONGST", "- Non-GST")):
        choose(key, "8 -", desc)
    choose("15", "15 -", "Total")
    choose("15AI", "15A (I)", "Net differential")
    choose("15AII", "15A (II)", "Net differential")
    choose("14B", "14 -", "(b) Liable to pay")
    choose("14BA", "14A -", "Net differential", "Liable to pay")
    return out
