"""GST PDF watermark cleaning with a small per-file cache."""

from __future__ import annotations

from importlib.metadata import version
from io import BytesIO
import re
from pathlib import Path
from typing import Any

from .sysgen_cache import cache_paths, get_cleaned, read_cleaned


_CM_PAT = re.compile(
    rb"(-?[\d.]+)\s+(-?[\d.]+)\s+(-?[\d.]+)\s+(-?[\d.]+)\s+(-?[\d.]+)\s+(-?[\d.]+)\s+cm"
)


def _strip_watermarks_from_stream(raw: bytes) -> tuple[bytes, int]:
    content = raw.decode("latin-1", errors="replace")
    removed = 0
    offset = 0

    for match in _CM_PAT.finditer(raw):
        b_val = float(match.group(2))
        c_val = float(match.group(3))
        if abs(b_val) < 0.01 and abs(c_val) < 0.01:
            continue

        pos = match.start() - offset
        current = content
        q_pos = current.rfind("\nq\n", 0, pos)
        q_pos = q_pos + 1 if q_pos != -1 else 0
        end_pos = current.find("\nQ\n", pos)
        end_pos = end_pos + 3 if end_pos != -1 else len(current)

        removed_len = end_pos - q_pos
        content = current[:q_pos] + current[end_pos:]
        offset += removed_len
        removed += 1

    return content.encode("latin-1", errors="replace"), removed


def remove_watermarks(input_path: Path | BytesIO, output_path: Path) -> dict[str, int]:
    try:
        import pikepdf
    except ImportError as exc:
        raise RuntimeError(
            "PDF watermark cleaning requires the optional 'pikepdf' package. "
            "Install it with: python -m pip install pikepdf"
        ) from exc

    stats = {"pages": 0, "watermarks_removed": 0}
    with pikepdf.open(input_path) as pdf:
        for page in pdf.pages:
            stats["pages"] += 1
            contents = page.get("/Contents")
            if contents is None:
                continue
            refs = list(contents) if isinstance(contents, pikepdf.Array) else [contents]
            for ref in refs:
                stream_obj = pdf.make_indirect(ref)
                raw = stream_obj.read_bytes()
                cleaned, count = _strip_watermarks_from_stream(raw)
                if count:
                    stream_obj.write(cleaned)
                    stats["watermarks_removed"] += count
        output_path.parent.mkdir(parents=True, exist_ok=True)
        pdf.save(str(output_path))
    return stats


def clean_pdf_cache_path(input_path: Path) -> Path:
    return cache_paths(input_path)[0]


def get_clean_pdf(input_path: Path) -> tuple[Path, dict[str, Any]]:
    """Return a cached de-watermarked PDF path, rebuilding it when stale."""
    return get_cleaned(Path(input_path), f"1-pikepdf-{version('pikepdf')}",
                       lambda content, target: remove_watermarks(BytesIO(content), target))


def get_clean_pdf_snapshot(input_path: Path) -> tuple[Path, bytes]:
    return read_cleaned(Path(input_path), f"1-pikepdf-{version('pikepdf')}",
                        lambda content, target: remove_watermarks(BytesIO(content), target))
