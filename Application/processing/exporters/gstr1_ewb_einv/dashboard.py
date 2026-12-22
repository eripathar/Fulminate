from __future__ import annotations

from datetime import datetime



from typing import Any, Dict, List, Optional, Tuple

import pandas as pd



from openpyxl.styles import Alignment, Font, PatternFill

from openpyxl.utils import get_column_letter

from openpyxl.worksheet.worksheet import Worksheet



from Application.processing.reco.gstr1_ewb_einv.workflow import RecoOutput

from .summary import _df_full_reco, _sum_col



from .style import (
    STATUS_DISPLAY,
    STATUS_EWB_BELOW_THRESHOLD,
    STATUS_EWB_DISTANCE_EXEMPT,
    STATUS_EWB_GOODS_EXEMPT,
    STATUS_EWB_MATCH,
    STATUS_EWB_MISSING,
    STATUS_EWB_NA,
    STATUS_EWB_STATE_EXEMPT,
    STATUS_EWB_VALUE_MISMATCH,
    STATUS_EWB_VOLUNTARY,
    STATUS_FILLS,
    STATUS_FUZZY,
    STATUS_IN_EINV_ONLY,

    STATUS_IN_EWB_ONLY,

    STATUS_IN_G1_ONLY,

    STATUS_MATCH,

    STATUS_MINOR_MISMATCH,
    STATUS_MISMATCH,
    _HEX_BLUE,
    _HEX_GREEN,
    _HEX_GREY,
    _HEX_LTGREY,
    _HEX_ORANGE,
    _HEX_RED,
    _HEX_SAFFRON,
    _HEX_TEAL,
    _HEADER_FILL,
    _HEADER_FONT,
    _SUBHDR_FILL,

    _SUBHDR_FONT,

    _TOTAL_FONT,

    _pf,

    fmt_date,

    round2,

    to_text,

)



# Dataclass for a scenario definition row

from dataclasses import dataclass as _dc





@_dc

class _Scenario:

    icon: str

    label: str

    status_match: Optional[str]      # None = don't filter on Status

    ewb_status_match: Optional[str]  # None = don't filter on EWB Status

    einv_status_match: Optional[str] # None = don't filter on EInv Reco Status

    ewb_na: bool = False             # True = EWB N/A for this section

    einv_na: bool = False            # True = EInv N/A for this section

    fill_hex: Optional[str] = None   # override fill; None = derive from status





# Ordered list of scenarios — first match wins

