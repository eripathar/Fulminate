"""
gstr2bjoin.py
=============
Joins multiple GSTR-2B JSON part-files (same GSTIN + period) into one
merged JSON.  Handles the GST portal behaviour where large ITC datasets
are split into File-1-of-N, File-2-of-N, … downloads.

Usage (CLI):
    python gstr2bjoin.py <folder>
    python gstr2bjoin.py <folder> --gstin <GSTIN> --period 012024
    python gstr2bjoin.py file1.json file2.json file3.json

Usage (import):
    from gstr2bjoin import join_gstr2b_files, find_and_join_all

    merged = join_gstr2b_files(["file1.json", "file2.json"])
    # returns a single merged-JSON dict ready to be passed to parse_gstr2b_json()

    results = find_and_join_all("/path/to/downloads/GSTIN/")
    # returns { (gstin, period): merged_dict, ... } for every group found
"""

import json
import glob
import logging
import os
import re
import sys
from pathlib import Path
from typing import Optional

log = logging.getLogger(__name__)

# All docdata sections the portal can emit
DOCDATA_SECTIONS = ["b2b", "b2bdn", "cdnr", "isd", "impg", "impgsez",
                    "b2ba", "cdnra", "isda", "impga", "impgseza"]

# ITC-available summary — these are dicts keyed by section; we SUM the amounts
ITCAVL_KEYS = ["iamt", "camt", "samt", "csamt"]


# ── helpers ──────────────────────────────────────────────────────────────────

def _load_json(path: str) -> dict:
    with open(path, encoding="utf-8") as fh:
        return json.load(fh)


def _extract_meta(j: dict) -> dict:
    """Return top-level metadata fields from a 2B JSON blob."""
    data = j.get("data", j)          # portal wraps in {"data": {...}}
    return {
        "gstin":    data.get("gstin", ""),
        "rtnprd":   data.get("rtnprd", data.get("fp", "")),
        "gendt":    data.get("gendt", ""),
        "filenum":  int(data.get("filenum", 1)),
        "totfiles": int(data.get("totfiles", 1)),
        "version":  data.get("version", ""),
    }


def _get_docdata(j: dict) -> dict:
    data = j.get("data", j)
    return data.get("docdata", {})


def _get_itcavl(j: dict) -> dict:
    data = j.get("data", j)
    return data.get("itcavl", {})


# ── core merge logic ─────────────────────────────────────────────────────────

def join_gstr2b_files(file_paths: list[str]) -> dict:
    """
    Merge 2 or more GSTR-2B JSON part-files for the SAME (gstin, rtnprd).

    Args:
        file_paths: list of absolute/relative paths to .json files.

    Returns:
        A single merged JSON dict (same schema as a single-file 2B download).
        The returned dict has totfiles == len(file_paths) and filenum == 1
        (treated as the canonical single representation).

    Raises:
        ValueError  if files belong to different GSTINs or periods.
        FileNotFoundError  if any path does not exist.
    """
    if not file_paths:
        raise ValueError("No files provided to join_gstr2b_files()")

    if len(file_paths) == 1:
        log.debug("join_gstr2b_files: only 1 file, returning as-is")
        return _load_json(file_paths[0])

    blobs = [_load_json(p) for p in file_paths]
    metas = [_extract_meta(b) for b in blobs]

    # ── validation ──────────────────────────────────────────────────────────
    gstins  = {m["gstin"]  for m in metas}
    periods = {m["rtnprd"] for m in metas}
    if len(gstins) > 1:
        raise ValueError(f"Files span multiple GSTINs: {gstins}")
    if len(periods) > 1:
        raise ValueError(f"Files span multiple return periods: {periods}")

    totfiles_declared = max(m["totfiles"] for m in metas)
    if len(file_paths) < totfiles_declared:
        log.warning(
            "join_gstr2b_files: only %d of %d part-files supplied — "
            "merged output will be INCOMPLETE", len(file_paths), totfiles_declared
        )

    # ── merge docdata ───────────────────────────────────────────────────────
    merged_docdata: dict[str, list] = {sec: [] for sec in DOCDATA_SECTIONS}
    for blob in blobs:
        dd = _get_docdata(blob)
        for sec in DOCDATA_SECTIONS:
            entries = dd.get(sec, [])
            if entries:
                merged_docdata[sec].extend(entries)

    # Remove empty sections to keep the output clean
    merged_docdata = {k: v for k, v in merged_docdata.items() if v}

    # ── merge itcavl (sum amounts per section) ──────────────────────────────
    merged_itcavl: dict[str, dict] = {}
    for blob in blobs:
        for sec, amounts in _get_itcavl(blob).items():
            if sec not in merged_itcavl:
                merged_itcavl[sec] = {k: 0.0 for k in ITCAVL_KEYS}
            for k in ITCAVL_KEYS:
                merged_itcavl[sec][k] = round(
                    merged_itcavl[sec][k] + float(amounts.get(k, 0) or 0), 2
                )

    # ── build merged JSON ───────────────────────────────────────────────────
    base_meta = metas[0]
    merged = {
        "data": {
            "gstin":    base_meta["gstin"],
            "rtnprd":   base_meta["rtnprd"],
            "fp":       base_meta["rtnprd"],    # alias used by some parsers
            "gendt":    base_meta["gendt"],
            "version":  base_meta["version"],
            "filenum":  1,
            "totfiles": len(file_paths),        # actual count supplied
            "_joined":  True,                   # sentinel for downstream use
            "docdata":  merged_docdata,
            "itcavl":   merged_itcavl,
        }
    }

    log.info(
        "join_gstr2b_files: merged %d files for GSTIN=%s period=%s",
        len(file_paths), base_meta["gstin"], base_meta["rtnprd"]
    )
    return merged


