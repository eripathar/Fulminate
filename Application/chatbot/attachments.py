"""Safe attachment storage and lightweight register classification for chat."""
from __future__ import annotations

import re
from pathlib import Path
from typing import Any

ALLOWED_SUFFIXES = {".xlsx", ".xls", ".pdf"}


def inspect_attachment(path: Path) -> dict[str, Any]:
    suffix = path.suffix.lower()
    if suffix not in ALLOWED_SUFFIXES:
        raise ValueError("Chat attachments support .xlsx, .xls, and .pdf files.")
    headers = _read_headers(path)
    text = " ".join(headers).lower()
    if any(token in text for token in ("voucher", "party ledger", "gstin/u in", "bill no")):
        kind, confidence = "tally", "high"
    elif any(token in text for token in ("invoice", "taxable", "supplier", "cgst", "igst")):
        kind, confidence = "purchase_register", "high"
    else:
        kind, confidence = "unknown", "low"
    return {"kind": kind, "confidence": confidence, "headers": headers[:20], "reco_ready": suffix in {".xlsx", ".xls"}}


def _read_headers(path: Path) -> list[str]:
    if path.suffix.lower() == ".pdf":
        try:
            import pdfplumber
        except ImportError as exc:  # pragma: no cover - core dependency declares it
            raise ValueError("PDF inspection is unavailable in this installation.") from exc
        with pdfplumber.open(str(path)) as pdf:
            text = "\n".join((page.extract_text() or "") for page in pdf.pages[:2])
        return _tokens(text)
    import pandas as pd

    frame = pd.read_excel(path, nrows=5, header=None)
    values = [str(value).strip() for value in frame.fillna("").to_numpy().flatten() if str(value).strip()]
    return values[:100]


def _tokens(value: str) -> list[str]:
    return [token.strip() for token in re.split(r"[\r\n\t,|]+", value) if token.strip()]
