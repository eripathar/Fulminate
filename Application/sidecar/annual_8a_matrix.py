"""Annual Table 8A status for the extended downloads matrix."""
from pathlib import Path

from Application.path_layout import table8a_dir
from Application.sidecar.notice_paths import _has_reparse_or_symlink

TABLE8A_COLUMN = "table8a"
SUPPORTED_DOWNLOAD_FY = "2025-26"


def add_table8a_column(matrix: dict, client_dir: Path) -> dict:
    root = client_dir.resolve()
    matrix["groups"].append({"group_label": "Table 8A", "columns": [
        {"key": TABLE8A_COLUMN, "label": "Annual", "actionable": True, "visible": True, "phase": "Annual"}
    ]})
    for year in matrix["financial_years"]:
        fy = year["fy"]
        folder = table8a_dir(root.parent, root.name, fy)
        files = []
        # Do not follow a redirected folder or individual file outside this client.
        if not _has_reparse_or_symlink(root, folder) and folder.resolve().is_relative_to(root) and folder.is_dir():
            for path in sorted(folder.iterdir()):
                if path.suffix.lower() not in {".xlsx", ".xls", ".zip"} or not path.is_file():
                    continue
                if _has_reparse_or_symlink(root, path) or not path.resolve().is_relative_to(folder.resolve()):
                    continue
                files.append({"file_name": path.name, "file_path": "", "file_size_bytes": path.stat().st_size,
                              "health_state": "unknown", "last_seen_at": None, "deleted_at": None})
        available = bool(files)
        actionable = fy == SUPPORTED_DOWNLOAD_FY
        year["annual_cells"] = {TABLE8A_COLUMN: {
            "state": "available" if available else "missing", "actionable": actionable,
            "disabled": not actionable, "selected": False,
            "phase": "Annual" if actionable else "Download unavailable for this year",
            "meta": {"file_count": len(files), "files": files} if files else None,
        }}
    return matrix
