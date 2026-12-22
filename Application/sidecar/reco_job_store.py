from __future__ import annotations

import json
import shutil
import stat
from Application.storage_cleanup import remove_tree
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterable


SCHEMA_VERSION = 1
RESULT_FILE = "result.json"
MANIFEST_FILE = "manifest.json"
TERMINAL_STATES = {"done", "error", "stopped", "awaiting_input"}


def _utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _atomic_write_json(path: Path, payload: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(path.suffix + ".tmp")
    temporary.write_text(json.dumps(payload, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    temporary.replace(path)


def _file_identity(path: Path) -> list[int]:
    info = path.stat(follow_symlinks=False)
    if not stat.S_ISREG(info.st_mode) or not info.st_ino:
        raise ValueError("Could not identify the workbook for recovery.")
    return [info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns]


class RecoJobStore:
    def __init__(self, root: Path, *, download_root: Path | None = None) -> None:
        self.root = Path(root).resolve()
        self.download_root = Path(download_root).resolve() if download_root is not None else None

    def job_dir(self, job_id: str) -> Path:
        return self.root / str(job_id)

    def result_path(self, job_id: str) -> Path:
        return self.job_dir(job_id) / RESULT_FILE

    def create(self, job_id: str, base_dir: Path) -> Path:
        directory = self.job_dir(job_id)
        directory.mkdir(parents=True, exist_ok=False)
        manifest = {
            "schema_version": SCHEMA_VERSION,
            "job_id": str(job_id),
            "state": "running",
            "preserve_outputs": False,
            "base_dir": str(Path(base_dir).resolve()),
            "outputs": [],
            "created_at": _utc_now(),
            "updated_at": _utc_now(),
        }
        _atomic_write_json(directory / MANIFEST_FILE, manifest)
        return directory

    def load_manifest(self, job_id: str) -> dict[str, Any]:
        return self._read_manifest(self.job_dir(job_id) / MANIFEST_FILE)

    def update_manifest(self, job_id: str, **changes: Any) -> dict[str, Any]:
        path = self.job_dir(job_id) / MANIFEST_FILE
        manifest = self._read_manifest(path)
        manifest.update(changes)
        manifest["updated_at"] = _utc_now()
        _atomic_write_json(path, manifest)
        return manifest

    def register_output(
        self,
        job_id: str,
        output_path: Path,
        *,
        existed_before: bool | None = None,
        staged_workbook: Path | None = None,
    ) -> dict[str, Any]:
        manifest = self.load_manifest(job_id)
        root = Path(str(manifest["base_dir"]))
        resolved = self._resolve_beneath(root, output_path)
        relative = resolved.relative_to(root.resolve()).as_posix()
        outputs = list(manifest.get("outputs") or [])
        item = next((item for item in outputs if isinstance(item, dict) and str(item.get("path")) == relative), None)
        if item is None:
            item = {
                "path": relative,
                "existed_before": resolved.exists() if existed_before is None else bool(existed_before),
            }
            outputs.append(item)
        if staged_workbook is not None:
            # An earlier plain registration (Purchase Reco's output path) must not skip the ownership check.
            # Link and same-filesystem rename both retain the staged file's identity.
            item["file_identity"] = _file_identity(self._resolve_beneath(root, staged_workbook))
            # Older versions must leave this path alone if they cannot check ownership.
            item["existed_before"] = True
        return self.update_manifest(job_id, outputs=outputs)

    def write_result(self, job_id: str, payload: dict[str, Any]) -> Path:
        path = self.result_path(job_id)
        _atomic_write_json(path, payload)
        return path

    def load_result(self, job_id: str) -> dict[str, Any]:
        loaded = json.loads(self.result_path(job_id).read_text(encoding="utf-8"))
        if not isinstance(loaded, dict):
            raise ValueError("Reco result payload is invalid.")
        return loaded

    def mark_terminal(self, job_id: str, state: str, *, preserve_outputs: bool) -> None:
        self.update_manifest(job_id, state=str(state), preserve_outputs=bool(preserve_outputs))

    def cleanup_outputs(self, job_id: str) -> None:
        manifest = self.load_manifest(job_id)
        self._cleanup_manifest_outputs(manifest)

    def remove_runtime(self, job_id: str) -> None:
        remove_tree(self.job_dir(job_id), boundary=self.root, ignore_errors=True)

    def cleanup_shutdown(self, jobs: Iterable[tuple[str, str]]) -> None:
        for job_id, state in jobs:
            if state in {"error", "stopped"}:
                try:
                    self.cleanup_outputs(job_id)
                except Exception:
                    continue
            self.remove_runtime(job_id)

    def recover_startup(self) -> None:
        if not self.root.exists():
            self.root.mkdir(parents=True, exist_ok=True)
            return
        for directory in list(self.root.iterdir()):
            if not directory.is_dir():
                continue
            manifest_path = directory / MANIFEST_FILE
            try:
                manifest = self._read_manifest(manifest_path)
                is_preserved_terminal = (
                    str(manifest.get("state") or "") in TERMINAL_STATES
                    and bool(manifest.get("preserve_outputs"))
                )
                if not is_preserved_terminal:
                    self._cleanup_manifest_outputs(manifest)
            except Exception:
                # An invalid manifest must never authorize deleting an output.
                pass
            remove_tree(directory, boundary=self.root, ignore_errors=True)

    def prune(self, terminal_jobs: Iterable[tuple[str, float]], *, cutoff: float, cap: int) -> list[str]:
        ordered = sorted(terminal_jobs, key=lambda item: item[1])
        expired = [item for item in ordered if item[1] <= cutoff]
        survivors = [item for item in ordered if item[1] > cutoff]
        overflow = survivors[: max(0, len(survivors) - int(cap))]
        job_ids = [job_id for job_id, _timestamp in [*expired, *overflow]]
        for job_id in job_ids:
            self.remove_runtime(job_id)
        return job_ids

    @staticmethod
    def _read_manifest(path: Path) -> dict[str, Any]:
        loaded = json.loads(path.read_text(encoding="utf-8"))
        if not isinstance(loaded, dict) or int(loaded.get("schema_version") or 0) != SCHEMA_VERSION:
            raise ValueError("Reco cleanup manifest is invalid.")
        if not str(loaded.get("base_dir") or "").strip():
            raise ValueError("Reco cleanup manifest has no download root.")
        return loaded

    @staticmethod
    def _resolve_beneath(root: Path, candidate: Path) -> Path:
        from Application.storage_paths import check_no_links
        try:
            check_no_links(root)
            check_no_links(candidate)
        except ValueError:
            raise ValueError("Reco output path is outside the allowed download directory.") from None
        resolved_root = Path(root).resolve(strict=True)
        resolved_candidate = Path(candidate).resolve(strict=False)
        try:
            resolved_candidate.relative_to(resolved_root)
        except (ValueError, OSError) as exc:
            raise ValueError("Reco output path is outside the allowed download directory.") from exc
        return resolved_candidate

    def _cleanup_manifest_outputs(self, manifest: dict[str, Any]) -> None:
        root = Path(str(manifest["base_dir"]))
        if self.download_root is not None and root.resolve() != self.download_root:
            raise ValueError("Reco cleanup manifest belongs to another storage root.")
        for item in list(manifest.get("outputs") or []):
            if not isinstance(item, dict) or (item.get("existed_before") and "file_identity" not in item):
                continue
            raw_relative = str(item.get("path") or "").strip()
            if not raw_relative or Path(raw_relative).is_absolute():
                continue
            try:
                resolved = self._resolve_beneath(root, root / raw_relative)
                if "file_identity" in item and item["file_identity"] != _file_identity(resolved):
                    continue
                resolved.unlink(missing_ok=True)
            except Exception:
                continue
