from __future__ import annotations

import json
import hashlib
import os
import subprocess
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Any, Dict, List, Optional

from loguru import logger


def _has_tab_records(tabs: Dict[str, Dict[str, Any]]) -> bool:
    for tab_payload in tabs.values():
        if not isinstance(tab_payload, dict):
            continue
        records = list(tab_payload.get("records") or [])
        if records:
            return True
        for table in list(tab_payload.get("tables") or []):
            if list((table or {}).get("records") or []):
                return True
    return False


def _scan_tabs_from_case_dir(case_dir: Path) -> Dict[str, Dict[str, Any]]:
    tabs: Dict[str, Dict[str, Any]] = {}
    if not case_dir.exists() or not case_dir.is_dir():
        return tabs

    tab_dirs = [p for p in case_dir.iterdir() if p.is_dir()]
    for tab_dir in sorted(tab_dirs, key=lambda p: p.name):
        tab_key = normalize_notice_tab(tab_dir.name)
        if not tab_key:
            continue

        tab_payload = tabs.setdefault(tab_key, {"columns": [], "records": [], "tables": []})
        record_dirs = [p for p in tab_dir.iterdir() if p.is_dir()]

        for record_dir in sorted(record_dirs, key=lambda p: p.name):
            files = [p for p in record_dir.rglob("*") if p.is_file()]
            attachments = [
                {
                    "name": file_path.name,
                    "path": str(file_path),
                    "saved": True,
                    "error": "",
                    "sha256": _sha256_file(file_path),
                }
                for file_path in sorted(files, key=lambda p: p.name.lower())
            ]
            if not attachments:
                continue

            normalized_record = {
                "type": record_dir.name,
                "attachment_count": len(attachments),
                "downloaded_attachments": attachments,
            }
            tab_payload["records"].append(normalized_record)
            tab_payload["tables"].append(
                {
                    "table_index": len(tab_payload["tables"]),
                    "columns": [],
                    "records": [normalized_record],
                }
            )

    return tabs


def _resolve_case_dir(case_data: Dict[str, Any], manifest_path: Path) -> Optional[Path]:
    raw_case_dir = str(case_data.get("case_dir") or "").strip()
    if raw_case_dir:
        candidate = Path(raw_case_dir)
        if candidate.is_absolute():
            return candidate

        workspace_root = manifest_path.parents[3]
        return (workspace_root / raw_case_dir).resolve()

    fy = str(case_data.get("financial_year") or case_data.get("fy") or "").strip()
    case_id = str(case_data.get("case_id") or "").strip()
    if fy and case_id:
        notices_root = manifest_path.parent
        return (notices_root / fy / case_id).resolve()

    return None


def normalize_notice_tab(tab_name: str) -> Optional[str]:
    value = (tab_name or "").strip().upper()
    value = value.replace("  ", " ")
    if value.startswith("INTIMATION"):
        return "INTIMATIONS"
    if value.startswith("NOTICE"):
        return "NOTICES"
    if value.startswith("REPL"):
        return "REPLIES"
    if value.startswith("ORDER"):
        return "ORDERS"
    if value.startswith("APPLICATION"):
        return "APPLICATIONS"
    if value.startswith("ACK"):
        return "ACK./INTIMATION"
    if value.startswith("RECTIFICATION"):
        return "RECTIFICATION"
    if value.startswith("ADDITIONAL"):
        return "ADDITIONAL DOCUMENT"
    if value.startswith("WITHDRAWAL"):
        return "WITHDRAWAL APPLICATION"
    if value.startswith("REMAND"):
        return "REMAND DETAILS"
    if value.startswith("UPLOAD"):
        return "UPLOAD OFFLINE APL-04 ORDERS"
    return (tab_name or "").strip() or None


def build_manifest_from_local_notices(notices_root: Path, gstin: str, gstin_folder: str) -> Dict[str, Any]:
    manifest: Dict[str, Any] = {
        "version": 2,
        "synced_at": datetime.now().isoformat(timespec="seconds"),
        "partial": False,
        "gstin": gstin,
        "gstin_folder": gstin_folder,
        "notice_history_count": 0,
        "cases": [],
    }

    if not notices_root.exists():
        return manifest

    fy_dirs = [p for p in notices_root.iterdir() if p.is_dir()]
    for fy_dir in sorted(fy_dirs, key=lambda p: p.name):
        case_dirs = [p for p in fy_dir.iterdir() if p.is_dir()]
        for case_dir in sorted(case_dirs, key=lambda p: p.name):
            tabs: Dict[str, Dict[str, Any]] = {}

            tab_dirs = [p for p in case_dir.iterdir() if p.is_dir()]
            for tab_dir in sorted(tab_dirs, key=lambda p: p.name):
                tab_key = normalize_notice_tab(tab_dir.name)
                if not tab_key:
                    continue
                tab_payload = tabs.setdefault(tab_key, {"columns": [], "records": [], "tables": []})

                record_dirs = [p for p in tab_dir.iterdir() if p.is_dir()]
                for record_dir in sorted(record_dirs, key=lambda p: p.name):
                    files = [p for p in record_dir.rglob("*") if p.is_file()]
                    attachments = [
                        {
                            "name": file_path.name,
                            "path": str(file_path),
                            "saved": True,
                            "error": "",
                            "sha256": _sha256_file(file_path),
                        }
                        for file_path in sorted(files, key=lambda p: p.name.lower())
                    ]
                    if not attachments:
                        continue

                    normalized_record = {
                        "type": record_dir.name,
                        "attachment_count": len(attachments),
                        "downloaded_attachments": attachments,
                    }
                    tab_payload["records"].append(normalized_record)
                    tab_payload["tables"].append(
                        {
                            "table_index": len(tab_payload["tables"]),
                            "columns": [],
                            "records": [normalized_record],
                        }
                    )

            has_tab_records = any(
                bool((tab_payload or {}).get("records"))
                for tab_payload in tabs.values()
                if isinstance(tab_payload, dict)
            )
            if not has_tab_records:
                # Fallback for non-tabbed local imports.
                case_files = [p for p in case_dir.rglob("*") if p.is_file()]
                if case_files:
                    attachments = [
                        {
                            "name": file_path.name,
                            "path": str(file_path),
                            "saved": True,
                            "error": "",
                            "sha256": _sha256_file(file_path),
                        }
                        for file_path in sorted(case_files, key=lambda p: p.name.lower())
                    ]
                    imported_record = {
                        "type": "Imported Local Files",
                        "attachment_count": len(attachments),
                        "downloaded_attachments": attachments,
                    }
                    notices_tab_payload = {
                        "columns": [],
                        "records": [imported_record],
                        "tables": [
                            {
                                "table_index": 0,
                                "columns": [],
                                "records": [imported_record],
                            }
                        ],
                    }
                    tabs["NOTICES"] = notices_tab_payload

            has_tab_records = any(
                bool((tab_payload or {}).get("records"))
                for tab_payload in tabs.values()
                if isinstance(tab_payload, dict)
            )
            if not has_tab_records:
                continue

            manifest["cases"].append(
                {
                    "case_id": case_dir.name,
                    "case_dir": str(case_dir),
                    "financial_year": fy_dir.name,
                    "gstin": gstin,
                    "created_on": "",
                    "tax_periods": "",
                    "case_status": "Imported (local files)",
                    "notice_type": "Imported",
                    "docket_type": "full",
                    "metadata": {},
                    "source_entries": [],
                    "tabs": tabs,
                }
            )

    manifest["notice_history_count"] = len(manifest["cases"])
    return manifest


