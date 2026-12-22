from __future__ import annotations

from dataclasses import dataclass, field
from decimal import Decimal, InvalidOperation
from pathlib import Path
import shutil
import tempfile
from typing import Callable

from Application.processing.conso.gstr2b import MissingTwoBDataError, collect_gstr2b_conso_rows
from Application.processing.core import RecoRequest
from Application.path_layout import raw_return_type_dir
from Application.processing.ingestion.gstr2b_files import (
    combine_gstr2b_json_set, describe_gstr2b_json_set, inspect_gstr2b_json_file,
)
from Application.processing.ingestion.periods import period_to_fy
from Application.processing.reco.missing_periods import MissingPeriodDownloadPlan, build_missing_period_download_plan
from Application.processing.reco.purchase_2b.two_b_validation import validate_purchase_two_b


@dataclass(frozen=True)
class TwoBSourceResolution:
    rows: list[dict[str, object]]
    source_description: str
    diagnostics: list[dict[str, object]] = field(default_factory=list)
    missing_period_plan: MissingPeriodDownloadPlan | None = None
    confirmed_nil: bool = False


def resolve_request_two_b_source(
    request: RecoRequest,
    periods: list[str],
    *,
    allow_missing_periods: bool,
    supplied_only: bool,
    progress_callback: Callable[[str], None] | None = None,
) -> TwoBSourceResolution:
    return resolve_two_b_source(
        base_dir=request.base_dir, gstin_folder=request.gstin_folder, periods=periods,
        source_mode=request.execution_mode.value, source_paths=list(request.gstr2b_paths),
        allow_missing_periods=allow_missing_periods, supplied_only=supplied_only,
        preserve_document_identity=True,
        progress_callback=progress_callback,
    )


def normalize_source_mode(source_mode: str) -> str:
    value = str(source_mode or "auto").strip().lower()
    if value in {"auto", "ask"}:
        return "ask"
    if value in {"db", "duckdb", "database"}:
        return "filesystem"
    if value in {"filesystem", "json", "fs"}:
        return "filesystem"
    return "ask"


def resolve_two_b_source(
    *,
    base_dir: Path,
    gstin_folder: str,
    periods: list[str],
    progress_callback: Callable[[str], None] | None = None,
    source_mode: str = "auto",
    allow_missing_periods: bool = False,
    source_paths: list[Path] | None = None,
    supplied_only: bool = False,
    preserve_document_identity: bool = False,
) -> TwoBSourceResolution:
    override_paths = [Path(path).resolve() for path in source_paths or []]
    if supplied_only:
        entries = [inspect_gstr2b_json_file(path) for path in override_paths]
        return resolve_supplied_two_b(
            entries, periods, allow_missing_periods=allow_missing_periods, progress_callback=progress_callback,
            preserve_document_identity=preserve_document_identity,
        )
    if override_paths:
        return _resolve_two_b_with_overrides(
            base_dir=base_dir,
            gstin_folder=gstin_folder,
            periods=periods,
            progress_callback=progress_callback,
            source_mode=source_mode,
            allow_missing_periods=allow_missing_periods,
            source_paths=override_paths,
            preserve_document_identity=preserve_document_identity,
        )
    normalized_mode = normalize_source_mode(source_mode)
    try:
        rows, source_desc, diagnostics = collect_gstr2b_conso_rows(
            base_dir=Path(base_dir),
            gstin_folder=gstin_folder,
            periods=list(periods),
            progress_callback=progress_callback,
            source_mode=normalized_mode,
            allow_missing_periods=False,
            return_source=True,
            return_diagnostics=True,
            validate_selected=validate_purchase_two_b,
            preserve_document_identity=preserve_document_identity,
        )
        return TwoBSourceResolution(
            rows=list(rows), source_description=str(source_desc or normalized_mode), diagnostics=list(diagnostics or []),
            confirmed_nil=_check_saved_empty_returns(base_dir, gstin_folder, periods, rows) and not any(
                item.get("severity") == "error" for item in diagnostics
            ),
        )
    except MissingTwoBDataError as exc:
        missing_period_plan = build_missing_period_download_plan(
            selected_periods=periods,
            period_has_source={period: period not in exc.missing_periods for period in periods},
            payload_label="GSTR2B JSON",
            return_label="GSTR2B",
        )
        if not allow_missing_periods:
            return TwoBSourceResolution(
                rows=[],
                source_description=normalized_mode,
                missing_period_plan=missing_period_plan,
            )
        rows, source_desc, diagnostics = collect_gstr2b_conso_rows(
            base_dir=Path(base_dir),
            gstin_folder=gstin_folder,
            periods=list(periods),
            progress_callback=progress_callback,
            source_mode=normalized_mode,
            allow_missing_periods=True,
            return_source=True,
            return_diagnostics=True,
            validate_selected=validate_purchase_two_b,
            preserve_document_identity=preserve_document_identity,
        )
        _check_saved_empty_returns(base_dir, gstin_folder, periods, rows)
        return TwoBSourceResolution(
            rows=list(rows),
            source_description=str(source_desc or normalized_mode),
            diagnostics=list(diagnostics or []),
            missing_period_plan=missing_period_plan,
        )


