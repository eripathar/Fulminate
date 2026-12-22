from __future__ import annotations



import re

from dataclasses import dataclass

from datetime import date, datetime

from decimal import Decimal, ROUND_HALF_UP

from pathlib import Path

from typing import Callable, Dict, List, Optional, Sequence, Tuple



import pandas as pd

from Application.path_layout import recos_dir



from Application.constants import (

    PURCHASE_REGISTER_COLUMNS,

    PURCHASE_REGISTER_COLUMNS_REQUIRED,

    PURCHASE_REGISTER_DOC_TYPES,

    PURCHASE_REGISTER_SHEET_NAME,

)





@dataclass(frozen=True)

class RecoResult:

    out_path: Path

    matched_rows: int

    unmatched_purchase_rows: int

    unmatched_2b_rows: int

    counts_by_step: Dict[str, int]





STATUS_EXACT_MATCH = "match"

STATUS_MINOR_MISMATCH = "minor_mismatch"

STATUS_MISMATCH = "mismatch"

STATUS_FUZZY = "fuzzy_match"

STATUS_IN_BOOKS_NOT_IN_2B = "in books, not in 2B"

STATUS_IN_2B_NOT_IN_BOOKS = "in 2B, not in books"





STATUS_DISPLAY = {

    STATUS_EXACT_MATCH: "Match",

    STATUS_MINOR_MISMATCH: "Minor Mismatch",

    STATUS_MISMATCH: "Mismatch",

    STATUS_FUZZY: "Fuzzy Match",

    STATUS_IN_BOOKS_NOT_IN_2B: "In Books, Not in 2B",

    STATUS_IN_2B_NOT_IN_BOOKS: "In 2B, Not in Books",

}





STATUS_ORDER = [

    STATUS_EXACT_MATCH,

    STATUS_FUZZY,

    STATUS_MINOR_MISMATCH,

    STATUS_MISMATCH,

    STATUS_IN_BOOKS_NOT_IN_2B,

    STATUS_IN_2B_NOT_IN_BOOKS,

]





# Output column names (full_reco) per reference workbook: "column names for 2B reco.xlsx".

_FULL_RECO_COL_RENAME = {

    "Books GSTIN": "Books GSTIN",

    "Books Supplier Name": "Books Supplier Name",

    "Books Invoice No.": "Books Inv. No.",

    "Books Invoice Date": "Books Inv. Dt.",

    "Books Invoice Value": "Books Inv. Val.",

    "Books Taxable Value": "Books Taxbl. Val.",

    "Books IGST": "Books IGST",

    "Books CGST": "Books CGST",

    "Books SGST": "Books SGST",

    "Books Cess": "Books Cess",

    "2B Source": "Src",

    "2B GSTIN": "2B GSTIN",

    "2B Supplier Name": "2B Supplier Name",

    "2B Invoice No.": "2B Inv. No.",

    "2B Invoice Date": "2B Inv. Dt.",

    "2B Invoice Value": "2B Inv. Val.",

    "2B Taxable Value": "2B Taxable. Val.",

    "2B IGST": "2B IGST",

    "2B CGST": "2B CGST",

    "2B SGST": "2B SGST",

    "2B Cess": "2B Cess",

    "Difference Taxable Value": "Diff. Taxbl. Val.",

    "Difference IGST": "Diff. IGST",

    "Difference CGST": "Diff. CGST",

    "Difference SGST": "Diff. SGST",

    "Difference Cess": "Diff. Cess",

    "3B Taxable Value": "3B Taxbl. Val.",

    "3B IGST": "3B IGST",

    "3B CGST": "3B CGST",

    "3B SGST": "3B SGST",

    "Match Step": "Match Step",

    "Books S.No.": "Books_S.No.",

    "Status": "Status",

}





_DOC_TYPE_NORMALIZE = {

    "B2B": "B2B",

    "INV": "B2B",

    "INVOICE": "B2B",

    "CREDIT NOTE": "CREDIT NOTE",

    "CN": "CREDIT NOTE",

    "CR": "CREDIT NOTE",

    "C": "CREDIT NOTE",

    "DEBIT NOTE": "DEBIT NOTE",

    "DN": "DEBIT NOTE",

    "DR": "DEBIT NOTE",

    "D": "DEBIT NOTE",

}





def _round2(value: object) -> float:

    # Pandas/NumPy NaN should behave like empty.

    if _is_empty(value):

        return 0.0

    try:

        d = Decimal(str(value).strip() if value is not None else "0")

    except Exception:

        return 0.0

    if d.is_nan():

        return 0.0

    return float(d.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP))





