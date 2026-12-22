"""Excel file properties for Fulminate exports. Edit labels and formatting here."""
from __future__ import annotations

from datetime import datetime, timezone
from functools import partial
from pathlib import Path
from shutil import copyfileobj
from tempfile import TemporaryDirectory
from xml.etree import ElementTree as ET
from zipfile import ZIP_DEFLATED, ZipFile

AUTHOR = "Fulminate"
DESCRIPTION = "Exported from Fulminate | https://github.com/eripathar/Fulminate"
STATUS = "Draft"
TAG = "@63"
VARIABLE_LIMIT = 16
GST_TITLE = "GST Working"
SUBJECTS = {
    "reco": "Reconciliation", "conso": "Consolidation", "returns": "GST Returns",
    "ledger": "Ledger", "annual": "Annual Return", "refund": "Refund",
    "notices": "Notices", "appeals": "Appeals", "drc03": "DRC-03", "matrix": "Appeals Matrix",
    "tax_comparison": "Tax Comparison", "register": "Register Template",
    "search": "Taxpayer Search", "invoice": "Self Invoice", "invoice_template": "Invoice Template",
    "backup": "Client Backup", "clients": "Client Export", "client_template": "Client Template",
    "26as": "Form 26AS",
}
GENERAL_TITLES = {"backup", "clients", "client_template", "26as", "register", "invoice_template"}
APP_XML = "docProps/app.xml"
EXT_NS = "{http://schemas.openxmlformats.org/officeDocument/2006/extended-properties}"


def _short(value):
    value = str(value or "").strip()
    return value if len(value) <= VARIABLE_LIMIT else value[:VARIABLE_LIMIT] + "..."


def company_name(trade_name="", legal_name=""):
    """Change the name priority here for all workbook properties."""
    return str(trade_name or "").strip() or str(legal_name or "").strip()


def _properties(kind, names=(), fy="", folder="", periods=(), base_dir=None, legal_name=""):
    company_names = list(dict.fromkeys(str(n).strip() for n in names if n and str(n).strip()))
    from Application.processing.clients.folders import extract_gstin_from_folder
    folder = str(folder or "")
    if Path(folder).name != folder or not extract_gstin_from_folder(folder):
        folder = ""
    if not company_names and folder and base_dir:
        from Application.processing.clients.identity import resolve_client_identity
        identity = resolve_client_identity(base_dir, folder)
        display = company_name(identity.trade_name, identity.legal_name)
        if display:
            company_names.append(display)
    if not company_names and folder:
        # Canonical folder is GSTIN_TradeName. Never use its identifier as a name.
        name = folder.partition("_")[2].replace("_", " ").strip()
        if name:
            company_names.append(name)
    if not company_names and legal_name:
        company_names.append(legal_name)
    if str(fy).strip().upper() in {"UNKNOWN", "N/A", "-"}:
        fy = ""
    years = [fy] if fy else []
    if not years and periods:
        from Application.business_rules.period_rules import period_to_fy
        years = list(dict.fromkeys(period_to_fy(p) for p in periods if len(str(p)) == 6 and str(p).isdigit()))
    company = ", ".join(_short(n) for n in company_names)
    year = ", ".join(f"FY {_short(item)}" for item in years)
    subject = SUBJECTS[kind]
    title = " | ".join(filter(None, (company, subject if kind in GENERAL_TITLES else GST_TITLE, year)))
    return dict(title=title, subject=subject, creator=AUTHOR, lastModifiedBy=AUTHOR,
                description=DESCRIPTION, contentStatus=STATUS, category=None,
                keywords=", ".join(filter(None, (TAG, year)))), company


class _WorkbookArchive(ZipFile):
    """openpyxl generates extended properties internally. Add Company as it writes them."""

    def writestr(self, entry, data, *args, **kwargs):
        if entry == APP_XML and self.company:
            root = ET.fromstring(data)
            field = root.find(EXT_NS + "Company")
            if field is None:
                field = ET.SubElement(root, EXT_NS + "Company")
            field.text = self.company
            data = ET.tostring(root, encoding="utf-8")
        return super().writestr(entry, data, *args, **kwargs)


def save_export(workbook, destination, kind, *, previous=None, **context):
    from openpyxl.writer.excel import ExcelWriter

    props, company = _properties(kind, **context)
    if previous and workbook.properties.creator == AUTHOR and workbook.properties.contentStatus == STATUS:
        with ZipFile(previous) as source:
            if not company and APP_XML in source.namelist():
                company = ET.fromstring(source.read(APP_XML)).findtext(EXT_NS + "Company", "")
        if not context:
            props["title"] = workbook.properties.title
            props["keywords"] = workbook.properties.keywords
    for key, value in props.items():
        setattr(workbook.properties, key, value)
    now = datetime.now(timezone.utc).replace(tzinfo=None)
    workbook.properties.created = workbook.properties.modified = now
    with _WorkbookArchive(destination, "w", ZIP_DEFLATED, allowZip64=True) as archive:
        archive.company = company
        ExcelWriter(workbook, archive).save()


def excel_writer(destination, kind, *, metadata=None, **options):
    import pandas as pd

    writer = pd.ExcelWriter(destination, **options)
    writer.book.save = partial(save_export, writer.book, kind=kind, **(metadata or {}))
    return writer


def save_excel_com(workbook, destination, kind, **context):
    """Preserve native Excel output, replacing only its two metadata parts."""
    from openpyxl.packaging.core import DocumentProperties
    from openpyxl.xml.functions import tostring

    props, company = _properties(kind, **context)
    now = datetime.now(timezone.utc).replace(tzinfo=None)
    core = DocumentProperties(**props, created=now, modified=now)
    destination = Path(destination)
    with TemporaryDirectory(dir=destination.parent) as staging:
        native = Path(staging) / "native.xlsx"
        complete = Path(staging) / "complete.xlsx"
        workbook.SaveAs(str(native), FileFormat=51)
        workbook.Close(SaveChanges=False)
        with ZipFile(native) as source, ZipFile(complete, "w") as target:
            for entry in source.infolist():
                if entry.filename == "docProps/core.xml":
                    target.writestr(entry, tostring(core.to_tree()))
                elif entry.filename == APP_XML:
                    root = ET.fromstring(source.read(entry))
                    field = root.find(EXT_NS + "Company")
                    if field is None:
                        field = ET.SubElement(root, EXT_NS + "Company")
                    field.text = company
                    target.writestr(entry, ET.tostring(root, encoding="utf-8"))
                else:
                    with source.open(entry) as reader, target.open(entry, "w") as writer:
                        copyfileobj(reader, writer)
        complete.replace(destination)
