"""Suggest a monthly GST import period from a small document-date sample."""
from collections import Counter
from pathlib import Path

DOCUMENT_DATE_SAMPLE_SIZE = 20


def suggest_import_month(path: Path, kind: str) -> tuple[str, int, bool]:
    from Application.processing.reco.shared import parse_any_date
    if kind.upper() == "EINV":
        from Application.processing.parsers.parser_einvoice import parse_einv
        rows = parse_einv(path)
    else:
        from Application.processing.parsers.parser_ewaybill_portal import parse_ewaybill_portal_file
        from Application.processing.parsers.parser_ewb import parse_ewb
        try:
            rows = parse_ewaybill_portal_file(path)
        except ValueError:
            rows = parse_ewb(path)
    dates = [parse_any_date(row.get("document_date") or row.get("Doc.Date"))
             for row in rows[:DOCUMENT_DATE_SAMPLE_SIZE]]
    counts = Counter(date.strftime("%m%Y") for date in dates if date)
    if not counts:
        return "", 0, False
    ranked = counts.most_common()
    suggested = ranked[0][0] if len(ranked) == 1 or ranked[0][1] > ranked[1][1] else ""
    return suggested, sum(counts.values()), len(counts) > 1
