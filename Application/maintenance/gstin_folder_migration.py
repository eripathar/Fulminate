from __future__ import annotations

import json
import re
import shutil
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, Iterable, List, Tuple

from loguru import logger

from Application.processing.clients.folders import extract_gstin_from_folder


_BLOCKED_DIRS = {"backup", "database", "others", "raw_returns"}
_LEGACY_FOLDER_TOKEN_RE = re.compile(
    r"(?P<folder>(?P<gstin>\d{2}[A-Z]{5}\d{4}[A-Z][A-Z0-9]Z[A-Z0-9])_[A-Za-z0-9_]+)"
)
_LEGACY_FOLDER_SEGMENT_RE = re.compile(
    r"(?P<prefix>^|[\\/])(?P<folder>(?P<gstin>\d{2}[A-Z]{5}\d{4}[A-Z][A-Z0-9]Z[A-Z0-9])_[A-Za-z0-9_]+)(?P<suffix>[\\/])"
)


def _client_directories(download_root: Path) -> List[Path]:
    out: List[Path] = []
    for child in sorted(download_root.iterdir(), key=lambda item: item.name.upper()):
        if not child.is_dir():
            continue
        if child.name.startswith("."):
            continue
        if child.name.lower() in _BLOCKED_DIRS:
            continue
        if extract_gstin_from_folder(child.name):
            out.append(child)
    return out


def _group_client_directories(download_root: Path) -> Dict[str, List[Path]]:
    grouped: Dict[str, List[Path]] = {}
    for client_dir in _client_directories(download_root):
        gstin = extract_gstin_from_folder(client_dir.name)
        if not gstin:
            continue
        grouped.setdefault(gstin, []).append(client_dir)
    return grouped


def _same_file(a: Path, b: Path) -> bool:
    try:
        if a.stat().st_size != b.stat().st_size:
            return False
        return a.read_bytes() == b.read_bytes()
    except Exception:
        return False


def _next_conflict_path(path: Path) -> Path:
    stem = path.stem
    suffix = path.suffix
    parent = path.parent
    counter = 1
    candidate = parent / f"{stem}.migrateddup{counter}{suffix}"
    while candidate.exists():
        counter += 1
        candidate = parent / f"{stem}.migrateddup{counter}{suffix}"
    return candidate


def _remove_empty_dirs(path: Path) -> None:
    if not path.exists() or not path.is_dir():
        return
    for child in list(path.iterdir()):
        if child.is_dir():
            _remove_empty_dirs(child)
    try:
        path.rmdir()
    except OSError:
        pass


def _merge_directory_contents(source: Path, target: Path) -> Dict[str, int]:
    stats = {
        "moved_files": 0,
        "deduped_files": 0,
        "conflicts_renamed": 0,
        "moved_dirs": 0,
        "copied_locked_files": 0,
    }
    if source.resolve() == target.resolve():
        return stats

    target.mkdir(parents=True, exist_ok=True)
    for child in sorted(source.iterdir(), key=lambda item: item.name.upper()):
        target_child = target / child.name
        if child.is_dir():
            if target_child.exists() and not target_child.is_dir():
                conflict_target = _next_conflict_path(target_child)
                shutil.move(str(child), str(conflict_target))
                stats["conflicts_renamed"] += 1
                continue

            target_child.mkdir(parents=True, exist_ok=True)
            nested = _merge_directory_contents(child, target_child)
            for key, value in nested.items():
                stats[key] += value
            _remove_empty_dirs(child)
            stats["moved_dirs"] += 1
        else:
            if target_child.exists():
                if _same_file(child, target_child):
                    child.unlink()
                    stats["deduped_files"] += 1
                else:
                    conflict_target = _next_conflict_path(target_child)
                    try:
                        shutil.move(str(child), str(conflict_target))
                    except PermissionError:
                        shutil.copy2(str(child), str(conflict_target))
                        stats["copied_locked_files"] += 1
                    stats["conflicts_renamed"] += 1
            else:
                try:
                    shutil.move(str(child), str(target_child))
                    stats["moved_files"] += 1
                except PermissionError:
                    shutil.copy2(str(child), str(target_child))
                    stats["copied_locked_files"] += 1
    _remove_empty_dirs(source)
    return stats


