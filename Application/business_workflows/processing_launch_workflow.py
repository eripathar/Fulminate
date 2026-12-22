from __future__ import annotations

from dataclasses import asdict
from datetime import date
from pathlib import Path
from typing import Any, Dict, Iterable, List, Sequence, Tuple

from Application.business_records.processing_records import (
    ConsoLaunchRecord,
    MissingDownloadRunRecord,
    PortalCompareLaunchRecord,
    PurchaseRecoLaunchRecord,
    PurchaseRecoPeriodRowRecord,
    RecoLaunchRecord,
)
from Application.business_rules.download_rules import sort_period_tokens
from Application.path_layout import imports_dir
from Application.processing.ingestion.discovery import scan_fy_downloads
from Application.processing.ingestion.periods import get_fy_periods
from Application.processing.reco.common.algo_config import normalize_books_reco_algo_config
from Application.processing.reco.common.source_resolution import build_books_reco_period_rows


def build_purchase_reco_algo_config(raw: Dict[str, Any]) -> Dict[str, Any]:
    from Application.processing.reco.purchase_2b.config import normalize_purchase_reco_algo_config

    algo_config = normalize_purchase_reco_algo_config(dict(raw or {}))
    if algo_config["pass2_exact_score"] < algo_config["pass2_strong_score"]:
        raise ValueError("Exact 2nd-pass score must be greater than or equal to strong score.")
    if algo_config["pass2_strong_score"] < algo_config["pass2_probable_score"]:
        raise ValueError("Strong 2nd-pass score must be greater than or equal to probable score.")
    if algo_config["name_similarity_high_percent"] < algo_config["name_similarity_low_percent"]:
        raise ValueError("High supplier-name similarity must be greater than or equal to low similarity.")
    return algo_config


def build_books_reco_algo_config(raw: Dict[str, Any]) -> Dict[str, Any]:
    algo_config = normalize_books_reco_algo_config(dict(raw or {}))
    if algo_config["exact_score"] < algo_config["strong_score"]:
        raise ValueError("Exact score must be greater than or equal to strong score.")
    if algo_config["strong_score"] < algo_config["probable_score"]:
        raise ValueError("Strong score must be greater than or equal to probable score.")
    if algo_config["name_sim_high"] < algo_config["name_sim_low"]:
        raise ValueError("High supplier-name similarity must be greater than or equal to low similarity.")
    return algo_config


def build_conso_launch_record(
    *,
    gstin_folder: str,
    periods: Iterable[str],
    plan: Dict[str, bool],
    username: str,
    password: str,
) -> ConsoLaunchRecord:
    folder = str(gstin_folder or "").strip()
    if not folder:
        raise ValueError("Select a client GSTIN folder first")
    return ConsoLaunchRecord(
        gstin_folder=folder,
        periods=sort_period_tokens(periods),
        plan={str(key): bool(value) for key, value in dict(plan or {}).items()},
        username=str(username or "").strip(),
        password=str(password or "").strip(),
    )


