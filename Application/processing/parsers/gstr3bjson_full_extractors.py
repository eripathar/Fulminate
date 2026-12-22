"""
gstr3bjson_full_extractors.py
------------------------------
Section-by-section extractors for GSTR-3B JSON parsing.
Called exclusively by gstr3bjson_full.parse_dict().
"""

from __future__ import annotations

from typing import Any

from .gstr3bjson_full_helpers import (
    _f, _r, _bytype, _sumlist,
    _ITC_AVL_TYPES, _ITC_REV_TYPES, _ITC_INELG_TYPES,
    _TRANCD_OSUP, _TRANCD_RCM,
)


def _extract_31(sup: dict, rec) -> None:
    def _s(key: str, *fields):
        block = sup.get(key) or {}
        return [_f(block.get(fk, 0.0)) for fk in fields]

    rec.t31a_txval, rec.t31a_igst, rec.t31a_cgst, rec.t31a_sgst, rec.t31a_cess = \
        _s("osup_det", "txval", "iamt", "camt", "samt", "csamt")
    rec.t31b_txval, rec.t31b_igst, rec.t31b_cess = \
        _s("osup_zero", "txval", "iamt", "csamt")
    rec.t31c_txval = _f((sup.get("osup_nil_exmp") or {}).get("txval", 0.0))
    rec.t31d_txval, rec.t31d_igst, rec.t31d_cgst, rec.t31d_sgst, rec.t31d_cess = \
        _s("isup_rev", "txval", "iamt", "camt", "samt", "csamt")
    rec.t31e_txval = _f((sup.get("osup_nongst") or {}).get("txval", 0.0))


def _extract_311(eco_raw: Any, rec) -> None:
    if isinstance(eco_raw, list):
        for fk, attr in [("iamt", "t311i_igst"), ("camt", "t311i_cgst"),
                          ("samt", "t311i_sgst"), ("csamt", "t311i_cess"), ("txval", "t311i_txval")]:
            setattr(rec, attr, _bytype(eco_raw, "ECOTXP", fk))
        rec.t311ii_txval = _bytype(eco_raw, "ECOTREG", "txval")
    elif isinstance(eco_raw, dict):
        eco_sup = eco_raw.get("eco_sup") or {}
        eco_reg = eco_raw.get("eco_reg_sup") or {}
        rec.t311i_txval  = _f(eco_sup.get("txval"))
        rec.t311i_igst   = _f(eco_sup.get("iamt"))
        rec.t311i_cgst   = _f(eco_sup.get("camt"))
        rec.t311i_sgst   = _f(eco_sup.get("samt"))
        rec.t311i_cess   = _f(eco_sup.get("csamt"))
        rec.t311ii_txval = _f(eco_reg.get("txval"))


def _extract_32(inter_sup: dict, rec) -> None:
    for key, tv, ig in [
        ("unreg_details", "t32_unreg_txval", "t32_unreg_igst"),
        ("comp_details",  "t32_comp_txval",  "t32_comp_igst"),
        ("uin_details",   "t32_uin_txval",   "t32_uin_igst"),
    ]:
        lst = inter_sup.get(key) or []
        setattr(rec, tv, _sumlist(lst, "txval"))
        setattr(rec, ig,  _sumlist(lst, "iamt"))


def _extract_4(itc_elg: dict, rec) -> None:
    itc_avl   = itc_elg.get("itc_avl") or []
    itc_rev   = itc_elg.get("itc_rev") or []
    itc_net   = itc_elg.get("itc_net") or {}
    itc_inelg = itc_elg.get("itc_inelg") or []
    heads = [("igst", "iamt"), ("cgst", "camt"), ("sgst", "samt"), ("cess", "csamt")]

    for ty, pfx in _ITC_AVL_TYPES.items():
        for head, fk in heads:
            setattr(rec, f"{pfx}_{head}", _bytype(itc_avl, ty, fk))
    for head, fk in heads:
        setattr(rec, f"t4a_tot_{head}",
                sum(_bytype(itc_avl, ty, fk) for ty in _ITC_AVL_TYPES))

    for ty, pfx in _ITC_REV_TYPES.items():
        for head, fk in heads:
            setattr(rec, f"{pfx}_{head}", _bytype(itc_rev, ty, fk))
    for head, fk in heads:
        setattr(rec, f"t4b_tot_{head}",
                sum(_bytype(itc_rev, ty, fk) for ty in _ITC_REV_TYPES))

    for head, fk in heads:
        portal_val = _f(itc_net.get(fk))
        if portal_val == 0.0:
            avl = sum(_bytype(itc_avl, ty, fk) for ty in _ITC_AVL_TYPES)
            rev = sum(_bytype(itc_rev, ty, fk) for ty in _ITC_REV_TYPES)
            portal_val = _r(avl - rev)
        setattr(rec, f"t4c_{head}", portal_val)

    for ty, pfx in _ITC_INELG_TYPES.items():
        for head, fk in heads:
            setattr(rec, f"{pfx}_{head}", _bytype(itc_inelg, ty, fk))


def _extract_5(sdata: dict, rec) -> None:
    isup = (sdata.get("inward_sup") or {}).get("isup_details") \
           or sdata.get("isup_details") \
           or []
    for ty, inter_a, intra_a in [
        ("GST",    "t5_exempt_inter", "t5_exempt_intra"),
        ("NONGST", "t5_nongst_inter", "t5_nongst_intra"),
    ]:
        setattr(rec, inter_a, _bytype(isup, ty, "inter"))
        setattr(rec, intra_a, _bytype(isup, ty, "intra"))