def _is_nil_return(entry: dict) -> bool:
    from Application.processing.parsers.gstr2bjson import GSTR2B_SECTIONS

    data = entry["data"]
    sections = data.get("docdata", {})
    empty = (
        entry["classification"] == "full" and not entry["is_split_name"]
        and str(data.get("totfiles", 1)) == "1"
        and isinstance(sections, dict)
        and (any(key.lower() in GSTR2B_SECTIONS for key in sections) or bool(data.get("docRejdata")))
        and not any(sections.values())
    )
    if empty and _has_nonzero_summary(data.get("itcsumm")):
        raise ValueError("The ITC summary shows amounts but the document details are empty. Supply a complete GSTR-2B return.")
    return empty


def _has_nonzero_summary(node: object) -> bool:
    if isinstance(node, list):
        return any(_has_nonzero_summary(item) for item in node)
    if not isinstance(node, dict):
        return False
    for key, value in node.items():
        if key.lower() in {"txval", "igst", "cgst", "sgst", "cess", "iamt", "camt", "samt", "csamt"} and value not in ("", None):
            try:
                if Decimal(str(value).replace(",", "")) != 0:
                    return True
            except InvalidOperation:
                return True
        elif _has_nonzero_summary(value):
            return True
    return False


def _check_saved_empty_returns(base_dir: Path, gstin_folder: str, periods: list[str], rows: list[dict]) -> bool:
    from Application.processing.exporters.returns.shared import find_gstr2b_json_sets

    with_rows = {row.get("Period") for row in rows}
    empty_periods = [period for period in periods if period not in with_rows]
    if not empty_periods:
        return False
    sets = find_gstr2b_json_sets(Path(base_dir), gstin_folder, empty_periods, complete_only=True)
    nil_periods = 0
    for paths in sets.values():
        if len(paths) != 1:
            continue
        try:
            entry = inspect_gstr2b_json_file(paths[0])
        except (OSError, ValueError):
            continue
        if _is_nil_return(entry):
            nil_periods += 1
    return bool(periods) and nil_periods == len(periods)


def resolve_supplied_two_b(
    entries: list[dict], periods: list[str], *, allow_missing_periods: bool,
    progress_callback: Callable[[str], None] | None = None,
    preserve_document_identity: bool = False,
) -> TwoBSourceResolution:
    from Application.processing.exporters.returns.gstr2b_rows import (
        _apply_amendment_logic_to_rows, flatten_gstr2b_conso_rows_with_diagnostics,
    )

    grouped = {}
    for entry in entries:
        if not entry.get("period"):
            raise ValueError("Could not identify the period of a supplied GSTR-2B file.")
        if entry["period"] in periods:
            validate_purchase_two_b(entry["payload"], period=entry["period"], source=entry["filename"])
        grouped.setdefault(entry["period"], []).append(entry)

    rows, diagnostics, missing = [], [], []
    nil_periods = 0
    for period in periods:
        entries = grouped.get(period, [])
        description = describe_gstr2b_json_set(entries, expected_period=period)
        if not description["complete"]:
            missing.append(period)
            continue
        if description["reason"] == "full_single_file" and len(entries) != 1:
            raise ValueError(f"Supply one complete GSTR-2B return set for {period}.")
        if len(entries) == 1 and _is_nil_return(entries[0]):
            nil_periods += 1
        payload = combine_gstr2b_json_set(entries, expected_period=period)
        flattened = flatten_gstr2b_conso_rows_with_diagnostics(payload, period, preserve_document_identity=preserve_document_identity)
        rows.extend(flattened.rows)
        diagnostics.extend(item.__dict__ for item in flattened.diagnostics)
        if progress_callback:
            progress_callback(f"Read supplied GSTR-2B rows for {period}.")

    missing_plan = build_missing_period_download_plan(
        selected_periods=periods,
        period_has_source={period: period not in missing for period in periods},
        payload_label="GSTR2B JSON",
        return_label="GSTR2B",
    ) if missing else None
    return TwoBSourceResolution(
        rows=_apply_amendment_logic_to_rows(rows) if allow_missing_periods or not missing else [],
        source_description="supplied GSTR-2B files",
        diagnostics=diagnostics,
        missing_period_plan=missing_plan,
        confirmed_nil=bool(periods) and nil_periods == len(periods),
    )


