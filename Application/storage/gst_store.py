from __future__ import annotations

import hashlib
import json
import re
import uuid
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Dict, Iterable, List, Optional, Sequence, Tuple

from loguru import logger

from Application.processing.clients.folders import extract_gstin_from_folder
from Application.processing.ingestion.gstr2b_files import gstr2b_json_preference_key
from Application.processing.ingestion.periods import extract_period_from_name


_FY_RE = re.compile(r"^\d{4}-\d{2}$")
_PART_RE = re.compile(r"_part(?P<no>\d+)$", flags=re.IGNORECASE)


def default_duckdb_path(download_root: Path) -> Path:
    root = Path(download_root).expanduser().resolve()
    return root / "database" / "database.duckdb"


def _read_schema_sql() -> str:
    schema_path = Path(__file__).with_name("schema.sql")
    raw = schema_path.read_text(encoding="utf-8")
    # Remove full-line '--' comments (keeps SQL portable across drivers).
    lines = []
    for ln in raw.splitlines():
        if ln.lstrip().startswith("--"):
            continue
        lines.append(ln)
    return "\n".join(lines)


def _split_sql_statements(sql: str) -> List[str]:
    parts = []
    buf = []
    for ch in sql:
        buf.append(ch)
        if ch == ";":
            stmt = "".join(buf).strip()
            buf.clear()
            if stmt:
                parts.append(stmt)
    tail = "".join(buf).strip()
    if tail:
        parts.append(tail)
    return [p.strip() for p in parts if p.strip()]


def _sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _safe_mtime_dt(path: Path) -> Optional[datetime]:
    try:
        ts = path.stat().st_mtime
        return datetime.fromtimestamp(ts)
    except Exception:
        return None


def _infer_return_type_from_path(path: Path) -> str:
    for part in path.parts[::-1]:
        if part in {"GSTR1", "GSTR2B", "GSTR3B"}:
            return part
    return ""


def _infer_fy_from_path(path: Path) -> Optional[str]:
    for part in path.parts[::-1]:
        if _FY_RE.match(part):
            return part
    return None


def _infer_gstin_folder(download_root: Path, path: Path) -> Optional[str]:
    try:
        rel = path.resolve().relative_to(download_root.resolve())
    except Exception:
        return None
    parts = list(rel.parts)
    if not parts:
        return None
    # downloads/<GSTIN_TradeName>/<FY>/<ReturnType>/file
    return parts[0]


def _infer_part_no(stem: str) -> Optional[int]:
    m = _PART_RE.search(stem)
    if not m:
        return 1
    try:
        return int(m.group("no"))
    except Exception:
        return 1


@dataclass(frozen=True)
class IngestCandidate:
    path: Path
    gstin: str
    gstin_folder: Optional[str]
    fy: Optional[str]
    period: str
    return_type: str
    file_format: str
    part_no: Optional[int]


def _build_candidate(download_root: Path, path: Path) -> Optional[IngestCandidate]:
    if not path or not Path(path).exists() or not Path(path).is_file():
        return None

    path = Path(path)
    return_type = _infer_return_type_from_path(path)
    if return_type not in {"GSTR1", "GSTR2B", "GSTR3B"}:
        return None

    ext = path.suffix.lower()
    if return_type == "GSTR1" and ext != ".zip":
        return None
    if return_type in {"GSTR2B", "GSTR3B"} and ext != ".json":
        return None

    period = extract_period_from_name(path.name)
    if not period:
        return None

    gstin_folder = _infer_gstin_folder(download_root, path)
    gstin = extract_gstin_from_folder(gstin_folder or "")
    if not gstin:
        # Fallback: scan upwards for a folder that looks like GSTIN_TradeName.
        for part in path.parts:
            maybe = extract_gstin_from_folder(part)
            if maybe:
                gstin = maybe
                break
    if not gstin:
        return None

    fy = _infer_fy_from_path(path)
    part_no = _infer_part_no(path.stem)
    file_format = "zip" if ext == ".zip" else "json"

    return IngestCandidate(
        path=path,
        gstin=gstin,
        gstin_folder=gstin_folder,
        fy=fy,
        period=period,
        return_type=return_type,
        file_format=file_format,
        part_no=part_no,
    )