_DASHBOARD_SCENARIOS: List[_Scenario] = [

    # ── Green: Full match ────────────────────────────────────────────────────

    _Scenario(

        icon="✅",

        label="G1 + EWB + EInv — Full Match",

        status_match=STATUS_MATCH,

        ewb_status_match=None, einv_status_match=None,

        fill_hex=_HEX_GREEN,

    ),

    # ── Green: G1 + EWB matched, EInv N/A (EXP / threshold-exempt sections) ─

    _Scenario(

        icon="✅",

        label="G1 + EWB Matched — EInv Not Applicable",

        status_match=STATUS_EWB_MATCH,

        ewb_status_match=STATUS_EWB_MATCH,

        einv_status_match=None,

        einv_na=True,

        fill_hex=_HEX_GREEN,

    ),

    # ── Saffron: Fuzzy match ─────────────────────────────────────────────────

    _Scenario(

        icon="🟡",

        label="Fuzzy Match (Invoice No. Variant)",

        status_match=STATUS_FUZZY,

        ewb_status_match=None, einv_status_match=None,

        fill_hex=_HEX_SAFFRON,

    ),

    # ── Saffron: EWB below threshold — graceful ──────────────────────────────

    _Scenario(

        icon="🟡",

        label="EWB Not Required — Below Threshold",

        status_match=None,

        ewb_status_match=STATUS_EWB_BELOW_THRESHOLD,

        einv_status_match=None,

        fill_hex=_HEX_SAFFRON,

    ),

    # ── Saffron: EWB voluntary (below threshold but generated anyway) ────────

    _Scenario(

        icon="🟡",

        label="EWB Generated Voluntarily (Below Threshold)",

        status_match=None,

        ewb_status_match=STATUS_EWB_VOLUNTARY,

        einv_status_match=None,

        fill_hex=_HEX_SAFFRON,

    ),

    # ── Teal: EWB exempt — goods ─────────────────────────────────────────────

    _Scenario(

        icon="🟡",

        label="EWB Not Required — Exempt Goods (Rule 138(14))",

        status_match=None,

        ewb_status_match=STATUS_EWB_GOODS_EXEMPT,

        einv_status_match=None,

        fill_hex=_HEX_TEAL,

    ),

    # ── Teal: EWB exempt — state ─────────────────────────────────────────────

    _Scenario(

        icon="🟡",

        label="EWB Not Required — State Exempt (Kerala/J&K etc.)",

        status_match=None,

        ewb_status_match=STATUS_EWB_STATE_EXEMPT,

        einv_status_match=None,

        fill_hex=_HEX_TEAL,

    ),

    # ── Teal: EWB exempt — short distance ────────────────────────────────────

    _Scenario(

        icon="🟡",

        label="EWB Not Required — Short Distance",

        status_match=None,

        ewb_status_match=STATUS_EWB_DISTANCE_EXEMPT,

        einv_status_match=None,

        fill_hex=_HEX_TEAL,

    ),

    # ── LtGrey: EWB N/A (section-level — AT, B2CS, NIL, DOC) ────────────────

    _Scenario(

        icon="⬜",

        label="EWB Not Applicable — Section N/A (B2CS / AT / NIL / DOC)",

        status_match=None,

        ewb_status_match=STATUS_EWB_NA,

        einv_status_match=None,

        ewb_na=True,

        einv_na=True,   # B2CS/AT/NIL also have no EInv

        fill_hex=_HEX_LTGREY,

    ),

    # ── Orange: Minor mismatch (amounts differ within tolerance) ─────────────

    _Scenario(

        icon="⚠️",

        label="Minor Mismatch (Amount Diff ≤ Tolerance)",

        status_match=STATUS_MINOR_MISMATCH,

        ewb_status_match=None, einv_status_match=None,

        fill_hex=_HEX_ORANGE,

    ),

    # ── Orange: EWB value mismatch ───────────────────────────────────────────

    _Scenario(

        icon="⚠️",

        label="EWB Value Mismatch (EWB Taxable ≠ G1 Taxable)",

        status_match=None,

        ewb_status_match=STATUS_EWB_VALUE_MISMATCH,

        einv_status_match=None,

        fill_hex=_HEX_ORANGE,

    ),

    # ── Grey: Mismatch ───────────────────────────────────────────────────────

    _Scenario(

        icon="⚠️",

        label="Mismatch (Beyond Tolerance)",

        status_match=STATUS_MISMATCH,

        ewb_status_match=None, einv_status_match=None,

        fill_hex=_HEX_GREY,

    ),

    # ── Red: EWB missing ─────────────────────────────────────────────────────

    _Scenario(

        icon="🔴",

        label="EWB Missing — Required but Not Generated",

        status_match=None,

        ewb_status_match=STATUS_EWB_MISSING,

        einv_status_match=None,

        fill_hex=_HEX_RED,

    ),

    # ── Red: G1 only (no EWB, no EInv — above threshold) ────────────────────

    _Scenario(

        icon="🔴",

        label="In GSTR-1 Only — No EWB & No E-Invoice",

        status_match=STATUS_IN_G1_ONLY,

        ewb_status_match=None, einv_status_match=None,

        fill_hex=_HEX_RED,

    ),

    # ── Blue: EWB orphan (no matching G1) ────────────────────────────────────

    _Scenario(

        icon="🔵",

        label="EWB Orphan — No Matching GSTR-1 Row",

        status_match=STATUS_IN_EWB_ONLY,

        ewb_status_match=None, einv_status_match=None,

        fill_hex=_HEX_BLUE,

    ),

    # ── Blue: EInv orphan (no matching G1) ───────────────────────────────────

    _Scenario(

        icon="🔵",

        label="E-Invoice Orphan — No Matching GSTR-1 Row",

        status_match=STATUS_IN_EINV_ONLY,

        ewb_status_match=None, einv_status_match=None,

        fill_hex=_HEX_BLUE,

    ),

]