def _replace_notice_paths(value: Any, folder_map: Dict[str, str], field: str = "") -> Any:
    if isinstance(value, dict):
        return {key: _replace_notice_paths(val, folder_map, key) for key, val in value.items()}
    if isinstance(value, list):
        return [_replace_notice_paths(item, folder_map) for item in value]
    if isinstance(value, str):
        if field == "gstin_folder":
            return folder_map.get(value, value)
        if field in {"case_dir", "path"}:
            return re.sub(
                r"(^|[/\\])([^/\\]+)(?=[/\\]Notices(?:[/\\]|$))",
                lambda match: match[1] + folder_map.get(match[2], match[2]),
                value, count=1, flags=re.IGNORECASE,
            )
    return value


def _replace_folder_refs_in_text(value: str, folder_map: Dict[str, str], download_root: Path) -> str:
    updated = str(value)
    for old_folder, new_folder in folder_map.items():
        if old_folder == new_folder:
            continue
        old_abs = str((download_root / old_folder).resolve())
        new_abs = str((download_root / new_folder).resolve())
        old_posix = (download_root / old_folder).resolve().as_posix()
        new_posix = (download_root / new_folder).resolve().as_posix()

        replacements: Tuple[Tuple[str, str], ...] = (
            (old_abs, new_abs),
            (old_posix, new_posix),
            (f"Downloads\\{old_folder}\\", f"Downloads\\{new_folder}\\"),
            (f"Downloads/{old_folder}/", f"Downloads/{new_folder}/"),
        )
        for old_text, new_text in replacements:
            if old_text:
                updated = updated.replace(old_text, new_text)
        updated = updated.replace(old_folder, new_folder)
        if updated == old_folder:
            updated = new_folder
    updated = _LEGACY_FOLDER_SEGMENT_RE.sub(lambda match: f"{match.group('prefix')}{match.group('gstin')}{match.group('suffix')}", updated)
    updated = _LEGACY_FOLDER_TOKEN_RE.sub(lambda match: match.group("gstin"), updated)
    if "/" not in updated and "\\" not in updated:
        gstin = extract_gstin_from_folder(updated)
        if gstin and updated != gstin and re.fullmatch(r"[A-Za-z0-9_]+", updated):
            updated = gstin
    return updated


