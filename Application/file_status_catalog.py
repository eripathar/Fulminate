from __future__ import annotations

from Application.constants import ALL_FORMAT_KEYS

FILE_STATUS_KEYS = [key for key in ALL_FORMAT_KEYS if key != "ECL_csv"]
DATABASE_STATUS_KEYS = {"GSTR1_zip", "GSTR2B_json", "GSTR3B_json"}
FILE_STATUS_GROUPS = [
    ("GSTR 1", ["GSTR1_zip", "GSTR1_pdf"]),
    ("GSTR 2A", ["GSTR2A_json"]),
    ("GSTR 2B", ["GSTR2B_json", "GSTR2B_excel"]),
    ("GSTR 3B", ["GSTR3B_json", "GSTR3B_pdf", "GSTR3B_sysgen_pdf"]),
    ("TDS and TCS", ["GSTR2X_pdf"]),
]
FILE_STATUS_SUBHEADERS = {
    "GSTR1_zip": "Zip",
    "GSTR1_pdf": "Pdf",
    "GSTR2A_json": "Json",
    "GSTR2B_json": "Json",
    "GSTR2B_excel": "Excel",
    "GSTR3B_json": "Json",
    "GSTR3B_pdf": "Pdf",
    "GSTR3B_sysgen_pdf": "Sysgen Pdf",
    "GSTR2X_pdf": "Pdf",
}
