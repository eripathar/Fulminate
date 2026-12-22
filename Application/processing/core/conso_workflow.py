from __future__ import annotations

import subprocess
from dataclasses import dataclass
from Application.processing.source_files.read_files import raw_file_run
from pathlib import Path
from typing import Callable, Dict, List, Optional, Tuple, cast

from loguru import logger


@dataclass
class ConsoPlan:
    selected_return_types: List[str]
    export_return_types: List[str]
    validate_gstr1: bool
    validate_gstr2b: bool
    validate_gstr3b: bool


def build_conso_plan(
    *,
    gstr1_selected: bool,
    gstr2b_selected: bool,
    gstr3b_selected: bool,
    validate_gstr1: bool,
    validate_gstr2b: bool,
    validate_gstr3b: bool,
) -> ConsoPlan:
    selected: List[str] = []
    if gstr1_selected:
        selected.append("GSTR1")
    if gstr2b_selected:
        selected.append("GSTR2B")
    if gstr3b_selected:
        selected.append("GSTR3B")

    if not selected:
        raise ValueError("Please select at least one return in Conso")

    if validate_gstr1 and "GSTR1" not in selected:
        raise ValueError("Select GSTR1 to use GSTR1 validation")
    if validate_gstr2b and "GSTR2B" not in selected:
        raise ValueError("Select GSTR2B to use GSTR2B validation")
    if validate_gstr3b and "GSTR3B" not in selected:
        raise ValueError("Select GSTR3B to use GSTR3B validation")

    export_types = list(selected)
    if validate_gstr2b and "GSTR2B" in export_types:
        export_types.remove("GSTR2B")

    return ConsoPlan(
        selected_return_types=selected,
        export_return_types=export_types,
        validate_gstr1=bool(validate_gstr1),
        validate_gstr2b=bool(validate_gstr2b),
        validate_gstr3b=bool(validate_gstr3b),
    )


def _report_2b_conso_validation(result: dict, log_cb: Callable[[str], None], report_cb: Callable[[str], None]) -> None:
    if not result:
        return
    summary = f"2B vs 3B validation: matched {result['matched_count']}/{result['total_count']} validated periods"
    report_cb(summary)
    log_cb(summary)
    if result["mismatch_periods"]:
        log_cb(f"Mismatch periods: {', '.join(result['mismatch_periods'])}")
    if result["not_validated_periods"]:
        report_cb(f"Not validated: {', '.join(result['not_validated_periods'])}")
    if result.get("review_periods"):
        report_cb(f"Amendments need review: {', '.join(result['review_periods'])}")


def _find_missing_validation_periods(
    *,
    download_dir: Path,
    gstin_folder: str,
    periods: List[str],
    source_mode: str,
    sysgen_records=None,
) -> Dict[str, List[str]]:
    """Find missing 2B JSON and 3B SysGen PDF for selected periods."""
    from Application.processing.exporters.returns.shared import find_gstr2b_json_sets
    from Application.processing.conso.sysgen_preflight import preflight_sysgen

    sorted_periods = list(periods)
    out: Dict[str, List[str]] = {}

    # 3B validation source is always filesystem SysGen PDF.
    files_3b_sysgen = (preflight_sysgen(download_dir, gstin_folder, sorted_periods)
                       if sysgen_records is None else sysgen_records)
    missing_3b = [p for p in sorted_periods if p not in files_3b_sysgen
                  or files_3b_sysgen[p].preparation_status == "identity_mismatch"]
    if missing_3b:
        out["GSTR3B SysGen PDF"] = missing_3b

    files_2b = find_gstr2b_json_sets(download_dir, gstin_folder, sorted_periods, complete_only=True)
    missing_2b = [p for p in sorted_periods if p not in files_2b]
    if missing_2b:
        out["GSTR2B JSON"] = missing_2b

    return out


def _find_missing_export_periods(
    *,
    download_dir: Path,
    gstin_folder: str,
    periods: List[str],
    return_types: List[str],
) -> Dict[str, List[str]]:
    """Find missing periods for selected conso export return types."""
    from Application.processing.exporters.returns.shared import find_gstr2b_json_sets, find_json_files

    sorted_periods = list(periods)
    normalized_types = [str(rt or "").strip().upper() for rt in return_types]
    out: Dict[str, List[str]] = {}

    label_by_type = {
        "GSTR1": "GSTR1 ZIP",
        "GSTR2B": "GSTR2B JSON",
        "GSTR3B": "GSTR3B JSON",
    }

    for rtype in normalized_types:
        if rtype not in label_by_type:
            continue
        if rtype == "GSTR2B":
            files = find_gstr2b_json_sets(download_dir, gstin_folder, sorted_periods, complete_only=True)
            missing = [p for p in sorted_periods if p not in files]
        else:
            files = find_json_files(download_dir, gstin_folder, sorted_periods, rtype)
            missing = [p for p in sorted_periods if p not in files]
        if missing:
            out[label_by_type[rtype]] = missing

    return out


