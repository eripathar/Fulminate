"""manifest_reader.py — Thin wrappers over dashboard_data helpers.

Resolves the notices manifest path from download_dir + gstin_folder,
then delegates to Application.notices.dashboard_data for all parsing.
"""
from __future__ import annotations

import copy
from pathlib import Path
from typing import Any, Dict, Optional, Tuple

from Application.notices.dashboard_data import (
    case_summary,
    load_manifest,
    status_tag,
)
from Application.path_layout import notices_dir, notices_manifest_path


# ── Public helpers ─────────────────────────────────────────────────────────────


def read_manifest(download_dir: str, gstin_folder: str) -> Dict[str, Any]:
    """Load the notice_manifest.v1.json for the given GSTIN folder.

    Returns an empty-case manifest dict if the file does not exist yet.
    """
    path = notices_manifest_path(Path(download_dir), gstin_folder)
    return load_manifest(path)


def get_case_summary(manifest: Dict[str, Any]) -> Dict[str, int]:
    """Return {total, pending, due_soon, resolved, files} counts from manifest."""
    return case_summary(manifest)


def get_notices_root(download_dir: str, gstin_folder: str) -> Path:
    """Return the absolute path to the GSTIN notices folder (may not exist yet)."""
    return notices_dir(Path(download_dir), gstin_folder)


def manifest_with_summary(download_dir: str, gstin_folder: str) -> Dict[str, Any]:
    """Convenience: load manifest and attach case_summary under 'case_summary' key."""
    manifest = _sanitize_manifest_paths(read_manifest(download_dir, gstin_folder), download_dir, gstin_folder)
    schemas = _load_case_type_schemas()
    if schemas:
        manifest["case_type_schemas"] = schemas
        _attach_portal_schema_to_cases(manifest, schemas)
    manifest["case_summary"] = get_case_summary(manifest)
    return manifest


def resolve_download_dir_and_gstin(
    session_download_dir: Optional[str],
    session_gstin_folder: Optional[str],
) -> Tuple[Optional[str], Optional[str]]:
    """Validate that both download_dir and gstin_folder are non-empty strings.

    Returns (download_dir, gstin_folder) if valid, else (None, None).
    """
    dd = (session_download_dir or "").strip()
    gf = (session_gstin_folder or "").strip()
    if dd and gf:
        return dd, gf
    return None, None


def discover_latest_manifest_target() -> Tuple[Optional[str], Optional[str]]:
    """Find the newest notices manifest under the workspace Downloads tree.

    Returns:
        (download_dir, gstin_folder) when a manifest is found, else (None, None).
    """
    workspace_root = Path(__file__).resolve().parents[2]
    from Application.sidecar.config import resolve_default_download_dir
    download_root = resolve_default_download_dir()
    if not download_root.exists() or not download_root.is_dir():
        return None, None

    manifest_paths = list(download_root.glob("*/Notices/notice_manifest.v1.json"))
    if not manifest_paths:
        return None, None

    latest = max(manifest_paths, key=lambda path: path.stat().st_mtime)
    gstin_folder = latest.parent.parent.name
    return str(download_root), gstin_folder


def manifest_with_summary_all_downloads() -> Dict[str, Any]:
    """Load and merge notices manifests for all GSTIN folders under Downloads."""
    workspace_root = Path(__file__).resolve().parents[2]
    from Application.sidecar.config import resolve_default_download_dir
    download_root = resolve_default_download_dir()
    if not download_root.exists() or not download_root.is_dir():
        return {
            "version": 2,
            "synced_at": "",
            "partial": False,
            "gstin": "",
            "gstin_folder": "",
            "notice_history_count": 0,
            "cases": [],
            "case_summary": {"total": 0, "pending": 0, "due_soon": 0, "resolved": 0, "files": 0},
        }

    merged_cases = []
    latest_synced_at = ""
    partial_any = False

    for manifest_path in sorted(download_root.glob("*/Notices/notice_manifest.v1.json")):
        gstin_folder = manifest_path.parent.parent.name
        loaded = read_manifest(str(download_root), gstin_folder)
        sanitized = _sanitize_manifest_paths(loaded, str(download_root), gstin_folder)
        merged_cases.extend(list(sanitized.get("cases") or []))

        synced_at = str(sanitized.get("synced_at") or "")
        if synced_at and synced_at > latest_synced_at:
            latest_synced_at = synced_at
        partial_any = partial_any or bool(sanitized.get("partial"))

    merged: Dict[str, Any] = {
        "version": 2,
        "synced_at": latest_synced_at,
        "partial": partial_any,
        "gstin": "",
        "gstin_folder": "",
        "notice_history_count": len(merged_cases),
        "cases": merged_cases,
    }
    schemas = _load_case_type_schemas()
    if schemas:
        merged["case_type_schemas"] = schemas
        _attach_portal_schema_to_cases(merged, schemas)
    merged["case_summary"] = get_case_summary(merged)
    return merged


