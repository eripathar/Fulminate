"""Validate the configured log destination before desktop sidecar launch."""
from pathlib import Path
import json
import sys

from Application.storage_paths import checked_path, private_directory
from Application.storage_setup import identity


def launcher_logs(app_root: Path) -> Path | None:
    try:
        file = app_root / "app_settings.txt"
        if not file.exists():
            return None
        settings = json.loads(file.read_text(encoding="utf-8-sig"))
        raw = settings.get("storage_root") or settings.get("storage root")
        workspace = settings.get("workspace_id") or settings.get("workspace id")
        if not raw or not workspace:
            return None
        root = Path(raw)
        if not root.is_absolute() or not root.is_dir():
            return None
        from Application.storage_cleanup import pinned_directory
        with pinned_directory(root):
            identity(root, workspace)
            return private_directory(checked_path(root, "Logs", "launcher"))
    except (OSError, ValueError, TypeError):
        return None


if __name__ == "__main__":
    path = launcher_logs(Path(sys.argv[1]))
    if path is not None:
        print(path)