@raw_file_run
def run_conso_workflow(
    *,
    download_dir: Path,
    gstin_folder: str,
    periods: List[str],
    plan: ConsoPlan,
    report_cb: Callable[[str], None,
    ],
    info_cb: Callable[[str, str], None],
    error_cb: Callable[[str, str], None],
    missing_action_cb: Callable[[Dict[str, List[str]], Callable[[], Dict[str, List[str]]]], str],
    download_missing_cb: Optional[Callable[[str, Dict[str, List[str]]], bool]],
    get_gstr2b_source_mode: Callable[[], str],
    log_cb: Callable[[str], None],
) -> None:
    from Application.processing.exporters.returns.returns_export import export_returns
    from Application.processing.conso.gstr1 import export_gstr1_conso
    from Application.processing.conso.gstr2b import MissingTwoBDataError, export_gstr2b_conso

    try:
        opened_dir: Optional[Path] = None

        if plan.validate_gstr3b:
            report_cb("GSTR3B PDF validation is a placeholder for now. Export continues.")

        if plan.export_return_types:
            missing_export = _find_missing_export_periods(
                download_dir=download_dir,
                gstin_folder=gstin_folder,
                periods=periods,
                return_types=plan.export_return_types,
            )
            if missing_export:
                action = str(
                    missing_action_cb(
                        missing_export,
                        lambda: _find_missing_export_periods(
                            download_dir=download_dir,
                            gstin_folder=gstin_folder,
                            periods=periods,
                            return_types=plan.export_return_types,
                        ),
                    )
                    or "cancel"
                ).strip().lower()
                if action in {"", "cancel"}:
                    report_cb("Conso export cancelled")
                    return
                if action != "proceed":
                    if not download_missing_cb:
                        report_cb("Missing-period download callback unavailable; proceeding with available data")
                    else:
                        report_cb("Starting missing return download...")
                        ok = bool(download_missing_cb(action, missing_export))
                        if not ok:
                            report_cb("Missing return download cancelled/failed")
                            return
                        report_cb("Missing return download finished; continuing export")

            standard_export_types = [
                rt for rt in plan.export_return_types
                if not (plan.validate_gstr1 and str(rt).upper() == "GSTR1")
            ]

            if standard_export_types:
                failed_periods: Dict[str, List[str]] = {}
                export_result = export_returns(
                    base_dir=download_dir,
                    gstin_folder=gstin_folder,
                    periods=periods,
                    return_types=standard_export_types,
                    progress_callback=report_cb,
                    return_sources=True,
                    failed_periods=failed_periods,
                )
                created_files, sources = cast(Tuple[List[Path], Dict[str, str]], export_result)
                if created_files:
                    opened_dir = created_files[0].parent
                    names = ", ".join(p.name for p in created_files)
                    source_desc = ", ".join(f"{rt}={sources.get(rt, '-')}" for rt in standard_export_types)
                    failures = "; ".join(f"{rt}: {', '.join(sorted(set(items)))}" for rt, items in failed_periods.items() if items)
                    status = f"partial; failed periods: {failures}" if failures else "complete"
                    report_cb(f"Conso export {status}: {names} | Source: {source_desc}")
                    log_cb(f"Conso export {status}: {names}")
                else:
                    failures = "; ".join(f"{rt}: {', '.join(sorted(set(items)))}" for rt, items in failed_periods.items() if items)
                    report_cb(f"Conso export: no data found; failed periods: {failures}" if failures else "Conso export: no data found")

            if plan.validate_gstr1:
                failed_periods = {}
                result = export_gstr1_conso(
                    base_dir=download_dir,
                    gstin_folder=gstin_folder,
                    periods=periods,
                    progress_callback=report_cb,
                    return_source=True,
                    failed_periods=failed_periods,
                )
                created_file, source_desc, validation_summary = cast(
                    Tuple[Optional[Path], str, object],
                    result,
                )
                if created_file:
                    opened_dir = opened_dir or created_file.parent
                    failures = sorted(set(failed_periods.get("GSTR1", [])))
                    status = f"partial; failed periods: {', '.join(failures)}" if failures else "complete"
                    report_cb(f"GSTR1 validation conso {status}: {created_file.name} | Source: {source_desc}")
                    log_cb(f"GSTR1 validation conso {status}: {created_file.name}")
                else:
                    report_cb("GSTR1 validation conso: no data found")
                    validation_summary = None

                if validation_summary is not None and getattr(validation_summary, "has_errors", False):
                    msg = "GSTR1 validation completed with errors."
                    report_cb(msg)
                    error_cb("GSTR1 Validation", msg)
                elif validation_summary is not None and getattr(validation_summary, "has_mismatches", False):
                    msg = "GSTR1 validation completed with mismatches."
                    report_cb(msg)
                    error_cb("GSTR1 Validation", msg)
                elif validation_summary is not None and not failed_periods.get("GSTR1"):
                    msg = "GSTR1 validation success: PDF totals match ZIP totals."
                    report_cb(msg)
                    info_cb("GSTR1 Validation", msg)

        if plan.validate_gstr2b:
            from Application.processing.conso.sysgen_preflight import preflight_sysgen

            source_mode = get_gstr2b_source_mode()
            sysgen_records = preflight_sysgen(download_dir, gstin_folder, periods, report_cb)

            missing = _find_missing_validation_periods(
                download_dir=download_dir,
                gstin_folder=gstin_folder,
                periods=periods,
                source_mode=source_mode,
                sysgen_records=sysgen_records,
            )

            allow_missing_periods = False
            if missing:
                action = str(
                    missing_action_cb(
                        missing,
                        lambda: _find_missing_validation_periods(
                            download_dir=download_dir,
                            gstin_folder=gstin_folder,
                            periods=periods,
                            source_mode=source_mode,
                        ),
                    )
                    or "cancel"
                ).strip().lower()
                if action in {"", "cancel"}:
                    report_cb("Conso validation cancelled")
                    return

                if action != "proceed":
                    if not download_missing_cb:
                        report_cb("Missing-period download callback unavailable; proceeding with available data")
                    else:
                        report_cb("Starting missing return download...")
                        ok = bool(download_missing_cb(action, missing))
                        if not ok:
                            report_cb("Missing return download cancelled/failed")
                            return
                        report_cb("Missing return download finished; continuing validation")
                        downloaded_sysgen = (missing.get("GSTR3B SysGen PDF", [])
                                             if action in {"download_3b_sysgen", "download_all"} else [])
                        if downloaded_sysgen:
                            for period in downloaded_sysgen:
                                sysgen_records.pop(period, None)
                            sysgen_records.update(preflight_sysgen(download_dir, gstin_folder, downloaded_sysgen, report_cb))

                # User chose to continue even if some periods remain unavailable.
                allow_missing_periods = True

            validation_result = {}
            try:
                result = export_gstr2b_conso(
                    base_dir=download_dir,
                    gstin_folder=gstin_folder,
                    periods=periods,
                    progress_callback=report_cb,
                    source_mode=source_mode,
                    allow_missing_periods=allow_missing_periods,
                    return_source=True,
                    validation_result=validation_result,
                    sysgen_records=sysgen_records,
                )
            except MissingTwoBDataError as missing_exc:
                action = str(
                    missing_action_cb(
                        {"GSTR2B JSON": list(missing_exc.missing_periods)},
                        lambda: _find_missing_validation_periods(
                            download_dir=download_dir,
                            gstin_folder=gstin_folder,
                            periods=periods,
                            source_mode=source_mode,
                            sysgen_records=sysgen_records,
                        ),
                    )
                    or "cancel"
                ).strip().lower()
                if action in {"", "cancel"}:
                    return
                result = export_gstr2b_conso(
                    base_dir=download_dir,
                    gstin_folder=gstin_folder,
                    periods=periods,
                    progress_callback=report_cb,
                    source_mode=source_mode,
                    allow_missing_periods=True,
                    return_source=True,
                    validation_result=validation_result,
                    sysgen_records=sysgen_records,
                )

            created_file, source_desc = cast(Tuple[Optional[Path], str], result)
            if created_file:
                opened_dir = opened_dir or created_file.parent
                report_cb(f"GSTR2B validation conso complete: {created_file.name} | Source: {source_desc}")
                _report_2b_conso_validation(validation_result, log_cb=log_cb, report_cb=report_cb)
            else:
                report_cb("GSTR2B validation conso: no data found")

        if opened_dir:
            try:
                subprocess.Popen(["explorer", str(opened_dir)])
            except Exception:
                pass

    except Exception as exc:
        logger.exception("Conso workflow failed")
        error_cb("Conso Error", str(exc))
