"""Private discovery and output-path helpers for PDF merge workflows."""

from __future__ import annotations

import re
from pathlib import Path
from typing import Sequence

from Application.business_rules.period_rules import period_to_fy, sort_periods_fiscal
from Application.path_layout import raw_return_type_dir
from Application.processing.ingestion.periods import extract_period_from_name


SUPPORTED_PDF_MERGES = {
    ("GSTR1", "pdf"): dict(folder_names=("GSTR1",), filename_prefix="GSTR1", payload_label="GSTR1 Pdf", return_label="GSTR-1 PDF", browser_download=("GSTR1", "pdf")),
    ("GSTR3B", "pdf"): dict(folder_names=("GSTR3B",), filename_prefix="GSTR3B", payload_label="GSTR3B Pdf", return_label="GSTR-3B PDF", browser_download=("GSTR3B", "pdf")),
    ("GSTR3B", "sysgen_pdf"): dict(folder_names=("GSTR3B",), filename_prefix="GSTR3B_sysgen", payload_label="GSTR3B Sysgen Pdf", return_label="GSTR-3B Sysgen PDF", browser_download=("GSTR3B", "sysgen_pdf")),
    ("GSTR2X", "pdf"): dict(folder_names=("TDS_and_TCS", "GSTR2X"), filename_prefix="TDS_TCS", payload_label="TDS and TCS Pdf", return_label="TDS and TCS PDF", browser_download=("GSTR2X", "pdf")),
}


def merge_config(return_type: str, format_type: str) -> dict[str, object]:
    key = (str(return_type or "").strip().upper(), str(format_type or "").strip().lower())
    config = SUPPORTED_PDF_MERGES.get(key)
    if not config:
        supported = ", ".join(f"{rt}:{fmt}" for rt, fmt in sorted(SUPPORTED_PDF_MERGES))
        raise ValueError(f"Unsupported PDF merge target {key[0]}:{key[1]}. Supported: {supported}")
    return config


def normalize_periods(periods: Sequence[str]) -> list[str]:
    cleaned = [str(period or "").strip() for period in periods if str(period or "").strip()]
    invalid = [period for period in cleaned if len(period) != 6 or not period.isdigit()]
    if invalid:
        raise ValueError(f"PDF merge periods must be MMYYYY tokens only: {', '.join(invalid)}")
    return sort_periods_fiscal(cleaned)


def find_latest_pdf_files(
    *,
    base_dir: Path,
    gstin_folder: str,
    periods: Sequence[str],
    return_type: str,
    format_type: str,
) -> dict[str, Path]:
    needed = set(periods)
    found: dict[str, Path] = {}
    config = merge_config(return_type, format_type)

    for fy in sorted({period_to_fy(period) for period in periods}):
        for folder_name in config["folder_names"]:
            folder = raw_return_type_dir(base_dir, gstin_folder, fy, str(folder_name))
            if not folder.exists():
                continue
            for candidate in folder.iterdir():
                if not _is_eligible_source_pdf(candidate, return_type, format_type):
                    continue
                period = extract_period_from_name(candidate.name)
                if not period or period not in needed:
                    continue
                current = found.get(period)
                if current is None or candidate.stat().st_mtime > current.stat().st_mtime:
                    found[period] = candidate
    return found


def merge_output_path(
    *,
    output_dir: Path,
    periods: Sequence[str],
    return_type: str,
    format_type: str,
    overwrite: bool,
) -> Path:
    config = merge_config(return_type, format_type)
    filename = f"{config['filename_prefix']}_merged_{periods[0]}_to_{periods[-1]}.pdf"
    return _numbered_output_path(Path(output_dir) / filename, overwrite=overwrite)


def combined_output_path(output_dir: Path, periods: Sequence[str], *, overwrite: bool) -> Path:
    filename = f"Combined_merged_{periods[0]}_to_{periods[-1]}.pdf"
    return _numbered_output_path(Path(output_dir) / filename, overwrite=overwrite)


def combined_return_priority(return_type: str, format_type: str) -> int:
    if return_type == "GSTR1":
        return 0
    if return_type == "GSTR3B" and format_type == "pdf":
        return 1
    if return_type == "GSTR2X":
        return 2
    return 9


def _is_eligible_source_pdf(path: Path, return_type: str, format_type: str) -> bool:
    if not path.is_file() or path.suffix.lower() != ".pdf":
        return False
    if any(part.startswith(".staging_") for part in path.parts):
        return False
    if "_merged_" in path.name.lower():
        return False
    if not _matches_format(path, return_type, format_type):
        return False
    return _is_readable_pdf(path)


def _matches_format(path: Path, return_type: str, format_type: str) -> bool:
    if return_type != "GSTR3B":
        return True
    is_sysgen = _is_sysgen_pdf_name(path.name)
    return is_sysgen if format_type == "sysgen_pdf" else not is_sysgen


def _is_sysgen_pdf_name(name: str) -> bool:
    hint = re.sub(r"[^a-z0-9]", "", str(name or "").lower())
    return any(token in hint for token in ("systemgenerated", "sysgen"))


def _is_readable_pdf(path: Path) -> bool:
    from pypdf import PdfReader

    try:
        reader = PdfReader(str(path), strict=False)
        return len(reader.pages) > 0
    except Exception:
        return False


def _numbered_output_path(output_path: Path, *, overwrite: bool) -> Path:
    if overwrite or not output_path.exists():
        return output_path
    for sequence in range(1, 1000):
        candidate = output_path.with_name(f"{output_path.stem}_{sequence:03d}{output_path.suffix}")
        if not candidate.exists():
            return candidate
    raise RuntimeError(f"Could not allocate a numbered output filename for {output_path.name}")
