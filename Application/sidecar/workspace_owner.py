"""Exclusive workspace ownership; a marker alone is never evidence of ownership."""
from __future__ import annotations

import json
import os
import secrets
import hashlib
from pathlib import Path

from Application.sidecar.runtime_locator import _restrict_to_current_user

# Strong references intentionally retain OS handles until interpreter/process
# exit, including while untracked thread-pool writers finish after ASGI shutdown.
_PROCESS_OWNERS: list["WorkspaceOwner"] = []


def retain_until_process_exit(owner: "WorkspaceOwner") -> None:
    if owner not in _PROCESS_OWNERS:
        _PROCESS_OWNERS.append(owner)


class WorkspaceBusy(RuntimeError):
    def __init__(self) -> None:
        super().__init__("Fulminate is already running for this workspace.")


def canonical_key(root: Path) -> str:
    return hashlib.sha256(os.path.normcase(str(root.resolve())).encode("utf-8")).hexdigest()


class WorkspaceOwner:
    def __init__(self, root: Path, *, credential_guard: bool = False) -> None:
        self.root = root.resolve()
        self.path = self.root / ".fulminate-owner.json"
        self.generation = secrets.token_hex(16)
        self.token = secrets.token_hex(32)
        self.stream = None
        self.credential_guard = credential_guard
        self.shared = None
        self.workspace_key = canonical_key(self.root)
        self.resource_key = ""

    def __enter__(self):
        if self.stream is not None:
            raise RuntimeError("Workspace ownership cannot be entered twice.")
        stream = (self.root / ".fulminate-workspace.lock").open("a+b")
        try:
            stream.seek(0, os.SEEK_END)
            if not stream.tell():
                stream.write(b"0")
                stream.flush()
            stream.seek(0)
            if os.name == "nt":
                import msvcrt
                msvcrt.locking(stream.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl
                fcntl.flock(stream.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            stream.close()
            raise WorkspaceBusy() from None
        self.stream = stream
        if self.credential_guard:
            from Application.credentials.database import resolve_client_database_path
            shared_root = resolve_client_database_path().parent
            shared_root.mkdir(parents=True, exist_ok=True)
            self.resource_key = canonical_key(shared_root)
            if self.resource_key == self.workspace_key:
                return self  # One physical directory needs one exclusive handle.
            self.shared = WorkspaceOwner(shared_root)
            self.shared.generation = self.generation
            self.shared.token = self.token
            try:
                self.shared.__enter__()
            except BaseException:
                stream.close()
                self.stream = None
                self.shared = None
                raise
        return self

    def publish(self, base_url: str) -> None:
        from Application.sidecar.process_identity import process_stamp
        from Application.sidecar.config import local_caller_type

        payload = {
            "generation": self.generation, "token": self.token,
            "base_url": base_url, "pid": os.getpid(),
            "created": process_stamp(os.getpid()),
            "mode": local_caller_type(),
            "workspace": self.workspace_key, "resource": self.resource_key,
        }
        self._publish_payload(payload)
        if self.shared is not None:
            self.shared._publish_payload(payload)

    def _publish_payload(self, payload: dict) -> None:
        # Create with exclusive permissions before writing any control secret.
        temporary = self.path.with_name(f".owner-{self.generation}.tmp")
        try:
            with temporary.open("x", encoding="utf-8") as stream:
                _restrict_to_current_user(temporary)
                json.dump(payload, stream)
            os.replace(temporary, self.path)
            _restrict_to_current_user(self.path)
        finally:
            temporary.unlink(missing_ok=True)

    def __exit__(self, *_):
        try:
            if self.path.exists():
                data = json.loads(self.path.read_text(encoding="utf-8"))
                if data.get("generation") == self.generation:
                    self.path.unlink(missing_ok=True)
        except (OSError, ValueError):
            pass
        finally:
            if self.shared is not None:
                self.shared.__exit__()
                self.shared = None
            if self.stream is not None:
                self.stream.close()  # OS releases ownership even after a crash.
                self.stream = None
