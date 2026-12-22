from __future__ import annotations

from pathlib import Path

from Application.business_records.refund_records import InvertedRefundLaunchRecord
from Application.business_rules.period_rules import month_name_to_number, periods_between


def build_inverted_refund_launch_record(
    *,
    download_dir: Path,
    gstin_folder: str,
    gstin: str,
    fy: str,
    from_month: str,
    to_month: str,
    higher_rate: float,
    lower_rate: float,
) -> InvertedRefundLaunchRecord:
    folder = str(gstin_folder or "").strip()
    gstin_value = str(gstin or "").strip()
    fy_value = str(fy or "").strip()
    if not folder or not fy_value:
        raise ValueError("Select valid GSTIN and FY")

    start_year = int(fy_value.split("-")[0])
    end_year = start_year + 1

    from_num = month_name_to_number(from_month)
    to_num = month_name_to_number(to_month)
    from_year = str(start_year if from_num >= 4 else end_year)
    to_year = str(start_year if to_num >= 4 else end_year)
    periods = tuple(periods_between(from_month, from_year, to_month, to_year))
    if not periods:
        raise ValueError("No periods selected")

    higher_rate_value = float(higher_rate)
    lower_rate_value = float(lower_rate)
    if higher_rate_value <= 0 or lower_rate_value <= 0:
        raise ValueError("Tax rates must be greater than zero")
    if higher_rate_value <= lower_rate_value:
        raise ValueError("Higher rate must be greater than lower rate")

    return InvertedRefundLaunchRecord(
        download_dir=str(download_dir),
        gstin_folder=folder,
        gstin=gstin_value,
        fy=fy_value,
        periods=periods,
        higher_rate=higher_rate_value,
        lower_rate=lower_rate_value,
    )
