from __future__ import annotations

from typing import Callable


def iter_notes(container: object) -> list[dict]:
    out: list[dict] = []
    if isinstance(container, list):
        for item in container:
            if not isinstance(item, dict):
                continue
            nested = item.get("nt")
            if isinstance(nested, list) and nested:
                out.extend(note for note in nested if isinstance(note, dict))
            else:
                out.append(item)
    return out


def nil_breakup(gstr1_raw: dict, to_float: Callable[[object], float]) -> tuple[float, float]:
    nil_obj = gstr1_raw.get("nil")
    if not isinstance(nil_obj, dict) or not isinstance(nil_obj.get("inv"), list):
        return (0.0, 0.0)
    nil_exempt = non_gst = 0.0
    for row in nil_obj["inv"]:
        if isinstance(row, dict):
            nil_exempt += to_float(row.get("expt_amt")) + to_float(row.get("nil_amt"))
            non_gst += to_float(row.get("ngsup_amt"))
    return (nil_exempt, non_gst)
