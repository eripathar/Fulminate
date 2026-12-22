"""Remove only abandoned private transfer directories at sidecar startup."""
import re
import shutil
from Application.storage_cleanup import remove_tree
from pathlib import Path
from Application.business_workflows.private_destinations import checked_destination


def cleanup_abandoned_transfers(app_root: Path) -> None:
    from Application.storage_paths import storage_root, processing_temp
    app_root = storage_root(app_root)
    temp = app_root / "app_data" / "temp"
    for directory in (temp / "remote-inputs", temp / "remote-retained-inputs", app_root / "Downloads" / ".fulminate-import-staging"):
        root = checked_destination(app_root, directory)
        if not root.exists():
            continue
        for candidate in root.iterdir():
            if re.fullmatch(r"[a-f0-9]{32}", candidate.name):
                checked_destination(root, candidate)
                if candidate.is_dir():
                    remove_tree(candidate, boundary=root)