def _to_text(value: object) -> str:

    # Prevent exporting literal 'nan' strings to Excel.

    if _is_empty(value):

        return ""

    return str(value)





def _is_empty(value: object) -> bool:

    if value is None:

        return True

    try:

        return bool(pd.isna(value))  # type: ignore[arg-type]

    except Exception:

        return False





def _normalize_gstin(gstin: object) -> str:

    return _to_text(gstin).strip().upper()





def _normalize_invoice_no_basic(inv: object) -> str:

    # Step 1 requires no normalization beyond stripping.

    return _to_text(inv).strip()





def _normalize_invoice_no_step2(inv: object, *, strip_leading_zeros: bool = False) -> str:

    # Per requirement: remove '-' and '/', case normalize, do nothing else.

    s = _to_text(inv).strip().upper()

    s = s.replace("-", "").replace("/", "")

    if strip_leading_zeros and s:

        s = s.lstrip("0") or "0"

    return s





def _dates_within_tolerance(d1: object, d2: object, *, tolerance_days: int = 0) -> bool:

    if _is_empty(d1) or _is_empty(d2):

        return False

    if not (isinstance(d1, date) and isinstance(d2, date)):

        return False

    return abs((d1 - d2).days) <= max(0, int(tolerance_days or 0))





def _invoice_matches(

    inv1: object,

    inv2: object,

    *,

    allow_suffix_match: bool = False,

    min_suffix_len: int = 5,

) -> bool:

    s1 = _to_text(inv1).strip().upper()

    s2 = _to_text(inv2).strip().upper()

    if not s1 or not s2:

        return False

    if s1 == s2:

        return True

    if not allow_suffix_match:

        return False

    shorter = s1 if len(s1) <= len(s2) else s2

    longer = s2 if len(s2) >= len(s1) else s1

    if len(shorter) < max(1, int(min_suffix_len or 0)):

        return False

    return longer.endswith(shorter)





def _filter_candidates_by_date(cand: pd.DataFrame, pr_date: object, *, tolerance_days: int = 0) -> pd.DataFrame:

    if not isinstance(pr_date, date):

        return cand.iloc[0:0]

    if max(0, int(tolerance_days or 0)) == 0:

        return cand[cand["Invoice Date"] == pr_date]

    return cand[cand["Invoice Date"].apply(lambda d: _dates_within_tolerance(d, pr_date, tolerance_days=tolerance_days))]





def _filter_candidates_by_invoice(

    cand: pd.DataFrame,

    inv_key: str,

    *,

    normalize_inv: bool,

    invoice_field: str = "_inv_norm",

    allow_suffix_match: bool = False,

) -> pd.DataFrame:

    if not inv_key:

        return cand.iloc[0:0]

    if not normalize_inv:

        return cand[cand["Invoice number"].astype(str).str.strip() == inv_key]

    if not allow_suffix_match:

        return cand[cand[invoice_field].astype(str).str.strip() == inv_key]

    inv_values = cand[invoice_field]

    if isinstance(inv_values, pd.DataFrame):

        inv_values = inv_values.iloc[:, 0]

    mask = inv_values.apply(lambda v: _invoice_matches(v, inv_key, allow_suffix_match=True))

    return cand.loc[mask]





def _parse_any_date(value: object) -> Optional[date]:

    if value is None:

        return None



    if isinstance(value, date) and not isinstance(value, datetime):

        return value

    if isinstance(value, datetime):

        return value.date()



    s = str(value).strip()

    if not s:

        return None



    for fmt in (

        "%d-%m-%Y", "%d/%m/%Y", "%Y-%m-%d", "%Y/%m/%d",

        "%d-%m-%y", "%d/%m/%y",

        "%d-%b-%Y", "%d-%b-%y", "%d/%b/%Y", "%d/%b/%y",

    ):

        try:

            return datetime.strptime(s, fmt).date()

        except Exception:

            pass



    try:

        dt = pd.to_datetime(s, errors="coerce", dayfirst=True)

        if pd.isna(dt):

            return None

        return dt.date()

    except Exception:

        return None







def _normalize_doc_type(value: object) -> str:

    raw = _to_text(value).strip().upper()

    if not raw:

        return ""



    raw = re.sub(r"\s+", " ", raw)

    return _DOC_TYPE_NORMALIZE.get(raw, raw)





def _doc_type_sign(doc_type: str) -> int:

    dt = _normalize_doc_type(doc_type)

    if dt == "CREDIT NOTE":

        return -1

    return 1