def load_manifest(path: Path) -> Dict[str, Any]:
    if not path.exists():
        return {"version": 2, "synced_at": "", "cases": []}
    try:
        # Use utf-8-sig so legacy/migrated manifests saved with BOM still parse.
        manifest = json.loads(path.read_text(encoding="utf-8-sig"))
        cases = list(manifest.get("cases") or [])
        for case_data in cases:
            tabs = dict(case_data.get("tabs") or {})
            normalized_tabs: Dict[str, Dict[str, Any]] = {}
            for tab_name, tab_data in tabs.items():
                if isinstance(tab_data, list):
                    # v1 compatibility
                    normalized_tabs[tab_name] = {
                        "columns": [],
                        "records": list(tab_data),
                        "tables": [{"table_index": 0, "columns": [], "records": list(tab_data)}],
                    }
                elif isinstance(tab_data, dict):
                    records = list(tab_data.get("records") or [])
                    tables = list(tab_data.get("tables") or [])
                    if not tables:
                        tables = [{"table_index": 0, "columns": list(tab_data.get("columns") or []), "records": records}]
                    normalized_tabs[tab_name] = {
                        "columns": list(tab_data.get("columns") or []),
                        "records": records,
                        "tables": tables,
                    }

            if not _has_tab_records(normalized_tabs):
                resolved_case_dir = _resolve_case_dir(case_data, path)
                if resolved_case_dir is not None:
                    scanned_tabs = _scan_tabs_from_case_dir(resolved_case_dir)
                    if _has_tab_records(scanned_tabs):
                        normalized_tabs = scanned_tabs

            case_data["tabs"] = normalized_tabs
            case_data.setdefault("metadata", {})
            case_data.setdefault("docket_type", "full")
            case_data.setdefault("notice_type", "")
        manifest["version"] = int(manifest.get("version") or 1)
        return manifest
    except Exception:
        logger.exception("Could not load notices manifest")
        return {"version": 2, "synced_at": "", "cases": []}


def _sha256_file(path: Path) -> str:
    if not path.exists() or not path.is_file():
        return ""
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def parse_date(raw: str) -> Optional[date]:
    raw = str(raw or "").strip()
    if not raw or raw.upper() in {"NA", "AS APPLICABLE*"}:
        return None
    for fmt in ("%d/%m/%Y", "%Y-%m-%d"):
        try:
            return datetime.strptime(raw, fmt).date()
        except Exception:
            continue
    return None


def status_tag(case_data: Dict[str, Any]) -> str:
    status = str(case_data.get("case_status") or "").lower()
    latest_due = None
    for entry in case_data.get("source_entries") or []:
        parsed = parse_date(entry.get("due_date", ""))
        if parsed and (latest_due is None or parsed > latest_due):
            latest_due = parsed
    if "drop" in status or "order" in status:
        return "resolved"
    if latest_due and latest_due < date.today():
        return "overdue"
    if latest_due and latest_due <= date.today() + timedelta(days=7):
        return "due_soon"
    return "pending"


def case_summary(manifest: Dict[str, Any]) -> Dict[str, int]:
    cases = list(manifest.get("cases") or [])
    counts = {
        "total": len(cases),
        "pending": 0,
        "due_soon": 0,
        "resolved": 0,
        "files": 0,
    }
    for case_data in cases:
        tag = status_tag(case_data)
        if tag == "resolved":
            counts["resolved"] += 1
        else:
            counts["pending"] += 1
        if tag == "due_soon":
            counts["due_soon"] += 1
        for tab_data in (case_data.get("tabs") or {}).values():
            records = tab_data.get("records") if isinstance(tab_data, dict) else tab_data
            for record in records or []:
                for attachment in record.get("downloaded_attachments") or []:
                    if attachment.get("saved"):
                        counts["files"] += 1
    return counts


def open_path(path: Path) -> None:
    try:
        os.startfile(str(path))
    except Exception:
        subprocess.Popen(["explorer", str(path)])