def _extract_51(intr_blk: dict, rec) -> None:
    intr  = intr_blk.get("intr_details")  or {}
    ltfee = intr_blk.get("ltfee_details") or {}
    rec.t51_intr_igst  = _f(intr.get("iamt"))
    rec.t51_intr_cgst  = _f(intr.get("camt"))
    rec.t51_intr_sgst  = _f(intr.get("samt"))
    rec.t51_intr_cess  = _f(intr.get("csamt"))
    rec.t51_ltfee_cgst = _f(ltfee.get("camt"))
    rec.t51_ltfee_sgst = _f(ltfee.get("samt"))


def _extract_61(tdata: dict, rec) -> None:
    rdbl = tdata.get("returnsDbCdredList") or {}

    if isinstance(rdbl, list):
        _extract_61_tx_prd_sum(rdbl, rec)
        return

    tax_pay  = rdbl.get("tax_pay") or []
    tax_paid = rdbl.get("tax_paid") or {}
    pd_itc   = tax_paid.get("pd_by_itc") or []
    pd_cash  = tax_paid.get("pd_by_cash") or []

    for entry in (tax_pay if isinstance(tax_pay, list) else []):
        if not isinstance(entry, dict):
            continue
        trancd = entry.get("trancd") or entry.get("tx_typ")
        heads = ["igst", "cgst", "sgst", "cess"]
        if trancd == _TRANCD_OSUP:
            for h in heads:
                setattr(rec, f"t61a_{h}_payable", _f((entry.get(h) or {}).get("tx")))
            rec.t61a_cgst_ltfee = _f((entry.get("cgst") or {}).get("fee"))
            rec.t61a_sgst_ltfee = _f((entry.get("sgst") or {}).get("fee"))
        elif trancd == _TRANCD_RCM:
            for h in heads:
                setattr(rec, f"t61b_{h}_payable", _f((entry.get(h) or {}).get("tx")))

    _xutil_map = {
        "igst_igst": "t61a_igst_by_igst", "igst_cgst": "t61a_igst_by_cgst",
        "igst_sgst": "t61a_igst_by_sgst", "cgst_igst": "t61a_cgst_by_igst",
        "cgst_cgst": "t61a_cgst_by_cgst", "sgst_igst": "t61a_sgst_by_igst",
        "sgst_sgst": "t61a_sgst_by_sgst", "cess_cess": "t61a_cess_by_cess",
    }
    for entry in (pd_itc if isinstance(pd_itc, list) else []):
        if not isinstance(entry, dict):
            continue
        for key, attr in _xutil_map.items():
            setattr(rec, attr, getattr(rec, attr, 0.0) + _f(entry.get(f"{key}_amt")))

    for entry in (pd_cash if isinstance(pd_cash, list) else []):
        if not isinstance(entry, dict):
            continue
        trancd = entry.get("trancd")
        if trancd == _TRANCD_OSUP:
            rec.t61a_igst_cash = _f((entry.get("igst") or {}).get("tx"))
            rec.t61a_cgst_cash = _f((entry.get("cgst") or {}).get("tx"))
            rec.t61a_sgst_cash = _f((entry.get("sgst") or {}).get("tx"))
            rec.t61a_cess_cash = _f((entry.get("cess") or {}).get("tx"))
            rec.t61a_igst_intr = _f((entry.get("igst") or {}).get("intr"))
            rec.t61a_cgst_intr = _f((entry.get("cgst") or {}).get("intr"))
            rec.t61a_sgst_intr = _f((entry.get("sgst") or {}).get("intr"))
            ltfee_c = _f((entry.get("cgst") or {}).get("fee"))
            ltfee_s = _f((entry.get("sgst") or {}).get("fee"))
            if ltfee_c:
                rec.t61a_cgst_ltfee = ltfee_c
            if ltfee_s:
                rec.t61a_sgst_ltfee = ltfee_s
        elif trancd == _TRANCD_RCM:
            rec.t61b_igst_cash = _f((entry.get("igst") or {}).get("tx"))
            rec.t61b_cgst_cash = _f((entry.get("cgst") or {}).get("tx"))
            rec.t61b_sgst_cash = _f((entry.get("sgst") or {}).get("tx"))
            rec.t61b_cess_cash = _f((entry.get("cess") or {}).get("tx"))
            rec.t61b_igst_intr = _f((entry.get("igst") or {}).get("intr"))
            rec.t61b_cgst_intr = _f((entry.get("cgst") or {}).get("intr"))
            rec.t61b_sgst_intr = _f((entry.get("sgst") or {}).get("intr"))


def _extract_61_tx_prd_sum(tx_prd: list, rec) -> None:
    for entry in tx_prd:
        if not isinstance(entry, dict):
            continue
        sec = {"OSUP": "a", "RCM": "b"}.get(str(entry.get("tx_typ", "")), "")
        if not sec:
            continue
        for h in ["igst", "cgst", "sgst", "cess"]:
            setattr(rec, f"t61{sec}_{h}_payable", _f(entry.get(f"tx_{h}", entry.get(h))))
            setattr(rec, f"t61{sec}_{h}_cash",    _f(entry.get(f"cash_{h}", entry.get(f"{h}_cash"))))
        rec.t61a_cgst_ltfee = _f(entry.get("fee_cgst", entry.get("cgst_fee")))
        rec.t61a_sgst_ltfee = _f(entry.get("fee_sgst", entry.get("sgst_fee")))
    rec.warnings.append("6.1: extracted from tx_prd_sum format")