def _ensure_required_columns(df: pd.DataFrame, required: Sequence[str], *, label: str) -> None:

    cols = [str(c).strip() for c in df.columns]

    df.columns = cols



    missing = [c for c in required if c not in df.columns]

    if missing:

        raise ValueError(f"{label}: Missing required columns: {', '.join(missing)}")





def _normalize_pr_df(df: pd.DataFrame) -> pd.DataFrame:

    """Normalise a purchase-register DataFrame.



    Shared by both the file-load path and the Tally direct-import path.

    """

    rename_map = {

        "GSTIN": "Supplier GSTIN",

        "Supplier Name": "Supplier name",

        "Invoice No.": "Invoice number",

        "Invoice No": "Invoice number",

        "Inv No": "Invoice number",

        "Taxable Value": "Taxable value",

        "Taxable": "Taxable value",

    }

    df = df.rename(columns={k: v for k, v in rename_map.items() if k in df.columns})



    if "Books S.No." not in df.columns and "S.No." in df.columns:

        df = df.rename(columns={"S.No.": "Books S.No."})



    _ensure_required_columns(df, PURCHASE_REGISTER_COLUMNS_REQUIRED, label="Purchase Register")



    df = df.copy()

    df["Supplier GSTIN"] = df["Supplier GSTIN"].apply(_normalize_gstin)

    if "Supplier name" in df.columns:

        df["Supplier name"] = df["Supplier name"].fillna("").astype(str)



    df["Invoice number"] = df["Invoice number"].apply(_normalize_invoice_no_basic)

    df["Invoice Date"] = df["Invoice Date"].apply(_parse_any_date)

    df["Document type"] = df["Document type"].apply(_normalize_doc_type)



    sign = df["Document type"].apply(_doc_type_sign)

    for col in ("Taxable value", "IGST", "CGST", "SGST", "Cess"):

        df[col] = df[col].apply(_round2)

        df[col] = (df[col] * sign).apply(_round2)



    if "Invoice Value" in df.columns:

        df["Invoice Value"] = df["Invoice Value"].apply(_round2)

        df["Invoice Value"] = (df["Invoice Value"] * sign).apply(_round2)



    if "Books S.No." in df.columns:

        df["Books S.No."] = df["Books S.No."].apply(lambda v: "" if v is None else str(v).strip())

    else:

        df["Books S.No."] = ""



    df["_pr_row_id"] = range(1, len(df) + 1)

    df["_inv_norm"] = df["Invoice number"].apply(_normalize_invoice_no_step2)

    return df





def _load_purchase_register_xlsx(xlsx_path: Path) -> pd.DataFrame:

    df = pd.read_excel(

        xlsx_path,

        sheet_name=PURCHASE_REGISTER_SHEET_NAME,

        dtype={

            "Supplier GSTIN": str,

            "Supplier name": str,

            "Invoice number": str,

            "Invoice Date": object,

            "Document type": str,

        },

    )

    return _normalize_pr_df(df)





def _load_2b_conso_via_export(

    *,

    base_dir: Path,

    gstin_folder: str,

    periods: List[str],

    progress_callback: Optional[Callable[[str], None]] = None,

    source_mode: str = "ask",

    allow_missing_periods: bool = False,

) -> Tuple[pd.DataFrame, str]:

    from Application.processing.conso.gstr2b import collect_gstr2b_conso_rows


    def _report(msg: str):

        if progress_callback:

            progress_callback(msg)



    result = collect_gstr2b_conso_rows(

        base_dir=base_dir,

        gstin_folder=gstin_folder,

        periods=periods,

        progress_callback=progress_callback,

        source_mode=source_mode,

        allow_missing_periods=allow_missing_periods,

        return_source=True,

    )



    rows, source_desc = result if isinstance(result, tuple) and len(result) == 2 else (result, "-")

    if not rows:

        raise ValueError("2B: No data found for selected period(s)")



    _report("2B Purchase Reco: Preparing 2B rows...")



    df_2b = pd.DataFrame(rows)



    # Required columns for matching

    needed = [

        "Supplier GSTIN",

        "Invoice number",

        "Invoice Date",

        "Taxable value",

        "IGST",

        "CGST",

        "SGST",

        "Cess",

        "source",

    ]

    _ensure_required_columns(df_2b, needed, label="2B_Conso")



    df_2b = df_2b.copy()

    df_2b["Supplier GSTIN"] = df_2b["Supplier GSTIN"].apply(_normalize_gstin)

    if "Supplier name" in df_2b.columns:

        df_2b["Supplier name"] = df_2b["Supplier name"].fillna("").astype(str)

    else:

        df_2b["Supplier name"] = ""



    df_2b["Invoice number"] = df_2b["Invoice number"].apply(_normalize_invoice_no_basic)

    df_2b["Invoice Date"] = df_2b["Invoice Date"].apply(_parse_any_date)



    for col in ("Taxable value", "IGST", "CGST", "SGST", "Cess"):

        df_2b[col] = df_2b[col].apply(_round2)



    df_2b["_2b_row_id"] = range(1, len(df_2b) + 1)

    df_2b["_inv_norm"] = df_2b["Invoice number"].apply(_normalize_invoice_no_step2)



    return df_2b, source_desc





