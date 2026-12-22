"""Local process ownership; database adapters do not depend on this guard."""
from __future__ import annotations

import os
from pathlib import Path


class IndexOwner:
    def __init__(self, download_root: Path) -> None:
        self.path = Path(download_root) / ".file_index_owner.lock"
        self.stream = None

    def acquire(self) -> None:
        if self.stream is not None:
            return
        self.path.parent.mkdir(parents=True, exist_ok=True)
        stream = self.path.open("a+b")
        stream.seek(0, os.SEEK_END)
        if stream.tell() == 0:
            stream.write(b"0")
            stream.flush()
        stream.seek(0)
        try:
            if os.name == "nt":
                import msvcrt
                msvcrt.locking(stream.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl
                fcntl.flock(stream.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError as exc:
            stream.close()
            raise RuntimeError("Another Fulminate backend owns this Downloads location. Close it before starting this backend.") from exc
        self.stream = stream

    def release(self) -> None:
        stream, self.stream = self.stream, None
        if stream is None:
            return
        try:
            stream.seek(0)
            if os.name == "nt":
                import msvcrt
                msvcrt.locking(stream.fileno(), msvcrt.LK_UNLCK, 1)
            else:
                import fcntl
                fcntl.flock(stream.fileno(), fcntl.LOCK_UN)
        finally:
            stream.close()
