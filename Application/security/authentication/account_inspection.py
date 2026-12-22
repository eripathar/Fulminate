"""Inspect accounts without opening the source through SQLite or migrating it."""
from __future__ import annotations

import shutil
import sqlite3
import tempfile
from contextlib import ExitStack, closing
from pathlib import Path
from types import SimpleNamespace

from Application.credentials.crypto import CredentialCipher, KeyStore
from Application.credentials.database_guard import validate_connection
from Application.security.windows_cleanup_os import stable_file
from Application.storage_cleanup import pinned_directory
from Application.storage_paths import check_no_links, private_directory


def inspect_existing(path: Path, store: KeyStore) -> tuple[bool, bool, bool]:
    """A private disposable copy includes committed WAL data, unlike immutable=1."""
    path = path.absolute()
    with ExitStack() as stack:
        stack.enter_context(pinned_directory(path.parent))
        check_no_links(path)
        stack.enter_context(stable_file(path))
        companions = [path.with_name(path.name + suffix) for suffix in ("-wal", "-shm", "-journal")]
        sources = [path]
        for companion in companions:
            check_no_links(companion)
            if companion.exists():
                stack.enter_context(stable_file(companion))
                sources.append(companion)
        # Restrict the empty directory before any account bytes are copied.
        with tempfile.TemporaryDirectory(prefix="fulminate-account-inspect-") as temporary:
            folder = private_directory(Path(temporary))
            for source in sources:
                shutil.copyfile(source, folder / source.name)
            with closing(sqlite3.connect(folder / path.name)) as connection:
                validate_connection(connection)
                state = connection.execute(
                    "SELECT key_version, database_id, encrypted_canary FROM credential_key_state WHERE is_active=1"
                ).fetchall()
                if len(state) != 1:
                    raise ValueError("Credential key metadata is missing or ambiguous.")
                version, database_id, canary = state[0]
                key = store.get(version)
                if not key:
                    raise ValueError("The credential key is unavailable.")
                CredentialCipher._validate_key(key)
                CredentialCipher._verify_canary(key.encode("ascii"), SimpleNamespace(
                    database_id=database_id, encrypted_canary=canary))
                columns = {row[1] for row in connection.execute("PRAGMA table_info(app_users)")}
                if "must_change_password" not in columns:
                    raise ValueError("Administrator recovery is required for this account schema.")
                has_admin = connection.execute("SELECT 1 FROM app_users WHERE role='admin' AND enabled=1 LIMIT 1").fetchone() is not None
                unsupported = connection.execute("SELECT 1 FROM app_users WHERE must_change_password=-1 LIMIT 1").fetchone() is not None
                interrupted = connection.execute("SELECT 1 FROM app_users WHERE must_change_password=2 LIMIT 1").fetchone() is not None
                return has_admin, unsupported, interrupted