def _amounts_key(row: pd.Series) -> Tuple[float, float, float, float, float]:

    return (

        _round2(row.get("Taxable value")),

        _round2(row.get("IGST")),

        _round2(row.get("CGST")),

        _round2(row.get("SGST")),

        _round2(row.get("Cess")),

    )





def _exact_match(

    pr: pd.Series,

    b2: pd.Series,

    *,

    match_gstin: bool,

    normalize_inv: bool,

    taxable_tol: float = 0.0,

    match_tolerance: float = 0.0,

    date_tolerance_days: int = 0,

    invoice_field: str = "_inv_norm",

    allow_suffix_match: bool = False,

) -> bool:

    if match_gstin:

        if _normalize_gstin(pr.get("Supplier GSTIN")) != _normalize_gstin(b2.get("Supplier GSTIN")):

            return False



    d1 = pr.get("Invoice Date")

    d2 = b2.get("Invoice Date")

    if not _dates_within_tolerance(d1, d2, tolerance_days=date_tolerance_days):

        return False



    inv1 = pr.get(invoice_field) if normalize_inv else pr.get("Invoice number")

    inv2 = b2.get(invoice_field) if normalize_inv else b2.get("Invoice number")

    if not _invoice_matches(inv1, inv2, allow_suffix_match=allow_suffix_match if normalize_inv else False):

        return False



    pr_taxable, pr_igst, pr_cgst, pr_sgst, pr_cess = _amounts_key(pr)

    b2_taxable, b2_igst, b2_cgst, b2_sgst, b2_cess = _amounts_key(b2)



    tol = max(0.0, float(match_tolerance or 0.0))

    taxable_allow = max(0.0, float(taxable_tol or 0.0))



    if abs(pr_taxable - b2_taxable) > taxable_allow:

        return False



    return all(

        abs(a - b) <= tol

        for a, b in (

            (pr_igst, b2_igst),

            (pr_cgst, b2_cgst),

            (pr_sgst, b2_sgst),

            (pr_cess, b2_cess),

        )

    )





def _best_candidate_index(

    pr: pd.Series,

    candidates: pd.DataFrame,

    *,

    prefer_gstin: bool,

) -> Optional[int]:

    if candidates.empty:

        return None



    # Tie-break: prefer same GSTIN (when available), then date, then closest taxable.

    pr_gstin = _normalize_gstin(pr.get("Supplier GSTIN"))

    pr_date = pr.get("Invoice Date")

    pr_taxable = _round2(pr.get("Taxable value"))



    def _score(row: pd.Series) -> Tuple[int, int, float, int]:

        same_gstin = 1 if _normalize_gstin(row.get("Supplier GSTIN")) == pr_gstin else 0

        same_date = 1 if row.get("Invoice Date") == pr_date else 0

        taxable_diff = abs(_round2(row.get("Taxable value")) - pr_taxable)

        rid = int(row.get("_2b_row_id") or 0)

        return (

            same_gstin if prefer_gstin else 0,

            same_date,

            -taxable_diff,

            -rid,

        )



    best_idx: Optional[int] = None

    best_score: Optional[Tuple[int, int, float, int]] = None

    def _idx_to_int(x) -> int:

        if isinstance(x, int):

            return x

        try:

            return int(x)  # type: ignore[arg-type]

        except Exception:

            return int(str(x))



    for idx, row in candidates.iterrows():

        score = _score(row)

        if best_score is None or score > best_score:

            best_score = score

            best_idx = _idx_to_int(idx)

    return best_idx





def _fuzzy_ratio(a: str, b: str) -> float:

    from difflib import SequenceMatcher



    return float(SequenceMatcher(None, a, b).ratio())