def build_missing_download_runs(action: str, missing: Dict[str, List[str]]) -> List[MissingDownloadRunRecord]:
    missing_3b = sort_period_tokens(missing.get("GSTR3B SysGen PDF") or [])
    missing_2b = sort_period_tokens(missing.get("GSTR2B JSON") or [])
    missing_gstr1 = sort_period_tokens(missing.get("GSTR1 ZIP") or [])
    missing_3b_json = sort_period_tokens(missing.get("GSTR3B JSON") or [])
    missing_gstr1_pdf = sort_period_tokens(missing.get("GSTR1 PDF") or [])
    missing_3b_pdf = sort_period_tokens(missing.get("GSTR3B PDF") or [])

    action_key = str(action or "").strip().lower()
    if action_key == "download_3b_sysgen":
        return [MissingDownloadRunRecord(periods=missing_3b, browser_downloads=[("GSTR3B", "sysgen_pdf")])]
    if action_key == "download_2b":
        return [MissingDownloadRunRecord(periods=missing_2b, api_return_types=["GSTR2B"])]
    if action_key == "download_gstr1":
        return [MissingDownloadRunRecord(periods=missing_gstr1, api_return_types=["GSTR1"])]
    if action_key == "download_3b":
        return [MissingDownloadRunRecord(periods=missing_3b_json, api_return_types=["GSTR3B"])]
    if action_key == "download_gstr1_pdf":
        return [MissingDownloadRunRecord(periods=missing_gstr1_pdf, browser_downloads=[("GSTR1", "pdf")])]
    if action_key == "download_3b_pdf":
        return [MissingDownloadRunRecord(periods=missing_3b_pdf, browser_downloads=[("GSTR3B", "pdf")])]
    if action_key == "download_all":
        return [
            MissingDownloadRunRecord(periods=missing_3b, browser_downloads=[("GSTR3B", "sysgen_pdf")]),
            MissingDownloadRunRecord(periods=missing_2b, api_return_types=["GSTR2B"]),
            MissingDownloadRunRecord(periods=missing_gstr1, api_return_types=["GSTR1"]),
            MissingDownloadRunRecord(periods=missing_3b_json, api_return_types=["GSTR3B"]),
            MissingDownloadRunRecord(periods=missing_gstr1_pdf, browser_downloads=[("GSTR1", "pdf")]),
            MissingDownloadRunRecord(periods=missing_3b_pdf, browser_downloads=[("GSTR3B", "pdf")]),
        ]
    return []


def build_reco_launch_record(*, kind: str, gstin_folder: str, fy: str) -> RecoLaunchRecord:
    folder = str(gstin_folder or "").strip()
    fy_value = str(fy or "").strip()
    if not folder:
        raise ValueError("Client folder not found for selected client")
    if not fy_value:
        raise ValueError("No FY available for selected client")
    return RecoLaunchRecord(gstin_folder=folder, fy=fy_value, kind=str(kind or "").strip())


def build_purchase_reco_launch_record(
    *,
    gstin_folder: str,
    fy: str,
    periods: Sequence[str],
    purchase_file: str,
    tally_df: Any,
    algo_config: Dict[str, Any],
    party_name_source: str,
) -> PurchaseRecoLaunchRecord:
    folder = str(gstin_folder or "").strip()
    if not folder:
        raise ValueError("Client folder not found for selected client")
    fy_value = str(fy or "").strip()
    if not fy_value:
        raise ValueError("No FY available for selected client")
    normalized_periods = sort_period_tokens(periods)
    if not normalized_periods:
        raise ValueError("Please select at least one month")
    has_tally_rows = bool(tally_df is not None and not getattr(tally_df, "empty", True))
    purchase_file_value = str(purchase_file or "").strip()
    if not has_tally_rows and not purchase_file_value:
        raise ValueError("Please select purchase file or import Tally GSTR 2A")
    return PurchaseRecoLaunchRecord(
        gstin_folder=folder,
        fy=fy_value,
        periods=normalized_periods,
        purchase_file=purchase_file_value,
        has_tally_rows=has_tally_rows,
        algo_config=dict(algo_config or {}),
        party_name_source=str(party_name_source or "").strip() or "auto",
    )


def build_purchase_reco_period_rows(
    *,
    download_dir: Path,
    gstin_folder: str,
    fy_options: Sequence[str],
    default_fy: str,
) -> List[Dict[str, Any]]:
    return build_books_reco_period_rows_by_kind(
        download_dir=download_dir,
        gstin_folder=gstin_folder,
        fy_options=fy_options,
        reco_kind="purchase_vs_2b",
    )


def build_books_reco_period_rows_by_kind(
    *,
    download_dir: Path,
    gstin_folder: str,
    fy_options: Sequence[str],
    reco_kind: str,
) -> List[Dict[str, Any]]:
    status_key = "GSTR2B_json" if str(reco_kind or "").strip().lower() == "purchase_vs_2b" else "GSTR1_zip"
    rows = build_books_reco_period_rows(
        download_dir=download_dir,
        gstin_folder=gstin_folder,
        fy_options=list(fy_options),
        status_key=status_key,
        default_selected_period="",
    )
    return [
        asdict(
            PurchaseRecoPeriodRowRecord(
            period=str(row.get("period") or ""),
            label=str(row.get("label") or ""),
            status=str(row.get("status") or ""),
            selected=bool(row.get("selected")),
            selectable=bool(row.get("selectable", True)),
            )
        )
        for row in rows
    ]


