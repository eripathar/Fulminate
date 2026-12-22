"""Purchase Reco Share: load a finished workbook once, then render messages for the app.

Wording, grouping, amounts and both renderings stay in share_reader/share_renderer;
this module only adapts them to the dialog's options and default greeting.
"""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from Application.browser_core.contact_person_store import read_contact_person
from Application.path_layout import CLIENT_PROFILE_FILE, PROFILE_DIR
from Application.processing.reco.purchase_2b.share_letter import client_only_warning, compose_share, letter_groups, normalize_findings
from Application.processing.reco.purchase_2b.share_reader import SHARE_FINDINGS, read_share_rows
from Application.processing.reco.purchase_2b.share_renderer import COLUMNS, DEFAULT_COLUMNS, NO_GSTIN_WARNING, valid_gstin
from Application.storage_paths import checked_path

FIELD_LIMIT = 160


def load_share_source(workbook: Path, *, expected_gstin: str = "") -> dict[str, Any]:
    """Read every finding once. A finding the workbook cannot supply carries a plain error."""
    findings: dict[str, Any] = {}
    for finding in SHARE_FINDINGS:
        try:
            rows, source, warnings, period = read_share_rows(workbook, finding, expected_gstin=expected_gstin)
            findings[finding] = {"rows": rows, "source": source, "warnings": warnings, "period": period}
        except ValueError as exc:
            findings[finding] = {"error": str(exc)}
    if all("error" in item for item in findings.values()):
        raise ValueError(findings["books_only"]["error"])
    return findings


def default_client_contact(base_dir: Path, gstin_folder: str) -> dict[str, str] | None:
    """Saved contact person first, then a single authorized signatory; never a guess."""
    try:
        saved = read_contact_person(base_dir, gstin_folder)
        if saved:
            return {"salutation": saved["salutation"], "name": saved["name"], "source": "Saved contact person"}
        path = checked_path(base_dir, gstin_folder, PROFILE_DIR, CLIENT_PROFILE_FILE)
        profile = json.loads(path.read_text(encoding="utf-8"))
        signatories = profile.get("contacts", {}).get("authorized_signatories") or []
    except (OSError, ValueError, AttributeError):
        return None
    if not isinstance(signatories, list):
        return None
    names = [" ".join(str(item.get("name") or "").split()) for item in signatories if isinstance(item, dict)]
    names = [name for name in names if name]
    if len(names) != 1:
        return None
    return {"salutation": "", "name": names[0], "source": "From authorized signatory"}


def _text(value: Any) -> str:
    return " ".join(str(value or "").split())[:FIELD_LIMIT]


def render_share(findings: dict[str, Any], options: dict[str, Any], *, client_name: str, firm: dict[str, str]) -> dict[str, Any]:
    requested = options.get("findings")
    requested = [options.get("finding") or "books_only"] if requested is None else requested
    recipient = str(options.get("recipient") or "client")
    if not isinstance(requested, list) or recipient not in DEFAULT_COLUMNS:
        raise ValueError("Unsupported recipient or finding.")
    selected = normalize_findings(requested)
    for finding in selected:
        if "error" in findings[finding]:
            raise ValueError(findings[finding]["error"])
    data = findings[selected[0]]
    columns = options.get("columns")
    if columns is not None and (not isinstance(columns, list) or set(map(str, columns)) - COLUMNS.keys()):
        raise ValueError("Choose unique supported columns.")
    include_compliance = options.get("include_compliance", True)
    if not isinstance(include_compliance, bool):
        raise ValueError("Choose whether to include the compliance paragraph.")
    period = data["period"]
    header = subheader = ""
    if options.get("header"):
        firm_name = _text(firm.get("firm_name"))
        header = firm_name or _text(client_name)
        subheader = " · ".join(filter(None, (_text(client_name) if firm_name else "", period)))
    ca_contact = " / ".join(filter(None, (_text(firm.get("ca_phone")), _text(firm.get("ca_email")))))
    requested_sections = [(finding, findings[finding]["rows"]) for finding in selected]
    groups = letter_groups(requested_sections, recipient)
    overrides = options.get("overrides") if isinstance(options.get("overrides"), dict) else {}
    messages = []
    for index, sections in enumerate(groups):
        person = overrides.get(str(index)) if recipient == "supplier" else options
        person = person if isinstance(person, dict) else {}
        message = compose_share(sections, recipient=recipient, columns=columns,
                                  salutation=_text(person.get("salutation")), name=_text(person.get("name")),
                                  ca_contact=ca_contact, header=header, subheader=subheader, period=period,
                                  opening=_text(options.get("opening")), include_compliance=include_compliance)
        message.pop("missing", None)
        messages.append({"index": index, **message})
    warnings = list(dict.fromkeys(w for finding in selected for w in findings[finding]["warnings"]))
    if recipient == "supplier" and any(not valid_gstin(group[0][1][0]) for group in groups):
        warnings.append(NO_GSTIN_WARNING)
    if recipient == "supplier" and (warning := client_only_warning(requested_sections)):
        warnings.append(warning)
    # Missing amounts are already explained inside the message itself.
    sources = " + ".join(dict.fromkeys(findings[finding]["source"] for finding in selected))
    return {"finding": "+".join(selected), "findings": selected, "recipient": recipient, "source_sheet": sources,
            "period": period, "warnings": warnings, "messages": messages}
