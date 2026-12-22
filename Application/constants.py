"""Shared constants for GST downloader modules."""

MONTH_ABBR = {
    "01": "Jan", "02": "Feb", "03": "Mar", "04": "Apr",
    "05": "May", "06": "Jun", "07": "Jul", "08": "Aug",
    "09": "Sep", "10": "Oct", "11": "Nov", "12": "Dec",
}

CLIENTS_COLUMNS = [
    "#",
    "Client ID",
    "GST_username",
    "GST_password",
    "GSTIN",
    "Name",
    "Mobile",
    "Email",
    "IT_login",
    "IT_pwd",
    "IT_TDS_login",
    "IT_TDS_pwd",
    "segments",
]

# ---------------------------------------------------------------------------
# Purchase Register import (2B reconciliation - beta)
# ---------------------------------------------------------------------------

PURCHASE_REGISTER_SHEET_NAME = "Purchase_Register"

PURCHASE_REGISTER_DOC_TYPES = [
    "B2B",
    "CREDIT NOTE",
    "DEBIT NOTE",
]

# Keep column names stable: used for template generation + validation.
PURCHASE_REGISTER_COLUMNS_REQUIRED = [
    "Supplier GSTIN",
    "Invoice number",
    "Invoice Date",
    "Taxable value",
    "IGST",
    "CGST",
    "SGST",
    "Cess",
]

PURCHASE_REGISTER_COLUMNS_OPTIONAL = [
    "Supplier name",
    "Invoice Value",
    "Total Tax",
]

PURCHASE_REGISTER_COLUMNS = PURCHASE_REGISTER_COLUMNS_REQUIRED + PURCHASE_REGISTER_COLUMNS_OPTIONAL

# ---------------------------------------------------------------------------
# Sales Register import (GSTR-1 reconciliation)
# ---------------------------------------------------------------------------

SALES_REGISTER_SHEET_NAME = "Sales_Register"

SALES_REGISTER_DOC_TYPES = [
    "B2B",
    "B2CL",
    "EXP",
    "CREDIT NOTE",
    "DEBIT NOTE",
    "BILL OF SUPPLY",
    "DELIVERY CHALLAN",
    "OTHER",
]

SALES_REGISTER_COLUMNS_REQUIRED = [
    "Recipient GSTIN",
    "Invoice number",
    "Invoice Date",
    "Document type",
    "Taxable value",
    "IGST",
    "CGST",
    "SGST",
    "Cess",
]

SALES_REGISTER_COLUMNS_OPTIONAL = [
    "Recipient name",
    "Invoice Value",
    "Books S.No.",
    "GSTR-1 Section",
    "HSN/SAC",
    "Goods/Services",
    "Place of supply",
    "Original invoice reference",
    "Movement type",
    "EWB expected",
    "Shipping bill number",
    "Shipping bill date",
    "Port code",
    "Supply Treatment",
    "Document Status",
    "EWB Number",
    "Item Description",
    "Remarks",
    "Total Tax",
]

SALES_REGISTER_COLUMNS = SALES_REGISTER_COLUMNS_REQUIRED + SALES_REGISTER_COLUMNS_OPTIONAL

PERIOD_MIN_YEAR = 2017
PERIOD_MAX_YEAR = 2030

GSTIN_PATTERN = r"^[0-9]{2}[A-Z]{5}[0-9]{4}[A-Z][0-9A-Z]Z[0-9A-Z]$"

RETURN_FORMATS = {
    "GSTR1": {".zip": "GSTR1_zip", ".pdf": "GSTR1_pdf"},
    "GSTR2A": {".json": "GSTR2A_json"},
    "GSTR2B": {".json": "GSTR2B_json", ".xlsx": "GSTR2B_excel"},
    "GSTR3B": {".json": "GSTR3B_json", ".pdf": "GSTR3B_pdf"},
    "GSTR2X": {".pdf": "GSTR2X_pdf"},
    "ELECTRONIC_CASH_LEDGER": {".csv": "ECL_csv"},
}

ALL_FORMAT_KEYS = [
    "GSTR1_zip", "GSTR1_pdf",
    "GSTR2A_json",
    "GSTR2B_json", "GSTR2B_excel",
    "GSTR3B_json", "GSTR3B_pdf", "GSTR3B_sysgen_pdf",
    "GSTR2X_pdf",
    "ECL_csv",
]