# Fixed column widths for Dashboard sheet (compact, printable)

_DASH_COL_WIDTHS: Dict[int, float] = {

    1:  5,    # A: Icon

    2:  55,   # B: Scenario description

    3:  9,    # C: Count

    4:  14,   # D: G1 Taxable

    5:  12,   # E: G1 Tax

    6:  14,   # F: EWB Taxable

    7:  12,   # G: EWB Tax (structural — mostly blank for B2B)

    8:  14,   # H: EInv Taxable

    9:  12,   # I: EInv Tax

    10: 14,   # J: Diff G1-EWB

    11: 14,   # K: Diff G1-EInv

    12: 7,    # L: %

}



# Column indices for quick reference

_DC = {

    "icon":         1,

    "scenario":     2,

    "count":        3,

    "g1_tax":       4,

    "g1_gst":       5,

    "ewb_tax":      6,

    "ewb_gst":      7,   # NOTE: EWB B2B has no IGST/CGST/SGST split — will be blank for most rows

    "einv_tax":     8,

    "einv_gst":     9,

    "diff_ewb":     10,

    "diff_einv":    11,

    "pct":          12,

}



# Grey fill for cells where the source is structurally N/A

_NA_CELL_FILL = _pf("E8E8E8")

# Number format for currency cells in dashboard

_DASH_CURR_FMT = "#,##0.00"

# Number format for % column

_DASH_PCT_FMT  = "0.00"





def _match_scenario_mask(

    df: pd.DataFrame,

    sc: "_Scenario",

) -> "pd.Series":

    """Return a boolean mask for rows in df that match scenario sc.



    Matching rules:

      - status_match: exact match on "Status" column (if not None)

      - ewb_status_match: exact match on "EWB Status" column (if not None)

      - einv_status_match: exact match on "EInv Reco Status" column (if not None)



    When multiple fields are specified, all must match (AND logic).

    Returns a Series of False if df is empty.

    """

    if df.empty:

        return pd.Series(dtype=bool)



    mask = pd.Series([True] * len(df), index=df.index)



    if sc.status_match is not None:

        if "Status" in df.columns:

            mask &= df["Status"].astype(str).str.strip() == sc.status_match

        else:

            mask &= False



    if sc.ewb_status_match is not None:

        if "EWB Status" in df.columns:

            mask &= df["EWB Status"].astype(str).str.strip() == sc.ewb_status_match

        else:

            mask &= False



    if sc.einv_status_match is not None:

        if "EInv Reco Status" in df.columns:

            mask &= df["EInv Reco Status"].astype(str).str.strip() == sc.einv_status_match

        else:

            mask &= False



    return mask