def _rewrite_notice_manifests(download_root: Path, folder_map: Dict[str, str]) -> List[str]:
    updated_paths: List[str] = []
    for manifest_path in sorted(download_root.glob("*/Notices/notice_manifest.v1.json")):
        try:
            payload = json.loads(manifest_path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            logger.warning("Skipping unreadable manifest during GSTIN folder migration: {}", manifest_path)
            continue
        rewritten = _replace_notice_paths(payload, folder_map)
        if rewritten != payload:
            manifest_path.write_text(json.dumps(rewritten, indent=2, ensure_ascii=False), encoding="utf-8")
            updated_paths.append(str(manifest_path))
    return updated_paths


def _update_duckdb_paths(download_root: Path, folder_map: Dict[str, str]) -> List[str]:
    database_root = download_root / "database"
    if not database_root.exists():
        return []

    try:
        import duckdb  # type: ignore
    except Exception as exc:
        raise RuntimeError("duckdb package not installed") from exc

    touched: List[str] = []
    for db_path in sorted(database_root.rglob("*.duckdb")):
        con = duckdb.connect(str(db_path))
        try:
            tables = {str(row[0]) for row in con.execute("SHOW TABLES").fetchall()}
            if "gstr_return_files" not in tables:
                continue
            normalizations = dict(folder_map)
            rows = con.execute(
                "SELECT DISTINCT gstin_folder, gstin FROM gstr_return_files WHERE COALESCE(gstin_folder, '') <> ''"
            ).fetchall()
            for raw_folder, raw_gstin in rows:
                old_folder = str(raw_folder or "").strip()
                gstin = str(raw_gstin or extract_gstin_from_folder(old_folder) or "").strip().upper()
                if old_folder and gstin and old_folder != gstin:
                    normalizations[old_folder] = gstin

            for old_folder, new_folder in normalizations.items():
                if old_folder == new_folder:
                    continue
                old_abs = str((download_root / old_folder).resolve())
                new_abs = str((download_root / new_folder).resolve())
                old_posix = (download_root / old_folder).resolve().as_posix()
                new_posix = (download_root / new_folder).resolve().as_posix()

                con.execute(
                    "UPDATE gstr_return_files SET gstin_folder=? WHERE gstin_folder=?",
                    [new_folder, old_folder],
                )
                con.execute(
                    "UPDATE gstr_return_files SET source_path=REPLACE(source_path, ?, ?) WHERE source_path LIKE ?",
                    [old_abs, new_abs, f"%{old_abs}%"],
                )
                con.execute(
                    "UPDATE gstr_return_files SET source_path=REPLACE(source_path, ?, ?) WHERE source_path LIKE ?",
                    [old_posix, new_posix, f"%{old_posix}%"],
                )
                con.execute(
                    "UPDATE gstr_return_files SET source_path=REPLACE(source_path, ?, ?) WHERE source_path LIKE ?",
                    [f'Downloads\\{old_folder}\\', f'Downloads\\{new_folder}\\', f"%Downloads\\{old_folder}\\%"],
                )
                con.execute(
                    "UPDATE gstr_return_files SET source_path=REPLACE(source_path, ?, ?) WHERE source_path LIKE ?",
                    [f'Downloads/{old_folder}/', f'Downloads/{new_folder}/', f"%Downloads/{old_folder}/%"],
                )
            touched.append(str(db_path))
        finally:
            con.close()
    return touched


def _update_notice_overlay_folders(folder_map: Dict[str, str], database_path: Path | None = None) -> List[str]:
    """Update mutable folder metadata while preserving stable GSTIN/case identity."""
    try:
        import duckdb  # type: ignore
    except Exception as exc:
        raise RuntimeError("duckdb package not installed") from exc

    candidate = database_path or (Path(__file__).resolve().parents[1] / "sidecar" / "notices.db")
    if not candidate.exists():
        return []

    con = duckdb.connect(str(candidate))
    try:
        tables = {str(row[0]) for row in con.execute("SHOW TABLES").fetchall()}
        if "notice_overlays_v2" not in tables:
            return []
        changed = False
        for old_folder, new_folder in folder_map.items():
            if not old_folder or old_folder == new_folder:
                continue
            before = int(
                con.execute(
                    "SELECT count(*) FROM notice_overlays_v2 WHERE gstin_folder=?",
                    [old_folder],
                ).fetchone()[0]
            )
            if not before:
                continue
            con.execute(
                "UPDATE notice_overlays_v2 SET gstin_folder=?, updated_at=CURRENT_TIMESTAMP WHERE gstin_folder=?",
                [new_folder, old_folder],
            )
            changed = True
        return [str(candidate)] if changed else []
    finally:
        con.close()


def _validate_duckdb_access(download_root: Path) -> None:
    """Validate DuckDB connectivity before filesystem migration begins.
    
    Attempts to connect to all .duckdb files and verify access is possible.
    Raises RuntimeError on any failure to prevent half-applied migrations.
    
    Args:
        download_root: Path to the Downloads directory.
        
    Raises:
        RuntimeError: If duckdb import fails or any database is inaccessible.
    """
    database_root = download_root / "database"
    if not database_root.exists():
        return  # No databases to validate
    
    try:
        import duckdb  # type: ignore
    except Exception as exc:
        raise RuntimeError("DuckDB validation failed: duckdb package not installed or not importable") from exc
    
    db_files = list(sorted(database_root.rglob("*.duckdb")))
    if not db_files:
        return  # No databases found
    
    for db_path in db_files:
        try:
            con = duckdb.connect(str(db_path), read_only=True)
            # Test basic query to ensure database is accessible
            _ = con.execute("SELECT 1").fetchall()
            con.close()
            logger.debug(f"DuckDB validation passed for: {db_path}")
        except Exception as exc:
            raise RuntimeError(
                f"DuckDB validation failed for {db_path}: cannot open or query database. "
                f"Aborting migration to prevent half-applied state. Underlying error: {exc}"
            ) from exc


def migrate_download_root(download_root: Path, *, report_path: Path | None = None) -> Dict[str, Any]:
    root = Path(download_root).expanduser().resolve()
    if not root.exists() or not root.is_dir():
        raise FileNotFoundError(f"Downloads directory not found: {root}")
    
    # Validate DuckDB access before any filesystem modifications
    # This prevents half-applied migrations if DuckDB is unavailable
    _validate_duckdb_access(root)

    grouped = _group_client_directories(root)
    folder_map: Dict[str, str] = {}
    folder_actions: List[Dict[str, Any]] = []
    merged_files = 0
    deduped_files = 0
    conflicts_renamed = 0
    moved_dirs = 0
    copied_locked_files = 0

    for gstin, folders in sorted(grouped.items()):
        target = root / gstin
        ordered = sorted(folders, key=lambda path: (path.name.upper() != gstin, len(path.name), path.name.upper()))
        primary = target if target.exists() else ordered[0]

        target.mkdir(parents=True, exist_ok=True)
        if primary.resolve() != target.resolve():
            merge_stats = _merge_directory_contents(primary, target)
            merged_files += merge_stats["moved_files"]
            deduped_files += merge_stats["deduped_files"]
            conflicts_renamed += merge_stats["conflicts_renamed"]
            moved_dirs += merge_stats["moved_dirs"]
            copied_locked_files += merge_stats["copied_locked_files"]
            folder_actions.append({"action": "canonicalize", "from": primary.name, "to": gstin, **merge_stats})
        folder_map[primary.name] = gstin

        for folder in ordered:
            if folder.name == target.name:
                folder_map[folder.name] = gstin

        for folder in ordered:
            current_path = target if folder.name in {target.name, primary.name} else folder
            if current_path.resolve() == target.resolve():
                continue
            merge_stats = _merge_directory_contents(current_path, target)
            merged_files += merge_stats["moved_files"]
            deduped_files += merge_stats["deduped_files"]
            conflicts_renamed += merge_stats["conflicts_renamed"]
            moved_dirs += merge_stats["moved_dirs"]
            copied_locked_files += merge_stats["copied_locked_files"]
            folder_actions.append({"action": "merge", "from": folder.name, "to": gstin, **merge_stats})
            folder_map[folder.name] = gstin

    manifest_updates = _rewrite_notice_manifests(root, folder_map)
    duckdb_updates = _update_duckdb_paths(root, folder_map)
    notice_overlay_updates = _update_notice_overlay_folders(folder_map)
    leftover_legacy_folders = [
        path.name
        for path in _client_directories(root)
        if "_" in path.name and folder_map.get(path.name, path.name) != path.name
    ]

    report: Dict[str, Any] = {
        "executed_at": datetime.now().isoformat(timespec="seconds"),
        "download_root": str(root),
        "backup_created": False,
        "policy": "Canonical client folder path is GSTIN only. Existing GSTIN_suffix folders were renamed/merged in place without backup by explicit user instruction.",
        "folder_map": folder_map,
        "folder_actions": folder_actions,
        "manifest_updates": manifest_updates,
        "duckdb_updates": duckdb_updates,
        "notice_overlay_updates": notice_overlay_updates,
        "merged_files": merged_files,
        "deduped_files": deduped_files,
        "conflicts_renamed": conflicts_renamed,
        "moved_dirs": moved_dirs,
        "copied_locked_files": copied_locked_files,
        "leftover_legacy_folders": leftover_legacy_folders,
    }

    if report_path is not None:
        report_target = Path(report_path).expanduser().resolve()
        report_target.parent.mkdir(parents=True, exist_ok=True)
        report_target.write_text(json.dumps(report, indent=2, ensure_ascii=False), encoding="utf-8")

    return report


def main(argv: Iterable[str] | None = None) -> int:
    args = list(argv or [])
    download_root = Path(args[0]) if args else __import__("Application.sidecar.config", fromlist=["resolve_default_download_dir"]).resolve_default_download_dir()
    report_path = Path(args[1]) if len(args) > 1 else __import__("Application.storage_paths", fromlist=["logs_root"]).logs_root() / "maintenance" / "gstin_folder_migration_report.json"
    report = migrate_download_root(download_root, report_path=report_path)
    print(json.dumps(report, indent=2, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    import sys

    raise SystemExit(main(sys.argv[1:]))