def _load_case_type_schemas() -> Dict[str, Any]:
    schema_path = Path(__file__).resolve().parents[2] / "Application" / "evolution" / "notices" / "notice_research" / "case_type_schemas.json"
    if not schema_path.exists():
        return {}
    try:
        import json

        payload = json.loads(schema_path.read_text(encoding="utf-8-sig"))
        return dict(payload.get("case_types") or {})
    except Exception:
        return {}


def _attach_portal_schema_to_cases(manifest: Dict[str, Any], case_type_schemas: Dict[str, Any]) -> None:
    for case_data in list(manifest.get("cases") or []):
        if not isinstance(case_data, dict):
            continue
        if case_data.get("portal_schema"):
            continue
        case_type = str(case_data.get("notice_type") or "").strip()
        schema = case_type_schemas.get(case_type)
        if not isinstance(schema, dict):
            continue
        case_data["portal_schema"] = {
            "captured_at": "",
            "yellow_bar": schema.get("yellow_bar") or {"fields": [], "row_count": 1},
            "tabs_schema": schema.get("tabs") or {},
        }


def _sanitize_manifest_paths(manifest: Dict[str, Any], download_dir: str, gstin_folder: str) -> Dict[str, Any]:
    """Return a copy of manifest with machine-specific absolute paths removed.

    - case_dir is made relative to workspace root when possible (e.g. Downloads/...)
    - attachment paths are made relative to notices root (for /api/notices/file route)
    """
    out: Dict[str, Any] = copy.deepcopy(manifest)
    download_root = Path(download_dir).resolve()
    workspace_root = download_root.parent.resolve()
    notices_root = notices_dir(download_root, gstin_folder).resolve()

    for case_data in list(out.get("cases") or []):
        if not isinstance(case_data, dict):
            continue

        raw_case_dir = str(case_data.get("case_dir") or "").strip()
        if raw_case_dir:
            case_path = Path(raw_case_dir)
            if case_path.is_absolute():
                try:
                    case_data["case_dir"] = case_path.resolve().relative_to(workspace_root).as_posix()
                except Exception:
                    case_data["case_dir"] = case_path.as_posix()

        tabs = case_data.get("tabs") or {}
        if isinstance(tabs, dict):
            for tab_data in tabs.values():
                if not isinstance(tab_data, dict):
                    continue
                for record in list(tab_data.get("records") or []):
                    if not isinstance(record, dict):
                        continue
                    for attachment in list(record.get("downloaded_attachments") or []):
                        if not isinstance(attachment, dict):
                            continue
                        raw_path = str(attachment.get("path") or "").strip()
                        if not raw_path:
                            continue
                        path_obj = Path(raw_path)
                        if path_obj.is_absolute():
                            try:
                                attachment["path"] = path_obj.resolve().relative_to(notices_root).as_posix()
                            except Exception:
                                attachment["path"] = path_obj.as_posix()

        for attachment in list(case_data.get("file_attachments") or []):
            if not isinstance(attachment, dict):
                continue
            raw_path = str(attachment.get("path") or "").strip()
            if not raw_path:
                continue
            path_obj = Path(raw_path)
            if path_obj.is_absolute():
                try:
                    attachment["path"] = path_obj.resolve().relative_to(notices_root).as_posix()
                except Exception:
                    attachment["path"] = path_obj.as_posix()

    return out