def _row_timestamp_key(*values) -> float:
    for value in values:
        if isinstance(value, datetime):
            return value.timestamp()
    return 0.0


def _payload_row_sort_key(row, *, period: str, return_type: str) -> tuple:
    file_name = str(row[4] or "")
    ts_key = _row_timestamp_key(row[5], row[6])
    part_no = int(row[7] or 1)
    if return_type == "GSTR2B":
        file_key = gstr2b_json_preference_key(Path(file_name), period)
        return (file_key[0], ts_key, part_no, file_key[2])
    return (0, ts_key, part_no, file_name.lower())


def _select_preferred_payload_row(rows, *, period: str, return_type: str):
    chosen = None
    chosen_key = None
    for row in rows:
        key = _payload_row_sort_key(row, period=period, return_type=return_type)
        if chosen is None or key > chosen_key:
            chosen = row
            chosen_key = key
    return chosen


def _ensure_duckdb_schema(con) -> None:
    sql = _read_schema_sql()
    for stmt in _split_sql_statements(sql):
        try:
            con.execute(stmt)
        except Exception as e:
            # Some engines may not like CREATE INDEX IF NOT EXISTS; DuckDB supports it.
            logger.debug(f"Schema statement failed (ignored): {e} | {stmt[:80]}...")


def ingest_paths_duckdb(
    *,
    db_path: Path,
    download_root: Path,
    paths: Sequence[Path],
    source: str = "filesystem",
    replace_latest: bool = True,
) -> Dict[str, int]:
    """Ingest return payload files into DuckDB.

    Only ingests:
      - GSTR1 .zip
      - GSTR2B .json
      - GSTR3B .json

    Dedup policy (requested): replace_latest=True deletes previous rows for the
    (gstin, return_type, period) key, then inserts the new file(s).
    """
    db_path = Path(db_path).expanduser().resolve()
    db_path.parent.mkdir(parents=True, exist_ok=True)

    try:
        import duckdb  # type: ignore
    except Exception as e:
        raise RuntimeError("duckdb package not installed") from e

    candidates: List[IngestCandidate] = []
    for p in paths:
        cand = _build_candidate(download_root, Path(p))
        if cand:
            candidates.append(cand)

    if not candidates:
        return {"seen": 0, "ingested": 0, "skipped": len(paths)}

    # Group by logical key so replace_latest can delete once per key.
    grouped: Dict[Tuple[str, str, str], List[IngestCandidate]] = {}
    for c in candidates:
        grouped.setdefault((c.gstin, c.return_type, c.period), []).append(c)

    ingested = 0
    con = duckdb.connect(str(db_path))
    try:
        _ensure_duckdb_schema(con)

        for (gstin, return_type, period), items in grouped.items():
            # Sort by part_no then mtime so insertion order is stable.
            items_sorted = sorted(
                items,
                key=lambda x: (
                    int(x.part_no or 1),
                    float(x.path.stat().st_mtime) if x.path.exists() else 0.0,
                ),
            )

            con.execute("BEGIN")
            try:
                if replace_latest:
                    con.execute(
                        "DELETE FROM gstr_return_payloads WHERE record_id IN ("
                        "  SELECT record_id FROM gstr_return_files WHERE gstin=? AND return_type=? AND period=?"
                        ")",
                        [gstin, return_type, period],
                    )
                    con.execute(
                        "DELETE FROM gstr_return_files WHERE gstin=? AND return_type=? AND period=?",
                        [gstin, return_type, period],
                    )

                for c in items_sorted:
                    record_id = uuid.uuid4().hex
                    downloaded_at = _safe_mtime_dt(c.path)
                    ingested_at = datetime.now()

                    if c.file_format == "zip":
                        payload_blob = c.path.read_bytes()
                        payload_text = None
                        sha256 = _sha256_bytes(payload_blob)
                    else:
                        payload_text = c.path.read_text(encoding="utf-8", errors="replace")
                        payload_blob = None
                        sha256 = _sha256_bytes(payload_text.encode("utf-8", errors="replace"))
                        # Best-effort sanity: ensure it's JSON (don’t fail ingest, just log)
                        try:
                            json.loads(payload_text)
                        except Exception:
                            logger.warning(f"DB ingest: invalid JSON (stored as-is): {c.path}")

                    con.execute(
                        "INSERT INTO gstr_return_files ("
                        " record_id, gstin, gstin_folder, fy, period, return_type, file_format, part_no, "
                        " sha256, file_name, source_path, source, downloaded_at, ingested_at"
                        ") VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                        [
                            record_id,
                            c.gstin,
                            c.gstin_folder,
                            c.fy,
                            c.period,
                            c.return_type,
                            c.file_format,
                            int(c.part_no or 1),
                            sha256,
                            c.path.name,
                            str(c.path),
                            source,
                            downloaded_at,
                            ingested_at,
                        ],
                    )
                    con.execute(
                        "INSERT INTO gstr_return_payloads (record_id, payload_blob, payload_text) VALUES (?, ?, ?)",
                        [record_id, payload_blob, payload_text],
                    )
                    ingested += 1

                con.execute("COMMIT")
            except Exception:
                con.execute("ROLLBACK")
                raise
    finally:
        try:
            con.close()
        except Exception:
            pass

    return {"seen": len(paths), "ingested": ingested, "skipped": len(paths) - len(candidates)}


