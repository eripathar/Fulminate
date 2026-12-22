from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Tuple

import pandas as pd

from Application.processing.source_files.read_files import raw_file_run

# ---------------------------------------------------------------------------
# Read-only GST facts derived from validated original files
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class GSTDBConfig:
    db_path: Path
    download_root: Path


class GSTDatabase:
    """Compatibility accessor deriving GST facts from authoritative originals."""

    def __init__(self, db_path: Path, download_root: Path):
        self.db_path = Path(db_path).expanduser().resolve()
        self.download_root = Path(download_root).expanduser().resolve()

    def is_available(self) -> bool:
        return self.download_root.is_dir()

    def query(self, sql: str, params: Optional[Sequence[Any]] = None) -> pd.DataFrame:
        """Legacy SQL calls have no raw-file equivalent; never reopen payload stores."""
        raise ValueError("GST SQL payload queries are no longer supported. Use validated original-file summary methods.")

    @raw_file_run
    def get_periods_available(self, gstin: str) -> List[str]:
        from Application.processing.ingestion.discovery import detect_fy_folders
        from Application.processing.ingestion.periods import get_fy_periods
        from Application.processing.source_files.select_files import select_files
        folder = self._resolve_gstin_folder(gstin)
        if not folder:
            return []
        available = set()
        for fy in detect_fy_folders(self.download_root, folder):
            periods = get_fy_periods(fy)
            for kind in ("GSTR1", "GSTR2B", "GSTR3B"):
                available.update(select_files(self.download_root, folder, periods, kind, "json").files)
        return sorted(available, key=lambda value: (value[2:], value[:2]), reverse=True)

    def _resolve_gstin_folder(self, gstin: str) -> Optional[str]:
        try:
            from Application.processing.clients.folders import extract_gstin_from_folder
            from Application.processing.ingestion.discovery import detect_gstin_folders

            folders = detect_gstin_folders(self.download_root)
            target_gstin = str(gstin or "").strip().upper()
            match = next((f for f in folders if extract_gstin_from_folder(str(f)) == target_gstin), None)
            return str(match) if match else None
        except Exception:
            return None

    def auto_ingest_download(self, gstin: str, return_type: str, period: str) -> bool:
        """Compatibility name: validate/register originals; no parsed database writes."""
        return self._load_latest_payload(gstin, return_type, period) is not None

    @raw_file_run
    def _load_latest_payload(self, gstin: str, return_type: str, period: str) -> Optional[dict]:
        from Application.processing.source_files.select_files import select_files
        from Application.processing.source_files.read_files import load_source_json
        from Application.processing.ingestion.gstr2b_files import combine_gstr2b_json_set
        folder = self._resolve_gstin_folder(gstin)
        if not folder:
            return None
        selected = select_files(self.download_root, folder, [period], return_type, "json")
        paths = selected.files.get(period, [])
        if not paths:
            return None
        if return_type.upper() == "GSTR2B":
            return combine_gstr2b_json_set(paths, expected_period=period)
        return selected.validated[paths[0]].payload or load_source_json(paths[0])

    @raw_file_run
    def get_gstr1_summary(self, gstin: str, period: str) -> pd.DataFrame:
        raw = self._load_latest_payload(gstin, "GSTR1", period)
        if not raw:
            return pd.DataFrame()

        try:
            from Application.processing.parsers import flatten_gstr1_for_export

            rows_by_sheet = flatten_gstr1_for_export(raw, period)
            section_map = {
                "B2B": pd.DataFrame(rows_by_sheet.get("b2b", [])),
                "CDNR": pd.DataFrame(rows_by_sheet.get("cdnr", [])),
                "HSN": pd.DataFrame(rows_by_sheet.get("hsn", [])),
            }

            out_rows: List[Dict[str, Any]] = []
            for section, df in section_map.items():
                if df.empty:
                    continue

                taxable = float(df.get("Taxable_Value", pd.Series(dtype=float)).fillna(0).sum())
                igst = float(df.get("IGST", pd.Series(dtype=float)).fillna(0).sum())
                cgst = float(df.get("CGST", pd.Series(dtype=float)).fillna(0).sum())
                sgst = float(df.get("SGST", pd.Series(dtype=float)).fillna(0).sum())
                cess = float(df.get("Cess", pd.Series(dtype=float)).fillna(0).sum())

                out_rows.append(
                    {
                        "section": section,
                        "rows": int(len(df)),
                        "taxable_value": taxable,
                        "igst": igst,
                        "cgst": cgst,
                        "sgst": sgst,
                        "cess": cess,
                        "total_tax": igst + cgst + sgst + cess,
                    }
                )

            if not out_rows:
                return pd.DataFrame()

            out = pd.DataFrame(out_rows)
            out = out.sort_values(by=["section"]).reset_index(drop=True)
            total_row = {
                "section": "TOTAL",
                "rows": int(out["rows"].sum()),
                "taxable_value": float(out["taxable_value"].sum()),
                "igst": float(out["igst"].sum()),
                "cgst": float(out["cgst"].sum()),
                "sgst": float(out["sgst"].sum()),
                "cess": float(out["cess"].sum()),
                "total_tax": float(out["total_tax"].sum()),
            }
            out = pd.concat([out, pd.DataFrame([total_row])], ignore_index=True)
            return out
        except Exception:
            return pd.DataFrame()

    @raw_file_run
    def get_gstr2b_itc(self, gstin: str, period: str) -> pd.DataFrame:
        raw = self._load_latest_payload(gstin, "GSTR2B", period)
        if not raw:
            return pd.DataFrame()

        try:
            from Application.processing.parsers import flatten_gstr2b_for_export

            rows_by_sheet = flatten_gstr2b_for_export(raw, period)
            b2b = pd.DataFrame(rows_by_sheet.get("b2b", []))
            if b2b.empty:
                return pd.DataFrame()

            grouped = (
                b2b.groupby(["Supplier_GSTIN", "Invoice_No"], dropna=False)[["IGST", "CGST", "SGST"]]
                .sum(numeric_only=True)
                .reset_index()
            )
            grouped = grouped.rename(
                columns={
                    "Supplier_GSTIN": "supplier_gstin",
                    "Invoice_No": "invoice_no",
                    "IGST": "itc_igst",
                    "CGST": "itc_cgst",
                    "SGST": "itc_sgst",
                }
            )
            return grouped
        except Exception:
            return pd.DataFrame()

    def _gstr3b_tax_paid_totals(self, raw: dict) -> Tuple[float, float, float]:
        """Best-effort tax paid totals from summary.data.tax_paid.* lists."""
        try:
            data = raw.get("summary", {}).get("data", {})
            tax_paid = data.get("tax_paid", {})
            entries = []
            for key in ("pd_by_itc", "pd_by_cash", "pd_by_nls"):
                v = tax_paid.get(key)
                if isinstance(v, list):
                    entries.extend(v)

            igst = 0.0
            cgst = 0.0
            sgst = 0.0
            for e in entries:
                if not isinstance(e, dict):
                    continue
                igst += float(e.get("igst_igst_amt", 0) or 0)
                igst += float(e.get("sgst_igst_amt", 0) or 0)
                igst += float(e.get("cgst_igst_amt", 0) or 0)

                cgst += float(e.get("cgst_cgst_amt", 0) or 0)
                cgst += float(e.get("igst_cgst_amt", 0) or 0)

                sgst += float(e.get("sgst_sgst_amt", 0) or 0)
                sgst += float(e.get("igst_sgst_amt", 0) or 0)

            return (igst, cgst, sgst)
        except Exception:
            return (0.0, 0.0, 0.0)

    @raw_file_run
    def get_gstr3b_summary(self, gstin: str, period: str) -> pd.DataFrame:
        raw = self._load_latest_payload(gstin, "GSTR3B", period)
        if not raw:
            return pd.DataFrame()

        try:
            from Application.processing.parsers import flatten_gstr3b_for_export

            rows_by_sheet = flatten_gstr3b_for_export(raw, period)
            summary = pd.DataFrame(rows_by_sheet.get("summary", []))
            if summary.empty:
                return pd.DataFrame()

            igst_paid, cgst_paid, sgst_paid = self._gstr3b_tax_paid_totals(raw)

            outward_taxable = float(summary.iloc[0].get("Outward_Taxable_TxVal", 0) or 0)
            itc_claimed_igst = float(summary.iloc[0].get("ITC_Net_IGST", 0) or 0)
            itc_claimed_cgst = float(summary.iloc[0].get("ITC_Net_CGST", 0) or 0)
            itc_claimed_sgst = float(summary.iloc[0].get("ITC_Net_SGST", 0) or 0)
            itc_claimed = itc_claimed_igst + itc_claimed_cgst + itc_claimed_sgst

            return pd.DataFrame(
                [
                    {
                        "outward_taxable": outward_taxable,
                        "itc_claimed": itc_claimed,
                        "itc_claimed_igst": itc_claimed_igst,
                        "itc_claimed_cgst": itc_claimed_cgst,
                        "itc_claimed_sgst": itc_claimed_sgst,
                        "tax_paid_igst": igst_paid,
                        "tax_paid_cgst": cgst_paid,
                        "tax_paid_sgst": sgst_paid,
                    }
                ]
            )
        except Exception:
            return pd.DataFrame()

    @raw_file_run
    def get_itc_reconciliation(self, gstin: str, period: str) -> pd.DataFrame:
        """Best-effort reconciliation.

        Note: GSTR-3B is summary-only, so supplier-wise matching isn't possible.
        We show supplier-wise available ITC from 2B with overall claimed totals from 3B.
        """
        df_2b = self.get_gstr2b_itc(gstin, period)
        df_3b = self.get_gstr3b_summary(gstin, period)

        if df_2b.empty and df_3b.empty:
            return pd.DataFrame()

        claimed = 0.0
        if not df_3b.empty:
            claimed = float(df_3b.iloc[0].get("itc_claimed", 0) or 0)

        if df_2b.empty:
            return pd.DataFrame([{ "supplier_gstin": "", "itc_available": 0.0, "itc_cgst_available": 0.0, "itc_claimed": claimed }])

        out = (
            df_2b.groupby(["supplier_gstin"], dropna=False)[["itc_igst", "itc_cgst", "itc_sgst"]]
            .sum(numeric_only=True)
            .reset_index()
        )
        out = out.rename(columns={"itc_igst": "itc_available", "itc_cgst": "itc_cgst_available"})
        out["itc_claimed"] = claimed
        return out[["supplier_gstin", "itc_available", "itc_cgst_available", "itc_claimed"]]

    @raw_file_run
    def get_itc_availed_vs_available(self, gstin: str, period: str) -> pd.DataFrame:
        df_2b = self.get_gstr2b_itc(gstin, period)
        df_3b = self.get_gstr3b_summary(gstin, period)
        if df_2b.empty and df_3b.empty:
            return pd.DataFrame()

        available_igst = float(df_2b.get("itc_igst", pd.Series(dtype=float)).fillna(0).sum()) if not df_2b.empty else 0.0
        available_cgst = float(df_2b.get("itc_cgst", pd.Series(dtype=float)).fillna(0).sum()) if not df_2b.empty else 0.0
        available_sgst = float(df_2b.get("itc_sgst", pd.Series(dtype=float)).fillna(0).sum()) if not df_2b.empty else 0.0
        available_total = available_igst + available_cgst + available_sgst

        availed_igst = 0.0
        availed_cgst = 0.0
        availed_sgst = 0.0
        availed_total = 0.0
        if not df_3b.empty:
            r = df_3b.iloc[0]
            availed_igst = float(r.get("itc_claimed_igst", 0) or 0)
            availed_cgst = float(r.get("itc_claimed_cgst", 0) or 0)
            availed_sgst = float(r.get("itc_claimed_sgst", 0) or 0)
            availed_total = float(r.get("itc_claimed", 0) or 0)

        return pd.DataFrame(
            [
                {
                    "period": period,
                    "itc_availed_3b": availed_total,
                    "itc_available_2b": available_total,
                    "difference": availed_total - available_total,
                    "available_2b_igst": available_igst,
                    "available_2b_cgst": available_cgst,
                    "available_2b_sgst": available_sgst,
                    "availed_3b_igst": availed_igst,
                    "availed_3b_cgst": availed_cgst,
                    "availed_3b_sgst": availed_sgst,
                }
            ]
        )


# ---------------------------------------------------------------------------