def prepare_purchase_reco_source_dataframe(*, purchase_file: str, tally_df: Any, report_cb) -> Any:
    from Application.processing.reco.purchase_2b.purchaseprologue import (
        load_purchase_source_dataframe,
        prepare_purchase_prologue_dataframe,
    )

    has_tally_rows = bool(tally_df is not None and not getattr(tally_df, "empty", True))
    if has_tally_rows:
        report_cb("Purchase prologue: preparing imported rows...")
        return prepare_purchase_prologue_dataframe(tally_df)

    report_cb("Purchase prologue: reading purchase file...")
    return load_purchase_source_dataframe(Path(str(purchase_file)))


def build_purchase_reco_missing_period_plan(*, selected_periods: Sequence[str], period_has_2b: Dict[str, bool]) -> Dict[str, Any]:
    from Application.processing.reco.purchase_2b.missing_2b import build_missing_2b_download_plan

    return build_missing_2b_download_plan(
        selected_periods=sort_period_tokens(selected_periods),
        period_has_2b=dict(period_has_2b or {}),
    )


def load_tally_import_result(
    *,
    b2b_path: Path,
    b2b_sheet: str,
    cdn_path: Path | None,
    cdn_sheet: str | None,
    ignore_reverse_charge: bool,
) -> tuple[Any, list[str], str]:
    from Application.processing.reco.purchase_2b.tally_vouchers import load_tally_import

    return load_tally_import(
        b2b_path=b2b_path,
        b2b_sheet=b2b_sheet,
        cdn_path=cdn_path,
        cdn_sheet=cdn_sheet,
        ignore_reverse_charge=bool(ignore_reverse_charge),
    )


def export_purchase_template(*, download_dir: Path, gstin_folder: str) -> str:
    return export_books_reco_template(download_dir=download_dir, gstin_folder=gstin_folder, reco_kind="purchase_vs_2b")


def export_books_reco_template(*, download_dir: Path, gstin_folder: str, reco_kind: str, template_name: str = "") -> str:
    from Application.processing.reco.purchase_2b.shared import generate_purchase_register_template
    from Application.processing.reco.random_reco.template import generate_random_register_template
    from Application.processing.reco.sales_gstr1.template import generate_sales_register_template

    from Application.business_workflows.private_destinations import checked_destination
    target_dir = checked_destination(download_dir, imports_dir(download_dir, gstin_folder))
    target_dir.mkdir(parents=True, exist_ok=True)
    normalized_kind = str(reco_kind or "").strip().lower()
    if normalized_kind == "sales_vs_gstr1":
        base_name = "Sales_Register_Template"
        generator = generate_sales_register_template
    elif normalized_kind == "random_reco":
        generator = generate_random_register_template
        suffix = _sanitize_template_name(template_name) or "Template"
        base_name = f"Random_Reco_{suffix}"
    else:
        base_name = "Purchase_Register_Template"
        generator = generate_purchase_register_template

    candidate = target_dir / f"{base_name}.xlsx"
    if candidate.exists():
        for idx in range(1, 1000):
            numbered = target_dir / f"{base_name}_{idx:03d}.xlsx"
            if not numbered.exists():
                candidate = numbered
                break

    created = generator(checked_destination(download_dir, candidate))
    return str(created)


def _sanitize_template_name(value: str) -> str:
    cleaned = "".join(char if char.isalnum() else "_" for char in str(value or "").strip())
    return "_".join(part for part in cleaned.split("_") if part)[:40]


def build_portal_compare_launch_record(
    *,
    username: str,
    password: str,
    selected_folder: str,
) -> PortalCompareLaunchRecord:
    username_value = str(username or "").strip()
    password_value = str(password or "").strip()
    if not username_value or not password_value:
        raise ValueError("Please enter username and password")
    return PortalCompareLaunchRecord(
        username=username_value,
        password=password_value,
        selected_folder=str(selected_folder or "").strip(),
    )