def _build_dashboard_sheet(

    ws: Worksheet,

    reco: RecoOutput,

    *,

    hide_zero_tax_cols: bool = False,

) -> None:

    """Write the Source Coverage Matrix dashboard to ws.



    This is the first sheet the user sees.  It summarises all three sources

    (G1, EWB, EInv) in a single compact grid: one row per coverage scenario,

    colour-coded to match full_reco.



    Args:

        ws:                 Target worksheet (must be freshly created).

        reco:               RecoOutput from the reco engine.

        hide_zero_tax_cols: When True, hide E (G1 Tax), G (EWB Tax), I (EInv Tax)

                            columns if ALL values in that column are zero.

                            # TODO (wiring): Expose as checkbox in GUI pre-reco options.

    """

    df = _df_full_reco(reco)



    # Pre-compute grand total taxable (G1 Taxable) for % column

    grand_taxable = round2(_sum_col(df, "G1 Taxable")) if not df.empty else 0.0

    # For orphan EWB/EInv rows, use EWB/EInv Taxable since G1 Taxable is absent

    if not df.empty:

        ewb_only_mask  = (df["Status"].astype(str).str.strip() == STATUS_IN_EWB_ONLY) if "Status" in df.columns else pd.Series([False]*len(df), index=df.index)

        einv_only_mask = (df["Status"].astype(str).str.strip() == STATUS_IN_EINV_ONLY) if "Status" in df.columns else pd.Series([False]*len(df), index=df.index)

        grand_taxable += round2(_sum_col(df[ewb_only_mask], "EWB Taxable"))

        grand_taxable += round2(_sum_col(df[einv_only_mask], "EInv Taxable"))



    # ── Row 1: Title ──────────────────────────────────────────────────────────

    ws.row_dimensions[1].height = 22

    title_cell = ws.cell(row=1, column=1,

                          value="GSTR-1 × EWB × E-Invoice — Source Coverage Matrix")

    title_cell.font = Font(bold=True, size=13, color="1F3864")

    title_cell.alignment = Alignment(horizontal="left", vertical="center")

    # Timestamp right-aligned

    ts_cell = ws.cell(row=1, column=10,

                       value=datetime.now().strftime("%d-%m-%Y %H:%M"))

    ts_cell.font = Font(italic=True, size=9, color="666666")

    ts_cell.alignment = Alignment(horizontal="right")



    # ── Row 2: Source counts ──────────────────────────────────────────────────

    ws.row_dimensions[2].height = 16

    count_labels = [

        (1, ""),

        (2, f"GSTR-1: {reco.g1_count} rows"),

        (4, f"EWB: {reco.ewb_count} rows"),

        (6, f"E-Invoice: {reco.einv_count} rows"),

        (8, f"Matched: {reco.matched_count}"),

        (10, f"EWB Missing: {reco.ewb_missing_count}"),

    ]

    for col, val in count_labels:

        c = ws.cell(row=2, column=col, value=val)

        c.font = Font(italic=True, size=9, color="444444")



    # ── Row 3: Column headers ─────────────────────────────────────────────────

    ws.row_dimensions[3].height = 30

    headers = [

        "",              # A: Icon (no label)

        "Coverage Scenario",

        "Count",

        "G1 Taxable",

        "G1 Tax",

        "EWB Taxable",

        "EWB Tax",       # NOTE: Blank for most B2B rows (EWB has no IGST/CGST/SGST split)

        "EInv Taxable",

        "EInv Tax",

        "Diff G1-EWB",

        "Diff G1-EInv",

        "%",

    ]

    for col_idx, hdr in enumerate(headers, start=1):

        cell = ws.cell(row=3, column=col_idx, value=hdr)

        cell.font = _HEADER_FONT

        cell.fill = _HEADER_FILL

        cell.alignment = Alignment(

            horizontal="center" if col_idx != 2 else "left",

            vertical="center",

            wrap_text=True,

        )



    # ── Data rows: one per scenario ───────────────────────────────────────────

    data_start_row = 4

    current_row = data_start_row



    # Track column totals for TOTAL row (accumulate only non-N/A values)

    total_count       = 0

    total_g1_tax      = 0.0

    total_g1_gst      = 0.0

    total_ewb_tax     = 0.0

    total_einv_tax    = 0.0

    total_einv_gst    = 0.0



    # For column-zero-check: accumulate per tax column to decide hide

    all_g1_gst:   List[float] = []

    all_ewb_gst:  List[float] = []

    all_einv_gst: List[float] = []



    # Track remaining rows to avoid double-counting overlapping scenarios

    remaining_df = df



    for sc in _DASHBOARD_SCENARIOS:

        # ── Get matching rows ─────────────────────────────────────────────────

        if remaining_df.empty:

            sub = remaining_df

        else:

            mask = _match_scenario_mask(remaining_df, sc)

            sub  = remaining_df[mask] if mask.any() else remaining_df.iloc[0:0]

            # Remove matched rows for next iteration

            remaining_df = remaining_df[~mask]



        count = len(sub)



        # ── Compute amounts ───────────────────────────────────────────────────

        # G1 amounts: use G1 columns; for EWB/EInv orphans use their own columns

        if sc.status_match == STATUS_IN_EWB_ONLY:

            g1_taxable  = None    # No G1 row

            g1_gst      = None

            ewb_taxable = round2(_sum_col(sub, "EWB Taxable"))

            ewb_gst     = None    # EWB B2B has no IGST/CGST/SGST split

            einv_taxable= None

            einv_gst    = None

            diff_ewb    = None    # No G1 to diff against

            diff_einv   = None

        elif sc.status_match == STATUS_IN_EINV_ONLY:

            g1_taxable  = None

            g1_gst      = None

            ewb_taxable = None

            ewb_gst     = None

            einv_taxable= round2(_sum_col(sub, "EInv Taxable"))

            einv_gst    = round2(

                _sum_col(sub, "EInv IGST") +

                _sum_col(sub, "EInv CGST") +  # type: ignore[operator]

                _sum_col(sub, "EInv SGST")

            )

            diff_ewb    = None

            diff_einv   = None

        else:

            g1_taxable   = round2(_sum_col(sub, "G1 Taxable"))

            g1_igst      = round2(_sum_col(sub, "G1 IGST"))

            g1_cgst      = round2(_sum_col(sub, "G1 CGST"))

            g1_sgst      = round2(_sum_col(sub, "G1 SGST"))

            g1_gst       = round2(g1_igst + g1_cgst + g1_sgst)



            if sc.ewb_na:

                ewb_taxable = None

                ewb_gst     = None

                diff_ewb    = None

            else:

                ewb_taxable = round2(_sum_col(sub, "EWB Taxable"))

                ewb_gst     = None   # EWB B2B doesn't carry tax split

                diff_ewb    = round2(_sum_col(sub, "Diff Taxable")) if "Diff Taxable" in sub.columns else round2(g1_taxable - (ewb_taxable or 0.0))



            if sc.einv_na:

                einv_taxable = None

                einv_gst     = None

                diff_einv    = None

            else:

                einv_taxable = round2(_sum_col(sub, "EInv Taxable"))

                einv_igst    = round2(_sum_col(sub, "EInv IGST"))

                einv_cgst    = round2(_sum_col(sub, "EInv CGST"))

                einv_sgst    = round2(_sum_col(sub, "EInv SGST"))

                einv_gst     = round2(einv_igst + einv_cgst + einv_sgst)

                diff_einv    = round2(g1_taxable - einv_taxable)



        # ── Accumulate totals ─────────────────────────────────────────────────

        total_count    += count

        if g1_taxable is not None:   total_g1_tax   += g1_taxable

        if g1_gst is not None:       total_g1_gst   += g1_gst

        if ewb_taxable is not None:  total_ewb_tax  += ewb_taxable

        if einv_taxable is not None: total_einv_tax += einv_taxable

        if einv_gst is not None:     total_einv_gst += einv_gst

        all_g1_gst.append(g1_gst or 0.0)

        all_ewb_gst.append(ewb_gst or 0.0)

        all_einv_gst.append(einv_gst or 0.0)



        # ── Percentage of total G1 taxable ───────────────────────────────────

        base_for_pct = g1_taxable if g1_taxable is not None else (ewb_taxable if sc.status_match == STATUS_IN_EWB_ONLY else einv_taxable)

        if grand_taxable and grand_taxable > 0 and base_for_pct is not None:

            pct = round2(base_for_pct / grand_taxable * 100)

        else:

            pct = None



        # ── Determine row fill ────────────────────────────────────────────────

        row_fill = _pf(sc.fill_hex) if sc.fill_hex else STATUS_FILLS.get(sc.status_match or "", _pf(_HEX_LTGREY))



        # ── Write data row ────────────────────────────────────────────────────

        ws.row_dimensions[current_row].height = 18

        ws.cell(row=current_row, column=_DC["icon"],     value=sc.icon)

        ws.cell(row=current_row, column=_DC["scenario"], value=sc.label)

        ws.cell(row=current_row, column=_DC["count"],    value=count)

        ws.cell(row=current_row, column=_DC["g1_tax"],   value=g1_taxable)

        ws.cell(row=current_row, column=_DC["g1_gst"],   value=g1_gst)

        ws.cell(row=current_row, column=_DC["ewb_tax"],  value=ewb_taxable)

        ws.cell(row=current_row, column=_DC["ewb_gst"],  value=ewb_gst)

        ws.cell(row=current_row, column=_DC["einv_tax"], value=einv_taxable)

        ws.cell(row=current_row, column=_DC["einv_gst"], value=einv_gst)

        ws.cell(row=current_row, column=_DC["diff_ewb"], value=diff_ewb)

        ws.cell(row=current_row, column=_DC["diff_einv"],value=diff_einv)

        ws.cell(row=current_row, column=_DC["pct"],      value=pct)



        # ── Apply row-level fill ──────────────────────────────────────────────

        for c in range(1, 13):

            ws.cell(row=current_row, column=c).fill = row_fill



        # ── Grey out N/A cells (EWB-NA or EInv-NA columns) ───────────────────

        if sc.ewb_na:

            for c in [_DC["ewb_tax"], _DC["ewb_gst"], _DC["diff_ewb"]]:

                ws.cell(row=current_row, column=c).fill  = _NA_CELL_FILL

                ws.cell(row=current_row, column=c).value = "N/A"

        if sc.einv_na:

            for c in [_DC["einv_tax"], _DC["einv_gst"], _DC["diff_einv"]]:

                ws.cell(row=current_row, column=c).fill  = _NA_CELL_FILL

                ws.cell(row=current_row, column=c).value = "N/A"



        # ── Number formats ────────────────────────────────────────────────────

        for c in [_DC["g1_tax"], _DC["g1_gst"],

                  _DC["ewb_tax"], _DC["ewb_gst"],

                  _DC["einv_tax"], _DC["einv_gst"],

                  _DC["diff_ewb"], _DC["diff_einv"]]:

            cell = ws.cell(row=current_row, column=c)

            if cell.value not in (None, "N/A"):

                cell.number_format = _DASH_CURR_FMT

        ws.cell(row=current_row, column=_DC["pct"]).number_format = _DASH_PCT_FMT



        # ── Centre-align non-scenario columns ─────────────────────────────────

        ws.cell(row=current_row, column=_DC["icon"]).alignment = Alignment(horizontal="center", vertical="center")

        ws.cell(row=current_row, column=_DC["scenario"]).alignment = Alignment(horizontal="left", vertical="center", indent=1)

        for c in range(_DC["count"], 13):

            cell = ws.cell(row=current_row, column=c)

            if cell.value != "N/A":

                cell.alignment = Alignment(horizontal="right", vertical="center")

            else:

                cell.alignment = Alignment(horizontal="center", vertical="center")



        current_row += 1



    # ── TOTAL row ─────────────────────────────────────────────────────────────

    ws.row_dimensions[current_row].height = 20

    total_row_fill = _pf("C6EFCE")   # Slightly stronger green for total row

    total_pct = 100.0 if grand_taxable > 0 else None



    total_vals: Dict[int, Any] = {

        _DC["icon"]:     "Σ",

        _DC["scenario"]: "TOTAL",

        _DC["count"]:    total_count,

        _DC["g1_tax"]:   round2(total_g1_tax),

        _DC["g1_gst"]:   round2(total_g1_gst),

        _DC["ewb_tax"]:  round2(total_ewb_tax),

        _DC["ewb_gst"]:  None,

        _DC["einv_tax"]: round2(total_einv_tax),

        _DC["einv_gst"]: round2(total_einv_gst),

        _DC["diff_ewb"]: round2(total_g1_tax - total_ewb_tax),

        _DC["diff_einv"]:round2(total_g1_tax - total_einv_tax),

        _DC["pct"]:      total_pct,

    }

    for c, val in total_vals.items():

        cell = ws.cell(row=current_row, column=c, value=val)

        cell.font = _TOTAL_FONT

        cell.fill = total_row_fill

        if c not in (_DC["icon"], _DC["scenario"], _DC["count"], _DC["pct"]):

            if val is not None:

                cell.number_format = _DASH_CURR_FMT

    ws.cell(row=current_row, column=_DC["pct"]).number_format = _DASH_PCT_FMT

    ws.cell(row=current_row, column=_DC["icon"]).alignment = Alignment(horizontal="center")

    ws.cell(row=current_row, column=_DC["scenario"]).font = Font(bold=True)



    # ── Column widths ──────────────────────────────────────────────────────────

    for col_idx, width in _DASH_COL_WIDTHS.items():

        ws.column_dimensions[get_column_letter(col_idx)].width = width



    # ── Hide zero-tax columns if requested ────────────────────────────────────

    if hide_zero_tax_cols:

        # G1 Tax (col E)

        if all(abs(v) < 0.01 for v in all_g1_gst):

            ws.column_dimensions[get_column_letter(_DC["g1_gst"])].hidden = True

        # EWB Tax (col G) — usually all zero since EWB B2B has no split

        if all(abs(v) < 0.01 for v in all_ewb_gst):

            ws.column_dimensions[get_column_letter(_DC["ewb_gst"])].hidden = True

        # EInv Tax (col I)

        if all(abs(v) < 0.01 for v in all_einv_gst):

            ws.column_dimensions[get_column_letter(_DC["einv_gst"])].hidden = True



    # ── Freeze rows 1-3 (title + counts + header) ─────────────────────────────

    ws.freeze_panes = "A4"



    # ── Legend block (below TOTAL, 2 blank rows gap) ──────────────────────────

    legend_row = current_row + 3

    ws.cell(row=legend_row, column=1, value="Colour Legend").font = _SUBHDR_FONT

    legend_items: List[Tuple[str, str, str]] = [

        ("✅", "Green",   "Fully matched / compliant"),

        ("🟡", "Saffron", "Informational / OK but note"),

        ("🟡", "Teal",    "Exempt — EWB not required by law"),

        ("⚠️", "Orange",  "Mismatch / value difference — review"),

        ("⚠️", "Grey",    "Mismatch beyond tolerance — action needed"),

        ("🔴", "Red",     "Missing — EWB required or G1-only row"),

        ("🔵", "Blue",    "Orphan — present in EWB/EInv but not in G1"),

        ("⬜", "LtGrey",  "Section N/A — EWB/EInv not applicable"),

    ]

    legend_fills: Dict[str, str] = {

        "Green":   _HEX_GREEN,

        "Saffron": _HEX_SAFFRON,

        "Teal":    _HEX_TEAL,

        "Orange":  _HEX_ORANGE,

        "Grey":    _HEX_GREY,

        "Red":     _HEX_RED,

        "Blue":    _HEX_BLUE,

        "LtGrey":  _HEX_LTGREY,

    }

    for i, (icon, colour_name, desc) in enumerate(legend_items):

        r = legend_row + 1 + i

        ws.cell(row=r, column=1, value=icon).alignment = Alignment(horizontal="center")

        colour_cell = ws.cell(row=r, column=2, value=colour_name)

        colour_cell.fill  = _pf(legend_fills[colour_name])

        colour_cell.font  = Font(bold=True)

        ws.cell(row=r, column=3, value=desc)



