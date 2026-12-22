"""JSON-only local communication command for the app CLI and packaged engine."""
from __future__ import annotations

import json
from pathlib import Path
from tempfile import TemporaryDirectory

from Application.processing.reco.purchase_2b.share_letter import client_only_warning, compose_share, letter_groups, normalize_findings
from Application.processing.reco.purchase_2b.share_reader import MISMATCH, SHARE_FINDINGS, read_share_rows
from Application.processing.reco.purchase_2b.share_renderer import (COLUMNS, DEFAULT_COLUMNS, NO_GSTIN_WARNING, gst_total,
                                                                    html_document, valid_gstin)
from Application.processing.source_files.xlsx_workbook import publish_new_workbook

# Auto format: one HTML file once inline text would be unwieldy for a chat reply.
HTML_MESSAGE_COUNT = 10
HTML_MESSAGE_CHARS = 3500
HTML_TOTAL_CHARS = 8000
MESSAGE_FIELDS = ("recipient", "gstin", "supplier", "count", "gst_total", "missing", "sections")


def add_share_command(operations):
    parser = operations.add_parser("share", help="Prepare communications from an existing Purchase Reco workbook.")
    parser.add_argument("--workbook", type=Path, required=True)
    # Repeat to combine lists in one letter; without it, the Not-in-2B list as before.
    parser.add_argument("--finding", action="append", choices=SHARE_FINDINGS, default=None)
    parser.add_argument("--recipient", choices=("client", "supplier"), default="client")
    choose = parser.add_mutually_exclusive_group()
    choose.add_argument("--gstin", help="Select one supplier by GSTIN.")
    choose.add_argument("--supplier", type=int, help="Select one supplier by 1-based position (see --summary-only).")
    parser.add_argument("--columns", help="Comma-separated keys: " + ",".join(COLUMNS))
    for flag in ("salutation", "name", "ca-contact", "header"):
        parser.add_argument("--" + flag, default="")
    parser.add_argument("--period", default="", help="Label shown in letters only; records are not filtered by period.")
    parser.add_argument("--format", choices=("auto", "text", "html"), default="auto",
                        help="auto: inline text, or one HTML file when messages are many or long.")
    parser.add_argument("--summary-only", action="store_true",
                        help="List supplier positions, names, GSTINs, counts and GST totals without letters.")
    parser.add_argument("--out", type=Path, help="New HTML file; required only to override the default bulk path.")
    parser.add_argument("--json", action="store_true", help="Return JSON (always used).")
    parser.set_defaults(handler=execute, local_purchase_reco=True)


def _findings(args):
    return normalize_findings(args.finding or ["books_only"])


def default_output_path(args):
    """Bulk HTML beside the workbook; also used by the fulminate-reco skill launcher."""
    return args.workbook.with_name(f"{args.workbook.stem} - {'+'.join(_findings(args))} communications.html").absolute()


def _use_html(args, messages):
    if not messages or args.format == "text":
        return False
    return (args.format == "html" or args.out is not None or len(messages) >= HTML_MESSAGE_COUNT
            or any(len(m["body"]) > HTML_MESSAGE_CHARS for m in messages)
            or sum(len(m["body"]) for m in messages) > HTML_TOTAL_CHARS)


def _summary(groups):
    """Supplier positions exactly as --supplier selects them; GST only for a single Not-in-2B or Not-in-books list."""
    suppliers = []
    for position, sections in enumerate(groups, 1):
        rows = [row for _, found in sections for row in found]
        single = len(sections) == 1 and sections[0][0] != MISMATCH
        suppliers.append({"position": position, "supplier": next((r["supplier"] for r in rows if r["supplier"]), ""),
                          "gstin": valid_gstin(rows[0]), "count": len(rows), "gst_total": gst_total(rows) if single else "",
                          "sections": [{"finding": finding, "count": len(found)} for finding, found in sections]})
    return suppliers