def fetch_latest_payloads_duckdb(
    *,
    db_path: Path,
    gstin: str,
    return_type: str,
    periods: Sequence[str],
) -> Dict[str, "ReturnPayload"]:
    """Fetch latest stored payload per period (by downloaded_at/ingested_at)."""
    try:
        import duckdb  # type: ignore
    except Exception:
        return {}

    db_path = Path(db_path).expanduser().resolve()
    if not db_path.exists():
        return {}

    # Use same connection configuration as ingest paths to avoid
    # "different configuration than existing connections" errors
    # when read and write operations overlap in the same process.
    con = duckdb.connect(str(db_path))
    try:
        out: Dict[str, ReturnPayload] = {}
        for period in periods:
            try:
                rows = con.execute(
                    "SELECT f.period, f.file_format, p.payload_blob, p.payload_text, "
                    " f.file_name, f.downloaded_at, f.ingested_at, f.part_no "
                    "FROM gstr_return_files f "
                    "JOIN gstr_return_payloads p ON p.record_id=f.record_id "
                    "WHERE f.gstin=? AND f.return_type=? AND f.period=? "
                    "ORDER BY COALESCE(f.downloaded_at, f.ingested_at) DESC, f.part_no DESC ",
                    [gstin, return_type, period],
                ).fetchall()
            except Exception:
                return {}
            row = _select_preferred_payload_row(rows, period=period, return_type=return_type)
            if not row:
                continue
            out[str(row[0])] = ReturnPayload(
                period=str(row[0]),
                file_format=str(row[1]),
                payload_blob=row[2],
                payload_text=row[3],
            )
        return out
    finally:
        try:
            con.close()
        except Exception:
            pass


def fetch_available_periods_duckdb(
    *,
    db_path: Path,
    gstin: str,
    return_type: str,
    periods: Sequence[str],
) -> set[str]:
    """Fetch periods with any ingested file for a return type in a single query."""
    try:
        import duckdb  # type: ignore
    except Exception:
        return set()

    db_path = Path(db_path).expanduser().resolve()
    if not db_path.exists() or not periods:
        return set()

    con = duckdb.connect(str(db_path))
    try:
        placeholders = ",".join(["?"] * len(periods))
        query = (
            "SELECT DISTINCT f.period "
            "FROM gstr_return_files f "
            f"WHERE f.gstin=? AND f.return_type=? AND f.period IN ({placeholders})"
        )
        rows = con.execute(query, [gstin, return_type, *periods]).fetchall()
        return {str(row[0]) for row in rows if row and row[0] is not None}
    except Exception:
        return set()
    finally:
        try:
            con.close()
        except Exception:
            pass


@dataclass(frozen=True)
class ReturnPayload:
    period: str
    file_format: str  # zip/json
    payload_blob: Optional[bytes]
    payload_text: Optional[str]
