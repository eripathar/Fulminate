from __future__ import annotations

import os
import shutil
import sqlite3
import tempfile
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Any
from Application.browser_core.login_destination import is_trusted_https_origin
from Application.browser_core.manual_downloads import download_file_identity

INCOME_TAX_DOWNLOAD_HOSTS = frozenset({
    "www.incometax.gov.in",
    "eportal.incometax.gov.in",
    "tdscpc.gov.in",
    "ais.insight.gov.in",
})
_CHROME_EPOCH_OFFSET_SECONDS = 11_644_473_600


@dataclass(frozen=True)
class IncomeTaxManualDownload:
    source_key: str
    filename: str
    target_path: str
    size: int | None
    saved_at: str
    status: str = "saved"
    error: str | None = None
    trusted_download: bool = False
    file_identity: tuple[int, int, int, int] | None = None


def read_income_tax_manual_downloads(session: Any) -> list[IncomeTaxManualDownload]:
    """Read completed manual downloads from the detached Income Tax Chrome profile."""
    profile_dir = _profile_dir_for(session)
    if profile_dir is None:
        return []

    history_path = profile_dir / "Default" / "History"
    if not history_path.is_file():
        return []

    copy_path = _copy_history(history_path)
    if copy_path is None:
        return []

    try:
        rows = _read_download_rows(copy_path)
    finally:
        try:
            copy_path.unlink(missing_ok=True)
        except Exception:
            pass

    downloads: list[IncomeTaxManualDownload] = []
    for row in rows:
        download = _row_to_download(row)
        if download is not None:
            downloads.append(download)
    return downloads


def _profile_dir_for(session: Any) -> Path | None:
    if session is None:
        return None
    process = getattr(session, "browser_process", None)
    if process is not None:
        try:
            if process.poll() is not None:
                return None
        except Exception:
            return None
    profile = getattr(session, "profile_dir", None)
    name = str(getattr(profile, "name", "") or "").strip()
    if not name:
        return None
    path = Path(name)
    return path if path.exists() else None


def _copy_history(history_path: Path) -> Path | None:
    fd, copy_name = tempfile.mkstemp(prefix="income_tax_chrome_history_", suffix=".sqlite")
    os.close(fd)
    copy_path = Path(copy_name)
    try:
        shutil.copy2(history_path, copy_path)
        return copy_path
    except Exception:
        try:
            copy_path.unlink(missing_ok=True)
        except Exception:
            pass
        return None


def _read_download_rows(history_path: Path) -> list[sqlite3.Row]:
    conn = sqlite3.connect(str(history_path))
    conn.row_factory = sqlite3.Row
    try:
        has_chains = conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='downloads_url_chains'").fetchone()
        final_url = ("(select url from downloads_url_chains c where c.id = d.id order by chain_index desc limit 1)"
                     if has_chains else "NULL")
        columns = {row[1] for row in conn.execute("PRAGMA table_info(downloads)")}
        end_time = "d.end_time" if "end_time" in columns else "NULL"
        return list(
            conn.execute(
                f"""
                select
                    d.id,
                    d.current_path,
                    d.target_path,
                    d.tab_url,
                    {final_url} as final_url,
                    d.mime_type,
                    d.received_bytes,
                    d.total_bytes,
                    d.state,
                    d.start_time,
                    {end_time} as end_time
                from downloads d
                order by d.start_time asc, d.id asc
                """
            )
        )
    except sqlite3.Error:
        return []
    finally:
        conn.close()


def _row_to_download(row: sqlite3.Row) -> IncomeTaxManualDownload | None:
    try:
        if int(row["state"] or 0) != 1:
            return None
    except Exception:
        return None

    tab_url = str(row["tab_url"] or "")
    trusted_tab = is_trusted_https_origin(tab_url, INCOME_TAX_DOWNLOAD_HOSTS)
    if tab_url and not trusted_tab:
        return None

    raw_path = str(row["target_path"] or row["current_path"] or "").strip()
    if not raw_path:
        return None
    path = Path(raw_path).expanduser()
    if not path.is_file():
        return None

    identity = None
    try:
        stat = path.stat()
        size = int(stat.st_size)
        saved_at = datetime.fromtimestamp(stat.st_mtime).isoformat(timespec="seconds")
        start, end = _int_or_none(row["start_time"]), _int_or_none(row["end_time"])
        modified = (stat.st_mtime_ns // 1_000) + _CHROME_EPOCH_OFFSET_SECONDS * 1_000_000
        if size == _int_or_none(row["received_bytes"]) and start and end and start <= modified <= end:
            identity = download_file_identity(stat)
    except Exception:
        size = _int_or_none(row["received_bytes"]) or _int_or_none(row["total_bytes"])
        saved_at = ""

    source_key = f"{row['id']}:{str(path).lower()}:{size or 0}"
    return IncomeTaxManualDownload(
        source_key=source_key,
        filename=path.name,
        target_path=str(path),
        size=size,
        saved_at=saved_at,
        trusted_download=(trusted_tab and is_trusted_https_origin(
            str(row["final_url"] or "").removeprefix("blob:"), INCOME_TAX_DOWNLOAD_HOSTS)),
        file_identity=identity,
    )


def _int_or_none(value: Any) -> int | None:
    try:
        parsed = int(value)
    except Exception:
        return None
    return parsed if parsed >= 0 else None