# ── folder-level auto-discovery ──────────────────────────────────────────────

# Typical portal filename patterns (adjust if your download code names them differently):
#   012024_33ZZZCZ0000Z1Z8_GSTR2B_25042024.json            ← single file
#   012024_33ZZZCZ0000Z1Z8_GSTR2B_25042024_1.json          ← part 1
#   012024_33ZZZCZ0000Z1Z8_GSTR2B_25042024_2.json          ← part 2
#   012024_33ZZZCZ0000Z1Z8_GSTR2B_25042024_FILE1OF3.json   ← portal variant
_FNAME_RE = re.compile(
    r"(?P<period>\d{6})_(?P<gstin>[A-Z0-9]{15})_GSTR2B_",
    re.IGNORECASE,
)


def _group_key_from_filename(path: str) -> Optional[tuple[str, str]]:
    """Return (period, gstin) from a 2B JSON filename, or None if no match."""
    name = os.path.basename(path).upper()
    m = _FNAME_RE.search(name)
    if m:
        return m.group("period"), m.group("gstin")
    # Fallback: inspect JSON content
    try:
        meta = _extract_meta(_load_json(path))
        if meta["gstin"] and meta["rtnprd"]:
            return meta["rtnprd"], meta["gstin"]
    except Exception:
        pass
    return None


def find_and_join_all(
    folder: str,
    gstin: Optional[str] = None,
    period: Optional[str] = None,
) -> dict[tuple[str, str], dict]:
    """
    Scan *folder* for GSTR-2B JSON files, group by (period, gstin),
    and return a dict mapping each group key to its merged JSON.

    Args:
        folder: Directory to scan (non-recursive).
        gstin:  Optional filter — only process this GSTIN.
        period: Optional filter — only process this period (e.g. "012024").

    Returns:
        { (period, gstin): merged_json_dict }
        Groups with a single file are returned as-is (no join overhead).
    """
    json_files = glob.glob(os.path.join(folder, "*.json"))
    groups: dict[tuple[str, str], list[str]] = {}

    for fpath in sorted(json_files):
        key = _group_key_from_filename(fpath)
        if key is None:
            continue
        p, g = key
        if gstin  and g.upper() != gstin.upper():
            continue
        if period and p != period:
            continue
        groups.setdefault(key, []).append(fpath)

    results = {}
    for key, files in groups.items():
        try:
            results[key] = join_gstr2b_files(files)
        except Exception as exc:
            log.error("find_and_join_all: failed for %s — %s", key, exc)
    return results


def join_or_load(folder_or_files, gstin=None, period=None) -> Optional[dict]:
    """
    Convenience helper:
    - If a folder is given → find_and_join_all() and return the matching group.
    - If a list of files is given → join_gstr2b_files() directly.
    Returns None if nothing found.
    """
    if isinstance(folder_or_files, (str, Path)) and os.path.isdir(folder_or_files):
        results = find_and_join_all(str(folder_or_files), gstin=gstin, period=period)
        if not results:
            return None
        if len(results) == 1:
            return next(iter(results.values()))
        if gstin and period:
            return results.get((period, gstin.upper()))
        log.warning("join_or_load: multiple groups found, returning first")
        return next(iter(results.values()))
    elif isinstance(folder_or_files, list):
        return join_gstr2b_files(folder_or_files)
    else:
        return _load_json(str(folder_or_files))


# ── CLI ──────────────────────────────────────────────────────────────────────

def _cli():
    import argparse

    ap = argparse.ArgumentParser(
        description="Join multiple GSTR-2B JSON part-files into one merged JSON."
    )
    ap.add_argument("inputs", nargs="+",
                    help="One or more .json files OR a single folder path.")
    ap.add_argument("--gstin",  default=None, help="Filter by GSTIN (folder mode).")
    ap.add_argument("--period", default=None, help="Filter by period e.g. 012024 (folder mode).")
    ap.add_argument("--out",    default=None,
                    help="Output file path.  Defaults to <period>_<gstin>_GSTR2B_MERGED.json")
    args = ap.parse_args()

    logging.basicConfig(level=logging.INFO,
                        format="%(levelname)s  %(message)s")

    if len(args.inputs) == 1 and os.path.isdir(args.inputs[0]):
        groups = find_and_join_all(args.inputs[0],
                                   gstin=args.gstin, period=args.period)
        for (prd, gst), merged in groups.items():
            out = args.out or f"{prd}_{gst}_GSTR2B_MERGED.json"
            with open(out, "w", encoding="utf-8") as fh:
                json.dump(merged, fh, ensure_ascii=False, indent=2)
            print(f"Written: {out}")
    else:
        merged = join_gstr2b_files(args.inputs)
        meta   = _extract_meta(merged)
        out    = args.out or f"{meta['rtnprd']}_{meta['gstin']}_GSTR2B_MERGED.json"
        with open(out, "w", encoding="utf-8") as fh:
            json.dump(merged, fh, ensure_ascii=False, indent=2)
        print(f"Written: {out}")


if __name__ == "__main__":
    _cli()
