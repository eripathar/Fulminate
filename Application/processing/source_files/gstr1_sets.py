"""Original GSTR-1 ZIP sets: complete downloads, immutable parts, in-memory merge."""
from __future__ import annotations

import copy
import io
import re
import uuid
import zipfile
import tempfile
import shutil
from contextlib import contextmanager
from pathlib import Path

from .read_files import read_source_bytes, read_source_set, MAX_SOURCE_BYTES
from .validate_files import load_gstr1_payload

_PART = re.compile(r"^(?P<group>.+)_part(?P<part>\d+)of(?P<total>\d+)\.zip$", re.I)
MAX_PARTS = 1000


@contextmanager
def staging_set(target: Path):
    """Keep failed attempts outside discovery; remove staging only after success."""
    root = Path(target).resolve()
    directory = Path(tempfile.mkdtemp(prefix='.staging_gstr1_', dir=root)).resolve()
    try:
        yield directory
    except BaseException:
        raise
    else:
        if directory.parent != root or not directory.name.startswith('.staging_gstr1_'):
            raise ValueError('GSTR-1 staging location could not be verified.')
        shutil.rmtree(directory, ignore_errors=True)


def part_details(path: Path) -> tuple[str, int, int] | None:
    match = _PART.fullmatch(Path(path).name)
    if not match:
        return None
    part, total = int(match['part']), int(match['total'])
    if not 1 <= part <= total <= MAX_PARTS:
        raise ValueError("GSTR-1 ZIP has an invalid part number.")
    return match['group'], part, total


def sibling_set(path: Path) -> list[Path]:
    path = Path(path)
    details = part_details(path)
    if not details:
        return [path]
    group, _, total = details
    paths = [path.with_name(f'{group}_part{index}of{total}.zip') for index in range(1, total + 1)]
    if not all(item.is_file() for item in paths):
        raise ValueError("GSTR-1 ZIP download is incomplete. Download every part before processing.")
    return paths


def preferred_set(paths: list[Path]) -> list[Path]:
    """Choose one complete generation; never mix different download attempts."""
    candidates = []
    seen = set()
    supplied = {Path(path).resolve() for path in paths}
    for path in paths:
        try:
            group = sibling_set(path)
        except ValueError:
            continue
        key = tuple(item.resolve() for item in group)
        if key in seen or not set(key).issubset(supplied):
            continue
        seen.add(key)
        try:
            if len(group) > 1:
                load_set(group)
        except (ValueError, OSError, zipfile.BadZipFile):
            continue
        candidates.append(group)
    return max(candidates, key=lambda group: (max(p.stat().st_mtime_ns for p in group), str(group[0]))) if candidates else []


def _merge(left, right):
    if isinstance(left, list) and isinstance(right, list):
        return left + copy.deepcopy(right)
    if isinstance(left, dict) and isinstance(right, dict):
        result = copy.deepcopy(left)
        for key, value in right.items():
            # Per-file checksums do not describe the combined in-memory payload.
            if key in {'chksum', 'checksum'}:
                result.pop(key, None)
                continue
            result[key] = _merge(result[key], value) if key in result else copy.deepcopy(value)
        return result
    if left != right:
        raise ValueError("GSTR-1 parts contain conflicting metadata or section totals.")
    return left


def load_set(paths: list[Path], *, gstin: str = '', period: str = '') -> dict:
    if not paths:
        raise ValueError("No GSTR-1 ZIP files were provided.")
    contents = read_source_set(paths)
    if sum(len(value) for value in contents.values()) > MAX_SOURCE_BYTES:
        raise ValueError("The GSTR-1 ZIP set exceeds the supported size limit.")
    merged = None
    identity = None
    expanded_bytes = 0
    for path in paths:
        raw = contents[Path(path).resolve()]
        if path.suffix.lower() == '.zip':
            with zipfile.ZipFile(io.BytesIO(raw)) as archive:
                expanded_bytes += sum(member.file_size for member in archive.infolist())
        else:
            expanded_bytes += len(raw)
        if expanded_bytes > MAX_SOURCE_BYTES:
            raise ValueError('The expanded GSTR-1 ZIP set exceeds the supported size limit.')
        payload = load_gstr1_payload(contents[Path(path).resolve()], zipped=path.suffix.lower() == '.zip')
        actual = (str(payload.get('gstin', '')).upper(), str(payload.get('fp', '')))
        if not all(actual) or (gstin and actual[0] != gstin.upper()) or (period and actual[1] != period):
            raise ValueError("GSTR-1 ZIP contents do not match the selected client and period.")
        if identity is not None and identity != actual:
            raise ValueError("GSTR-1 parts belong to different clients or periods.")
        identity = actual
        merged = copy.deepcopy(payload) if merged is None else _merge(merged, payload)
    return merged


def load_path(path: Path) -> dict:
    return load_set(sibling_set(Path(path)))


def logical_paths(paths) -> list[Path]:
    """Read each logical multipart set once when a caller supplies every part."""
    chosen = []
    seen = set()
    for path in paths:
        group = sibling_set(Path(path))
        key = tuple(item.resolve() for item in group)
        if key not in seen:
            chosen.append(group[0])
            seen.add(key)
    return chosen


def parser_bytes(path: Path) -> bytes:
    """Keep byte parsers unchanged while path readers consume the complete set."""
    import json
    if part_details(Path(path)) is None:
        return read_source_bytes(path)
    payload = load_path(path)
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, 'w', zipfile.ZIP_DEFLATED) as archive:
        archive.writestr('return.json', json.dumps(payload))
    return buffer.getvalue()


def promote_set(paths: list[Path], target: Path, *, gstin: str, period: str) -> list[Path]:
    """Validate all staged originals before promotion; retain prior generations."""
    load_set(paths, gstin=gstin, period=period)
    target.mkdir(parents=True, exist_ok=True)
    group = f'{period}_GSTR1_{uuid.uuid4().hex}'
    saved = []
    try:
        for index, source in enumerate(paths, 1):
            name = f'{group}_part{index}of{len(paths)}.zip' if len(paths) > 1 else f'{group}.zip'
            destination = target / name
            source.replace(destination)
            saved.append(destination)
    except BaseException:
        for destination in saved:
            destination.replace(paths[saved.index(destination)])
        raise
    return saved
