from __future__ import annotations

import re
from datetime import date
from pathlib import Path

from Application.path_layout import recos_dir
from Application.processing.clients.identity import resolve_client_identity
from Application.processing.exporters.returns.shared import filename_fy_tag


def reco_filename(prefix: str, scope: str, business_name: str = "", *, date_tag: str | None = None, sequence: int = 1) -> str:
    name = re.sub(r'[<>:"/\\|?*\x00-\x1f]', " ", business_name)
    name = " ".join(name.split()).strip(" .")
    if len(name) > 45:
        short = name[:45]
        name = short.rsplit(" ", 1)[0] if " " in short and not name[45].isspace() else short
    stem = " - ".join(filter(None, (prefix, scope, name.rstrip(" ."))))
    suffix = f" ({sequence})" if sequence > 1 else ""
    return f"{stem}{suffix} - {date_tag or date.today().strftime('%d%m%Y')}.xlsx"


def next_named_reco_output(out_dir: Path, prefix: str, scope: str, business_name: str = "") -> Path:
    out_dir.mkdir(parents=True, exist_ok=True)
    date_tag = date.today().strftime("%d%m%Y")
    sequence = 1
    while True:
        candidate = out_dir / reco_filename(prefix, scope, business_name, date_tag=date_tag, sequence=sequence)
        if not candidate.exists():
            return candidate
        sequence += 1


def resolve_reco_output_path(
    *,
    base_dir: Path,
    gstin_folder: str,
    periods: list[str],
    prefix: str,
    out_dir: Path | None = None,
) -> Path:
    effective_out_dir = Path(out_dir) if out_dir else recos_dir(base_dir, gstin_folder)
    identity = resolve_client_identity(base_dir, gstin_folder)
    return next_named_reco_output(effective_out_dir, prefix, filename_fy_tag(periods), identity.display_name)