def _resolve_two_b_with_overrides(
    *,
    base_dir: Path,
    gstin_folder: str,
    periods: list[str],
    progress_callback: Callable[[str], None] | None,
    source_mode: str,
    allow_missing_periods: bool,
    source_paths: list[Path],
    preserve_document_identity: bool,
) -> TwoBSourceResolution:
    grouped: dict[str, list[tuple[Path, dict]]] = {}
    for path in source_paths:
        if not path.is_file():
            raise ValueError(f"Temporary GSTR-2B source is no longer available: {path.name}")
        info = inspect_gstr2b_json_file(path)
        period = str(info.get("period") or "").strip()
        if period in periods:
            validate_purchase_two_b(info["payload"], period=period, source=path.name)
            grouped.setdefault(period, []).append((path, info))

    override_periods = [period for period in periods if period in grouped]
    remaining_periods = [period for period in periods if period not in grouped]
    rows: list[dict[str, object]] = []
    diagnostics: list[dict[str, object]] = []
    missing: list[str] = []
    confirmed_nil = bool(periods)

    if override_periods:
        with tempfile.TemporaryDirectory(prefix="fulminate-gstr2b-overlay-") as raw_overlay:
            overlay = Path(raw_overlay)
            for period in override_periods:
                destination_dir = raw_return_type_dir(
                    overlay,
                    gstin_folder,
                    period_to_fy(period),
                    "GSTR2B",
                )
                destination_dir.mkdir(parents=True, exist_ok=True)
                for index, (source, info) in enumerate(grouped[period], start=1):
                    is_split = bool(info.get("is_split_name"))
                    name = source.name if is_split or period in source.name else f"{period}_GSTR2B_override_{index:03d}.json"
                    shutil.copy2(source, destination_dir / name)
            try:
                override_rows, _, override_diagnostics = collect_gstr2b_conso_rows(
                    base_dir=overlay,
                    gstin_folder=gstin_folder,
                    periods=override_periods,
                    progress_callback=progress_callback,
                    source_mode="filesystem",
                    allow_missing_periods=False,
                    return_source=True,
                    return_diagnostics=True,
                    preserve_document_identity=preserve_document_identity,
                )
                rows.extend(override_rows)
                diagnostics.extend(override_diagnostics or [])
                confirmed_nil = _check_saved_empty_returns(
                    overlay, gstin_folder, override_periods, override_rows,
                ) and not any(item.get("severity") == "error" for item in override_diagnostics)
            except MissingTwoBDataError as exc:
                missing.extend(exc.missing_periods)

    if remaining_periods:
        normal = resolve_two_b_source(
            base_dir=base_dir,
            gstin_folder=gstin_folder,
            periods=remaining_periods,
            progress_callback=progress_callback,
            source_mode=source_mode,
            allow_missing_periods=allow_missing_periods,
            preserve_document_identity=preserve_document_identity,
        )
        rows.extend(normal.rows)
        diagnostics.extend(normal.diagnostics or [])
        confirmed_nil = confirmed_nil and normal.confirmed_nil
        if normal.missing_period_plan:
            missing.extend(normal.missing_period_plan.missing_periods)

    missing_plan = build_missing_period_download_plan(
        selected_periods=periods,
        period_has_source={period: period not in set(missing) for period in periods},
        payload_label="GSTR2B JSON",
        return_label="GSTR2B",
    ) if missing else None
    source_description = "temporary override + existing downloads"
    if missing_plan and not allow_missing_periods:
        rows = []
    return TwoBSourceResolution(
        rows=rows, source_description=source_description, diagnostics=diagnostics,
        missing_period_plan=missing_plan, confirmed_nil=confirmed_nil and not missing_plan,
    )


def serialize_missing_period_plan(plan: MissingPeriodDownloadPlan | None) -> dict[str, object]:
    if plan is None:
        return {}
    return {
        "periods": list(plan.missing_periods),
        "labels": str(plan.labels or ""),
        "payload": {str(key): [str(value) for value in values] for key, values in dict(plan.payload).items()},
        "return_label": str(plan.return_label or ""),
    }


__all__ = [
    "TwoBSourceResolution",
    "normalize_source_mode",
    "resolve_two_b_source",
    "serialize_missing_period_plan",
]