def _run(args):
    findings = _findings(args)
    sections, sources, warnings, period = [], [], [], ""
    for finding in findings:
        rows, source, notes, found_period = read_share_rows(args.workbook, finding)
        sections.append((finding, rows))
        sources.append(source)
        warnings += [note for note in notes if note not in warnings]
        period = period or found_period
    label = " ".join(args.period.split()) or period
    if args.period.strip() and period and label.casefold() != " ".join(period.split()).casefold():
        warnings.append("--period changes the letter label only; it differs from the workbook period and no records were filtered.")
    result = {"status": "completed", "source_sheet": " + ".join(dict.fromkeys(sources)), "findings": findings,
              "finding": "+".join(findings), "period": label, "workbook_period": period}
    if (args.summary_only or args.recipient == "supplier") and (warning := client_only_warning(sections)):
        warnings.append(warning)
    if args.summary_only:
        if args.out is not None or args.format != "auto" or args.gstin is not None or args.supplier is not None:
            raise ValueError("--summary-only lists suppliers only; remove --out, --format and supplier selectors.")
        groups = letter_groups(sections, "supplier")
        if any(not valid_gstin(group[0][1][0]) for group in groups):
            warnings.append(NO_GSTIN_WARNING)
        suppliers = _summary(groups)
        result.update(summary_only=True, recipient="supplier", supplier_count=len(suppliers), suppliers=suppliers)
        return {**result, "warnings": warnings} if warnings else result
    if args.recipient == "client" and (args.gstin is not None or args.supplier is not None):
        raise ValueError("Supplier selectors require --recipient supplier.")
    if args.out is not None and args.format == "text":
        raise ValueError("--out writes HTML; remove it or use --format html.")
    groups = letter_groups(sections, args.recipient)
    if args.gstin is not None:
        groups = [g for g in groups if valid_gstin(g[0][1][0]) and valid_gstin(g[0][1][0]) == args.gstin.strip().upper()]
        if not groups:
            raise ValueError("Supplier GSTIN not found in the selected finding.")
    if args.supplier is not None:
        if not 1 <= args.supplier <= len(groups):
            raise ValueError("Supplier position is out of range.")
        groups = [groups[args.supplier - 1]]
    if args.recipient == "supplier" and args.name and len(groups) > 1:
        raise ValueError("A personalised name requires a single supplier selection.")
    if args.recipient == "supplier" and any(not valid_gstin(group[0][1][0]) for group in groups):
        warnings.append(NO_GSTIN_WARNING)
    columns = [value.strip() for value in args.columns.split(",")] if args.columns is not None else None
    if columns is not None and (not columns or set(columns) - COLUMNS.keys() or len(set(columns)) != len(columns)):
        raise ValueError("Choose unique supported columns.")
    messages = [compose_share(g, recipient=args.recipient, columns=columns,
                                salutation=args.salutation, name=args.name, ca_contact=args.ca_contact,
                                header=args.header, period=label) for g in groups]
    if any(m["missing"] for m in messages):
        warnings.append("Some selected monetary values are missing; affected totals were omitted.")
    chosen = columns or DEFAULT_COLUMNS[args.recipient]
    html = _use_html(args, messages)
    result.update(recipient=args.recipient, columns=[key for key in COLUMNS if key in chosen], message_count=len(messages),
                  format="html" if html else "text")
    if warnings:
        result["warnings"] = warnings
    if html:
        output = (args.out or default_output_path(args)).absolute()
        if output.suffix.lower() != ".html" or not output.parent.is_dir():
            raise ValueError("Choose a new .html output in an existing folder.")
        if output.exists() or output.is_symlink():
            raise FileExistsError(output)
        with TemporaryDirectory(prefix=".fulminate-share-", dir=output.parent) as temp:
            staged = Path(temp) / output.name
            staged.write_text(html_document(messages), encoding="utf-8")
            publish_new_workbook(staged, output)
        result["output_path"] = str(output)
        result["letters"] = [{k: m[k] for k in MESSAGE_FIELDS} for m in messages]  # Bodies stay in the file.
    else:
        result["messages"] = [{**{k: m[k] for k in MESSAGE_FIELDS}, "body": m["body"]} for m in messages]
    return result


def execute(args):
    try:
        result, code = _run(args), 0
    except FileExistsError:
        result, code = {"status": "error", "code": "INPUT_ERROR", "message": "Output already exists. Choose a new path."}, 1
    except ValueError as exc:
        result, code = {"status": "error", "code": "INPUT_ERROR", "message": str(exc)}, 1
    except OSError:
        result, code = {"status": "error", "code": "IO_ERROR", "message": "Could not read the workbook or write the HTML output."}, 1
    except KeyboardInterrupt:
        result, code = {"status": "error", "code": "CANCELLED", "message": "Communication generation cancelled."}, 130
    except Exception:
        result, code = {"status": "error", "code": "INTERNAL_ERROR", "message": "Could not generate communications from the supplied workbook."}, 1
    print(json.dumps(result, ensure_ascii=True, separators=(",", ":"), allow_nan=False))
    return code
