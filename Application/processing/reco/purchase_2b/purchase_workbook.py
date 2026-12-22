"""Purchase reco workbook entrypoints."""

from __future__ import annotations

from collections.abc import Sequence
from pathlib import Path
from typing import Callable

from Application.path_layout import recos_dir
from Application.processing.clients.folders import extract_gstin_from_folder
from Application.processing.clients.identity import ClientIdentity, resolve_client_identity
from Application.processing.exporters.returns.shared import filename_fy_tag
from Application.processing.exporters.reco.purchase_2b.workbook import write_purchase_workbook_impl

from Application.processing.reco.common.output_paths import next_named_reco_output, reco_filename

from .prep_purchase import PurchaseRecoWorkbookPayload


def resolve_purchase_identity(base_dir: Path, gstin_folder: str, *, supplied_only: bool = False) -> ClientIdentity:
    gstin = extract_gstin_from_folder(gstin_folder)
    if supplied_only or not gstin:
        return ClientIdentity(gstin=gstin)
    return resolve_client_identity(base_dir, gstin_folder)


def suggested_purchase_filename(periods: Sequence[str]) -> str:
    return reco_filename("GSTR-2B Purchase Reco", filename_fy_tag(list(periods)))


def resolve_output_path(
    *, base_dir: Path, gstin_folder: str, periods: list[str], out_dir: Path | None = None,
    identity: ClientIdentity | None = None,
) -> Path:
    identity = identity or resolve_purchase_identity(base_dir, gstin_folder)
    effective_out_dir = Path(out_dir) if out_dir else recos_dir(base_dir, gstin_folder)
    return next_named_reco_output(effective_out_dir, "GSTR-2B Purchase Reco", filename_fy_tag(periods), identity.display_name)


def write_purchase_workbook(
    *,
    payload: PurchaseRecoWorkbookPayload,
    out_path: Path,
    progress_callback: Callable[[str], None] | None = None,
    stop_callback: Callable[[], bool] | None = None,
    export_metadata: dict | None = None,
    purchase_identity: ClientIdentity | None = None,
) -> Path:
    return write_purchase_workbook_impl(
        payload=payload,
        out_path=out_path,
        progress_callback=progress_callback,
        stop_callback=stop_callback,
        export_metadata=export_metadata,
        purchase_identity=purchase_identity,
    )
