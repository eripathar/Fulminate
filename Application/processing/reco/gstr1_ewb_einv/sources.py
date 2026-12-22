"""Source loading orchestration for GSTR-1, EWB, and E-Invoice reconciliation."""

from __future__ import annotations

from pathlib import Path
from typing import Callable, List, Optional, Union

from .einv_loader import load_einv
from .ewb_loader import load_ewb
from .gstr1_loader import load_gstr1
from .models import LoadedData


def load_all(
    *,
    g1_source: Union[Path, str, bytes, List[dict]],
    ewb_source: Union[Path, str, None] = None,
    einv_source: Union[Path, str, None] = None,
    periods: Optional[List[str]] = None,
    include_cancelled_einv: bool = True,
    progress_callback: Optional[Callable[[str], None]] = None,
) -> LoadedData:
    def report(message: str) -> None:
        if progress_callback:
            progress_callback(message)

    report("Loading GSTR-1...")
    g1_rows = load_gstr1(g1_source, periods=periods, progress_callback=progress_callback)
    if isinstance(g1_source, (bytes, bytearray)):
        g1_source_description = "bytes"
    elif isinstance(g1_source, (list, tuple)):
        g1_source_description = "pre-loaded"
    else:
        g1_source_description = str(Path(g1_source).name)

    if ewb_source is None:
        ewb_rows = []
        ewb_source_description = "not provided"
        report("EWB: source not provided - EWB rows will be empty.")
    else:
        report("Loading EWB...")
        ewb_rows = load_ewb(ewb_source, progress_callback=progress_callback)
        ewb_source_description = f"{len(ewb_source)} validated files" if isinstance(ewb_source, tuple) else str(Path(ewb_source).name)

    if einv_source is None:
        einv_rows = []
        einv_source_description = "not provided"
        report("E-Invoice: source not provided - E-Invoice rows will be empty.")
    else:
        report("Loading E-Invoice...")
        einv_rows = load_einv(
            einv_source,
            include_cancelled=include_cancelled_einv,
            progress_callback=progress_callback,
        )
        einv_source_description = f"{len(einv_source)} validated files" if isinstance(einv_source, tuple) else str(Path(einv_source).name)

    report(f"Load complete | G1={len(g1_rows)} | EWB={len(ewb_rows)} | EInv={len(einv_rows)}")
    return LoadedData(
        g1_rows=g1_rows,
        ewb_rows=ewb_rows,
        einv_rows=einv_rows,
        g1_source=g1_source_description,
        ewb_source=ewb_source_description,
        einv_source=einv_source_description,
    )


__all__ = ["LoadedData", "load_all", "load_gstr1", "load_ewb", "load_einv"]
