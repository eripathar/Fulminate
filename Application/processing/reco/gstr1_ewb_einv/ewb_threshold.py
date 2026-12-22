"""E-Way Bill threshold engine for GSTR-1 × EWB × E-Invoice reconciliation.

Implements Rule 138 of CGST Rules, 2017.

Threshold logic:
  - INTERSTATE: Rs. 50,000 for ALL states without exception.
  - INTRASTATE: State-specific; ranges from NIL (J&K, Kerala) to Rs. 2,00,000 (Rajasthan city).

Inter vs. intrastate detection:
  Derived from GSTIN state code (first 2 digits) vs. POS code (first 2 digits of POS string).
  e.g. supplier GSTIN "33ZZZCZ0000Z1Z8" → state code "33" (Tamil Nadu).
       POS "33 - Tamil Nadu" → "33". Same → intrastate. Different → interstate.

  # TODO (future): Also validate using CGST/SGST/IGST presence in the invoice data.
  #   If IGST > 0 and CGST == 0 → interstate (cross-check against POS-derived logic).
  #   If CGST > 0 and SGST > 0 and IGST == 0 → intrastate.
  #   Mismatch between POS-derived and tax-derived = flag as anomaly.

Exemptions (Rule 138(14) and related notifications):
  - Non-motorised conveyance
  - Customs port/ICD/CFS movements
  - Schedule III non-supply
  - Chapter 71: jewellery, precious metals, gems, currency (EXCEPT HSN 7117 imitation jewellery)
  - Alcoholic liquor, petroleum crude, HSD, petrol, natural gas, ATF
  - Nil-rated goods (Notification 2/2017-CT(Rate)): fresh produce, cereals, live animals,
    fresh milk, unbranded staples, books, salt, etc.
  - LPG (household/NDEC), Kerosene (PDS), postal baggage
  - Empty cargo containers, empty LPG cylinders (non-supply movement)
  - Defence/Government by rail, Nepal/Bhutan movement
  - Within 20 km to weighbridge (with delivery challan)
  - Within 50 km (consignor to transporter, same state) — only exempts Part-B filling
    NOTE: Part-A is still required; the 50km rule exempts the Part-B vehicle number entry,
    NOT the e-way bill generation itself. However practically treated as no-EWB needed
    for intrastate short-distance movements. Flag as EWB_DISTANCE_EXEMPT in output.

  # TODO (future): Check client's default HSN profile (from Application/browser_core/profile.py
  #   or a future client_profile_store extension) to pre-classify goods as exempt/non-exempt
  #   at the client level, reducing manual per-invoice review.

State code mapping follows GST portal POS codes (01-38).

"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Dict, Optional, Tuple


# ---------------------------------------------------------------------------
# State code → State name mapping (GST portal POS codes)
# ---------------------------------------------------------------------------

STATE_CODE_MAP: Dict[str, str] = {
    "01": "Jammu & Kashmir",
    "02": "Himachal Pradesh",
    "03": "Punjab",
    "04": "Chandigarh",
    "05": "Uttarakhand",
    "06": "Haryana",
    "07": "Delhi",
    "08": "Rajasthan",
    "09": "Uttar Pradesh",
    "10": "Bihar",
    "11": "Sikkim",
    "12": "Arunachal Pradesh",
    "13": "Nagaland",
    "14": "Manipur",
    "15": "Mizoram",
    "16": "Tripura",
    "17": "Meghalaya",
    "18": "Assam",
    "19": "West Bengal",
    "20": "Jharkhand",
    "21": "Odisha",
    "22": "Chhattisgarh",
    "23": "Madhya Pradesh",
    "24": "Gujarat",
    "26": "Dadra & Nagar Haveli and Daman & Diu",
    "27": "Maharashtra",
    "28": "Andhra Pradesh (Old)",
    "29": "Karnataka",
    "30": "Goa",
    "31": "Lakshadweep",
    "32": "Kerala",
    "33": "Tamil Nadu",
    "34": "Puducherry",
    "35": "Andaman & Nicobar Islands",
    "36": "Telangana",
    "37": "Andhra Pradesh",
    "38": "Ladakh",
    "97": "Other Territory",
    "99": "Centre Jurisdiction",
}

# Reverse map: state name → code (lowercase for lookup)
_STATE_NAME_TO_CODE: Dict[str, str] = {v.lower(): k for k, v in STATE_CODE_MAP.items()}


# ---------------------------------------------------------------------------
# Intrastate threshold table
# Unit: Indian Rupees. None = no intrastate EWB required at all.
# ---------------------------------------------------------------------------

@dataclass(frozen=True)
class IntraStateRule:
    """Intrastate EWB threshold rule for a state."""
    threshold: Optional[int]          # None = no EWB required for intrastate
    notes: str = ""                    # Human-readable notes for output
    city_threshold: Optional[int] = None  # Higher within-city limit (Rajasthan)
    specified_goods_only: bool = False    # True = threshold applies only to notified goods


# State code → IntraStateRule
INTRASTATE_RULES: Dict[str, IntraStateRule] = {
    # --- No intrastate EWB required ---
    "01": IntraStateRule(None,  "J&K: No intrastate e-way bill required"),
    "38": IntraStateRule(None,  "Ladakh: No intrastate e-way bill required"),
    "32": IntraStateRule(None,  "Kerala: No intrastate e-way bill required (except gold from Jan 2025)"),
    # TODO: Kerala gold (HSN 7108) became mandatory from 20-Jan-2025; add HSN check when
    #       client profile HSN list is available.

    # --- Rs. 50,000 (standard) ---
    "37": IntraStateRule(50_000,  "Andhra Pradesh: Rs. 50,000 for all taxable goods"),
    "12": IntraStateRule(50_000,  "Arunachal Pradesh: Rs. 50,000 for all taxable goods"),
    "18": IntraStateRule(50_000,  "Assam: Rs. 50,000 for all taxable goods"),
    "04": IntraStateRule(50_000,  "Chandigarh: Rs. 50,000 for all taxable goods"),
    "06": IntraStateRule(50_000,  "Haryana: Rs. 50,000 for all taxable goods"),
    "02": IntraStateRule(50_000,  "Himachal Pradesh: Rs. 50,000 for all taxable goods"),
    "29": IntraStateRule(50_000,  "Karnataka: Rs. 50,000 for all taxable goods"),
    "14": IntraStateRule(50_000,  "Manipur: Rs. 50,000 for all taxable goods"),
    "17": IntraStateRule(50_000,  "Meghalaya: Rs. 50,000 for all taxable goods"),
    "15": IntraStateRule(50_000,  "Mizoram: Rs. 50,000 for all taxable goods"),
    "13": IntraStateRule(50_000,  "Nagaland: Rs. 50,000 for all taxable goods"),
    "21": IntraStateRule(50_000,  "Odisha: Rs. 50,000 for all taxable goods"),
    "34": IntraStateRule(50_000,  "Puducherry: Rs. 50,000 for all taxable goods"),
    "11": IntraStateRule(50_000,  "Sikkim: Rs. 50,000 for all taxable goods"),
    "36": IntraStateRule(50_000,  "Telangana: Rs. 50,000 for all taxable goods"),
    "16": IntraStateRule(50_000,  "Tripura: Rs. 50,000 for all taxable goods"),
    "09": IntraStateRule(50_000,  "Uttar Pradesh: Rs. 50,000 for all taxable goods"),
    "05": IntraStateRule(50_000,  "Uttarakhand: Rs. 50,000 for all taxable goods"),
    "19": IntraStateRule(50_000,  "West Bengal: Rs. 50,000 (effective 1-Dec-2023; was Rs. 1,00,000)"),

    # --- Rs. 50,000 on specified goods only ---
    "22": IntraStateRule(50_000,  "Chhattisgarh: Rs. 50,000 for 15 notified goods only; others exempt",
                         specified_goods_only=True),
    "30": IntraStateRule(50_000,  "Goa: Rs. 50,000 for 22 notified goods only; others exempt",
                         specified_goods_only=True),
    "24": IntraStateRule(50_000,  "Gujarat: Rs. 50,000 for 19 notified goods only; others exempt",
                         specified_goods_only=True),

    # --- Rs. 1,00,000 ---
    "10": IntraStateRule(1_00_000, "Bihar: Rs. 1,00,000 for all goods"),
    "07": IntraStateRule(1_00_000, "Delhi: Rs. 1,00,000 for all goods"),
    "20": IntraStateRule(1_00_000, "Jharkhand: Rs. 1,00,000 for most goods (12 specified items at Rs. 50,000)"),
    "23": IntraStateRule(1_00_000, "Madhya Pradesh: Rs. 1,00,000 (tobacco, pan masala, medicine, API at Rs. 50,000)"),
    "27": IntraStateRule(1_00_000, "Maharashtra: Rs. 1,00,000 (Hank/Yarn/Fabric/Garments for job work within 50km exempt)"),
    "03": IntraStateRule(1_00_000, "Punjab: Rs. 1,00,000 for all goods (specified goods at Rs. 50,000)"),
    "33": IntraStateRule(1_00_000, "Tamil Nadu: Rs. 1,00,000 for all taxable goods"),

    # --- Rajasthan: special city vs state rule ---
    "08": IntraStateRule(
        threshold=1_00_000,
        city_threshold=2_00_000,
        notes=(
            "Rajasthan: Rs. 2,00,000 within city (excl. tobacco, wood, iron-steel); "
            "Rs. 1,00,000 intrastate"
        ),
    ),
}

# Interstate threshold is uniform across all states
INTERSTATE_THRESHOLD: int = 50_000


# ---------------------------------------------------------------------------
# Rule 138(14) — Goods exempt from EWB regardless of value
# HSN chapter/heading prefixes. Match by startswith on cleaned HSN string.
# ---------------------------------------------------------------------------

# Chapters/headings always exempt (Rule 138(14) Annexure)
EXEMPT_HSN_PREFIXES: Tuple[str, ...] = (
    # Live animals and fresh/chilled unprocessed food
    "0101", "0102", "0103", "0104", "0105", "0106",
    "0201", "0202", "0203", "0204", "0205", "0206", "0207", "0208", "0209", "0210",
    "0301", "0302", "0304", "0306", "0307", "0308",
    "0401", "0403", "0406", "0407", "0409",
    "0501", "0506", "050790", "0511",
    # Live trees
    "06",
    # Fresh vegetables
    "0701", "0702", "0703", "0704", "0705", "0706", "0707", "0708", "0709",
    "0712", "0713", "0714",
    # Fresh fruits
    "0801", "0802", "0803", "0804", "0805", "0806", "0807", "0808", "0809", "0810", "0814",
    # Seeds of quality (Chapter 9, 12)
    "0901", "0902",
    # Cereals (unbranded)
    "1001", "1002", "1003", "1004", "1005", "1006", "1007", "1008",
    "1101", "1102", "1103", "1104", "1105", "1106",
    # Oil seeds (seed quality)
    "1201", "1202", "1204", "1205", "1206", "1207", "1209", "1210", "1211", "1212",
    "1213", "1214",
    # Lac, Shellac, Betel leaves, Jaggery
    "1301", "14049040", "1701", "1702",
    # Puffed rice, pappad, bread, water (non-bottled), tender coconut water
    "1904", "1905", "2201", "22029090",
    # Animal/poultry feed
    "2302", "2304", "2305", "2306", "2308", "2309",
    # Salt, DCP
    "2501", "2835",
    # Human blood, contraceptives
    "3002", "3006",
    # Organic manure (unbranded)
    "3101",
    # Kajal, kumkum, bindi, sindur
    "3304",
    # Municipal waste
    "3825",
    # Plastic bangles, condoms
    "3926", "4014",
    # Firewood, charcoal
    "4401", "4402",
    # Stamp papers, postal items, currency, cheques
    "4802", "4817", "4907",
    # Printed books, newspapers, children's books, maps
    "4901", "4902", "4903", "4905",
    # Silk, wool, jute, coir
    "5001", "5002", "5003", "5101", "5102", "5103", "5303", "5305",
    # Gandhi Topi, Khadi yarn (Chapter 52)
    "52",
    # Indian National Flag (Chapter 63)
    "63",
    # Processed human hair
    "6703",
    # Earthen pots, clay lamps
    "691200",
    # Glass bangles
    "7018",
    # Chapter 71: jewellery, precious metals, gems, currency
    # EXCEPT HSN 7117 (imitation jewellery — NOT exempt)
    "7101", "7102", "7103", "7104", "7105", "7106", "7107", "7108",
    "7109", "7110", "7111", "7112", "7113", "7114", "7115", "7116",
    "7118",  # 7117 is intentionally omitted — imitation jewellery NOT exempt
    # Agricultural tools
    "8201",
    # Amber charkha, handloom
    "8445", "8446",
    # Spacecraft
    "880260",
    # Hearing aids
    "9021",
    # Musical instruments (indigenous handmade) — Chapter 92
    "92",
    # Muddhas, jhadoo; slate pencils, chalk, slates
    "9603", "9609", "961000",
    # Passenger baggage
    "9803",
)

# Goods always exempt regardless of HSN (transported by type)
# These are checked by supply type / description, not HSN
EXEMPT_SUPPLY_TYPES = frozenset({
    # Alcoholic liquor, petroleum products (Chapter 27 + liquor)
    # These are outside GST net but EWB also not required
    "ALCOHOLIC_LIQUOR",
    "PETROLEUM_CRUDE",
    "HSD",           # High Speed Diesel
    "PETROL",
    "NATURAL_GAS",
    "ATF",           # Aviation Turbine Fuel
    # Rule 138(14) Annexure items
    "LPG_HOUSEHOLD",   # LPG for household / NDEC customers
    "KEROSENE_PDS",    # Kerosene under Public Distribution System
    "POSTAL_BAGGAGE",  # Department of Posts
    "CURRENCY",
    "USED_HOUSEHOLD_EFFECTS",
    "EMPTY_CARGO_CONTAINER",
    "EMPTY_LPG_CYLINDER",   # non-supply movement
    "DEFENCE_CONSIGNMENT",  # Ministry of Defence
    "NEPAL_BHUTAN",         # Cross-border Nepal/Bhutan movement
    "NON_MOTORISED",        # Bullock cart, bicycle, handcart, etc.
    "CUSTOMS_BONDED",       # Port → ICD/CFS under customs bond
    "WEIGHBRIDGE",          # Within 20 km to weighbridge with delivery challan
    "SCHEDULE_III",         # Not a supply under Schedule III
})


# ---------------------------------------------------------------------------
# EWB status constants
# ---------------------------------------------------------------------------

EWB_STATUS_MATCH              = "ewb_match"           # EWB present and values match
EWB_STATUS_VALUE_MISMATCH     = "ewb_value_mismatch"  # EWB present but value differs
EWB_STATUS_MISSING            = "ewb_missing"          # EWB absent AND above threshold — needs attention
EWB_STATUS_BELOW_THRESHOLD    = "ewb_below_threshold"  # Invoice below threshold — EWB not required
EWB_STATUS_VOLUNTARY          = "ewb_voluntary"        # Below threshold but EWB generated anyway
EWB_STATUS_GOODS_EXEMPT       = "ewb_goods_exempt"     # Goods exempt under Rule 138(14)
EWB_STATUS_STATE_EXEMPT       = "ewb_state_exempt"     # State exempts intrastate EWB (J&K, Kerala)
EWB_STATUS_DISTANCE_EXEMPT    = "ewb_distance_exempt"  # Within 50 km (Part-B not needed)
EWB_STATUS_NOT_APPLICABLE     = "ewb_na"               # EWB not applicable for this supply type

EWB_STATUS_DISPLAY: Dict[str, str] = {
    EWB_STATUS_MATCH:           "EWB Match",
    EWB_STATUS_VALUE_MISMATCH:  "EWB Value Mismatch",
    EWB_STATUS_MISSING:         "EWB Missing (above threshold)",
    EWB_STATUS_BELOW_THRESHOLD: "EWB Not Required (below threshold)",
    EWB_STATUS_VOLUNTARY:       "EWB Generated Voluntarily (below threshold)",
    EWB_STATUS_GOODS_EXEMPT:    "EWB Not Required (exempt goods)",
    EWB_STATUS_STATE_EXEMPT:    "EWB Not Required (state exemption)",
    EWB_STATUS_DISTANCE_EXEMPT: "EWB Not Required (within 50 km)",
    EWB_STATUS_NOT_APPLICABLE:  "EWB Not Applicable",
}


# ---------------------------------------------------------------------------
# Threshold determination
# ---------------------------------------------------------------------------

@dataclass
class ThresholdResult:
    """Result of threshold check for a single invoice."""
    is_interstate: bool
    supplier_state_code: str
    pos_state_code: str
    threshold_applied: int          # 0 = exempt (no EWB needed)
    threshold_label: str            # Human-readable label for output column
    ewb_required: bool              # True = EWB is mandatory if above threshold
    rule_notes: str                 # Detail for output / audit trail


def _extract_state_code(gstin_or_pos: str) -> str:
    """Extract 2-digit state code from GSTIN or POS string.

    Handles formats:
      - GSTIN: '33ZZZCZ0000Z1Z8' → '33'
      - POS full: '33 - Tamil Nadu' → '33'
      - POS numeric: '33' → '33'
      - POS with leading zero: '07' → '07'
    """
    s = str(gstin_or_pos or "").strip()
    if not s:
        return ""
    # Take first 2 characters; works for GSTIN, POS code, and POS strings
    code = s[:2]
    if code.isdigit():
        return code.zfill(2)
    return ""


def is_hsn_exempt(hsn: str) -> bool:
    """Return True if HSN code is exempt from EWB under Rule 138(14).

    Strips non-numeric characters and matches against EXEMPT_HSN_PREFIXES.
    HSN 7117 (imitation jewellery) is explicitly NOT exempt.
    """
    if not hsn:
        return False
    cleaned = str(hsn).strip().replace(" ", "").replace(".", "")
    # Explicit non-exempt override: imitation jewellery
    if cleaned.startswith("7117"):
        return False
    for prefix in EXEMPT_HSN_PREFIXES:
        if cleaned.startswith(prefix):
            return True
    return False


def get_threshold(
    supplier_gstin: str,
    pos: str,
    invoice_value: float,
    hsn: str = "",
    supply_type_flag: str = "",
) -> ThresholdResult:
    """Determine EWB threshold for an invoice.

    Args:
        supplier_gstin: Supplier's GSTIN (first 2 digits = state code).
        pos:            Place of Supply string or code (first 2 digits = POS state code).
        invoice_value:  Invoice value in INR (used for reporting only; caller decides
                        whether invoice is above/below threshold).
        hsn:            HSN code of the primary goods (optional; used for goods-level
                        exemption check).
        supply_type_flag: One of EXEMPT_SUPPLY_TYPES values if known (optional).

    Returns:
        ThresholdResult with threshold, label, and applicability flags.

    Note:
        This function determines the applicable threshold; it does NOT determine
        whether a specific EWB is missing. The caller (reco engine) makes that
        determination by comparing this result against whether an EWB exists.
    """
    supplier_code = _extract_state_code(supplier_gstin)
    pos_code = _extract_state_code(pos)

    # --- Check supply-type exemptions first ---
    if supply_type_flag and supply_type_flag.upper() in EXEMPT_SUPPLY_TYPES:
        return ThresholdResult(
            is_interstate=supplier_code != pos_code,
            supplier_state_code=supplier_code,
            pos_state_code=pos_code,
            threshold_applied=0,
            threshold_label="Exempt (Rule 138(14) — supply type)",
            ewb_required=False,
            rule_notes=f"Supply type '{supply_type_flag}' is exempt from EWB requirement",
        )

    # --- Check HSN-based goods exemption ---
    if hsn and is_hsn_exempt(hsn):
        return ThresholdResult(
            is_interstate=supplier_code != pos_code,
            supplier_state_code=supplier_code,
            pos_state_code=pos_code,
            threshold_applied=0,
            threshold_label="Exempt (Rule 138(14) — goods)",
            ewb_required=False,
            rule_notes=f"HSN {hsn} is exempt from EWB under Rule 138(14) Annexure",
        )

    # --- Interstate vs Intrastate ---
    if not supplier_code or not pos_code:
        # Cannot determine — default to interstate threshold and flag
        return ThresholdResult(
            is_interstate=True,
            supplier_state_code=supplier_code,
            pos_state_code=pos_code,
            threshold_applied=INTERSTATE_THRESHOLD,
            threshold_label=f"Interstate (assumed — state codes missing): Rs. {INTERSTATE_THRESHOLD:,}",
            ewb_required=True,
            rule_notes="State codes could not be extracted; defaulted to interstate threshold",
        )

    is_interstate = supplier_code != pos_code

    if is_interstate:
        return ThresholdResult(
            is_interstate=True,
            supplier_state_code=supplier_code,
            pos_state_code=pos_code,
            threshold_applied=INTERSTATE_THRESHOLD,
            threshold_label=f"Interstate: Rs. {INTERSTATE_THRESHOLD:,}",
            ewb_required=True,
            rule_notes=(
                f"Interstate supply: supplier state {supplier_code} "
                f"({STATE_CODE_MAP.get(supplier_code, '?')}) → "
                f"POS {pos_code} ({STATE_CODE_MAP.get(pos_code, '?')})"
            ),
        )

    # --- Intrastate ---
    rule = INTRASTATE_RULES.get(supplier_code)
    state_name = STATE_CODE_MAP.get(supplier_code, f"State {supplier_code}")

    if rule is None:
        # Unknown state code — fall back to interstate threshold, flag it
        return ThresholdResult(
            is_interstate=False,
            supplier_state_code=supplier_code,
            pos_state_code=pos_code,
            threshold_applied=INTERSTATE_THRESHOLD,
            threshold_label=f"Intrastate (unknown state {supplier_code}): Rs. {INTERSTATE_THRESHOLD:,}",
            ewb_required=True,
            rule_notes=f"State code {supplier_code} not in threshold table; defaulted to Rs. 50,000",
        )

    if rule.threshold is None:
        # State where no intrastate EWB is required at all
        return ThresholdResult(
            is_interstate=False,
            supplier_state_code=supplier_code,
            pos_state_code=pos_code,
            threshold_applied=0,
            threshold_label=f"Intrastate {state_name}: No EWB required",
            ewb_required=False,
            rule_notes=rule.notes,
        )

    if rule.specified_goods_only:
        # Threshold applies only to notified goods; others are exempt intrastate
        # TODO: Add notified goods HSN list per state for precise determination.
        #       For now, if HSN is provided and not in a known notified list, mark as
        #       "specified goods rule — verify manually".
        label = (
            f"Intrastate {state_name}: Rs. {rule.threshold:,} "
            f"(specified goods only — verify HSN)"
        )
        return ThresholdResult(
            is_interstate=False,
            supplier_state_code=supplier_code,
            pos_state_code=pos_code,
            threshold_applied=rule.threshold,
            threshold_label=label,
            ewb_required=True,  # Conservative: assume required; HSN check can override
            rule_notes=rule.notes,
        )

    # Standard intrastate threshold
    label = f"Intrastate {state_name}: Rs. {rule.threshold:,}"
    if rule.city_threshold:
        label += f" (within city: Rs. {rule.city_threshold:,})"

    return ThresholdResult(
        is_interstate=False,
        supplier_state_code=supplier_code,
        pos_state_code=pos_code,
        threshold_applied=rule.threshold,
        threshold_label=label,
        ewb_required=True,
        rule_notes=rule.notes,
    )


def classify_ewb_presence(
    threshold_result: ThresholdResult,
    invoice_value: float,
    ewb_exists: bool,
) -> str:
    """Classify the EWB presence/absence for a single invoice.

    Returns one of the EWB_STATUS_* constants.

    Args:
        threshold_result: Output of get_threshold().
        invoice_value:    Invoice value in INR.
        ewb_exists:       True if an EWB record was found for this invoice.
    """
    if not threshold_result.ewb_required:
        if ewb_exists:
            return EWB_STATUS_VOLUNTARY  # Generated even though not required
        # Distinguish between state-level and goods-level exemption
        if threshold_result.threshold_applied == 0 and "state" in threshold_result.rule_notes.lower():
            return EWB_STATUS_STATE_EXEMPT
        if "138(14)" in threshold_result.rule_notes and "supply type" not in threshold_result.rule_notes:
            return EWB_STATUS_GOODS_EXEMPT
        return EWB_STATUS_NOT_APPLICABLE

    # EWB is required — check against threshold
    if invoice_value <= threshold_result.threshold_applied:
        if ewb_exists:
            return EWB_STATUS_VOLUNTARY   # Voluntary generation below threshold
        return EWB_STATUS_BELOW_THRESHOLD  # Not required (below threshold)

    # Invoice is above threshold — EWB IS required
    if not ewb_exists:
        return EWB_STATUS_MISSING   # Genuine missing EWB — needs attention
    return EWB_STATUS_MATCH  # Presence confirmed; value comparison done separately
