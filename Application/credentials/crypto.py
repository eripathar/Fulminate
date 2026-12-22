from __future__ import annotations

import base64
import hashlib
import hmac
import json
import uuid
from typing import Protocol

from cryptography.fernet import Fernet, InvalidToken
from sqlalchemy import func, select, text

from Application.credentials.database import Client, ClientDatabase, ClientLogin, CredentialKeyState

ACTIVE_KEY_VERSION = "v1"
KEYRING_SERVICE = "Fulminate.ClientCredentials"


class CredentialError(RuntimeError):
    code = "CREDENTIAL_ERROR"


class CredentialRecoveryRequired(CredentialError):
    code = "CREDENTIAL_RECOVERY_REQUIRED"


class CredentialIntegrityError(CredentialError):
    code = "CREDENTIAL_INTEGRITY_ERROR"


class KeyStore(Protocol):
    def get(self, version: str) -> str | None: ...
    def set(self, version: str, value: str) -> None: ...
    def delete(self, version: str) -> None: ...


class SystemKeyStore:
    def delete(self, version: str) -> None:
        import keyring
        from keyring.errors import PasswordDeleteError

        try:
            keyring.delete_password(KEYRING_SERVICE, version)
        except PasswordDeleteError:
            # Backends use this exception for both absent entries and failures.
            if self.get(version) is not None:
                raise

    def get(self, version: str) -> str | None:
        import keyring

        return keyring.get_password(KEYRING_SERVICE, version)

    def set(self, version: str, value: str) -> None:
        import keyring

        keyring.set_password(KEYRING_SERVICE, version, value)


class CredentialCipher:
    def __init__(self, key_store: KeyStore | None = None) -> None:
        self.key_store = key_store or SystemKeyStore()
        self._key: bytes | None = None

    def initialize(self, database: ClientDatabase, *, recovery_key: str | None = None, fresh_confirmed: bool = False) -> None:
        from Application.credentials.database import resolve_client_database_path
        from Application.credentials.database_guard import validate_existing_database
        database_was_present = database.path.exists()
        if fresh_confirmed and database_was_present:
            raise CredentialRecoveryRequired("The account database already exists. Use local recovery.")
        if database_was_present:
            validate_existing_database(database.path)
            import sqlite3
            from contextlib import closing
            try:
                with closing(sqlite3.connect(database.path.as_uri() + "?mode=ro", uri=True)) as connection:
                    if connection.execute("SELECT 1 FROM credential_key_state WHERE is_active = 1 LIMIT 1").fetchone() is None:
                        raise CredentialRecoveryRequired("Credential key metadata is missing. Use local recovery or restore the original database.")
            except sqlite3.Error:
                raise CredentialRecoveryRequired("Credential key metadata cannot be read. Restore the original database.") from None
        elif database.path == resolve_client_database_path().expanduser().resolve():
            from Application.sidecar.config import resolve_app_root
            root = resolve_app_root()
            if any((root / name).exists() for name in ("app_settings.txt", "app_settings.json")):
                raise CredentialRecoveryRequired("The credential database is missing. Restore the original database.")
        # Never create a replacement database over an existing installation's key.
        # This check must precede schema initialization, which creates the file.
        if not database.path.exists():
            if self.key_store.get(ACTIVE_KEY_VERSION):
                raise CredentialRecoveryRequired(
                    "The credential database is missing. Restore the original database before starting Fulminate."
                )
            if database.path == resolve_client_database_path().expanduser().resolve():
                from Application.security.authentication.local_setup import confirm_fresh_install
                if not fresh_confirmed and not confirm_fresh_install():
                    raise CredentialRecoveryRequired("First-time setup was not confirmed.")
        if fresh_confirmed and not database_was_present:
            # Reserve the name exclusively so an existing database cannot be opened
            # or overwritten if the filesystem changes after the fresh check.
            try:
                with database.path.open("xb"):
                    pass
            except FileExistsError:
                raise CredentialRecoveryRequired("The account database already exists. Use local recovery.") from None
        database.initialize_schema()
        with database.session_factory.begin() as session:
            state = session.scalar(select(CredentialKeyState).where(CredentialKeyState.is_active == 1))
            if state is None:
                if database_was_present:
                    raise CredentialRecoveryRequired(
                        "Credential key metadata is missing. Use explicit local recovery or restore the original database."
                    )
                if self.key_store.get(ACTIVE_KEY_VERSION):
                    raise CredentialRecoveryRequired(
                        "Credential key metadata is missing. Restore the original database before continuing."
                    )
                existing_rows = int(session.scalar(select(func.count()).select_from(Client)) or 0)
                if existing_rows:
                    raise CredentialRecoveryRequired("Credential key metadata is missing from an initialized database.")
                encoded_key = recovery_key or Fernet.generate_key().decode("ascii")
                self._validate_key(encoded_key)
                self.key_store.set(ACTIVE_KEY_VERSION, encoded_key)
                database_id = f"db_{uuid.uuid4().hex}"
                state = CredentialKeyState(
                    key_version=ACTIVE_KEY_VERSION,
                    database_id=database_id,
                    encrypted_canary=self._encrypt_canary(encoded_key.encode("ascii"), database_id),
                    is_active=1,
                )
                session.add(state)
            encoded_key = self.key_store.get(state.key_version)
            if not encoded_key:
                raise CredentialRecoveryRequired("The credential recovery key is required for this database.")
            self._validate_key(encoded_key)
            key = encoded_key.encode("ascii")
            self._verify_canary(key, state)
            self._key = key

    def recover_interrupted_initialization(self, database: ClientDatabase) -> None:
        """Explicitly reuse an existing key for a verified account-free database."""
        from importlib import import_module
        from Application.credentials.database import Segment
        from Application.security.authentication.models import AppUser
        key = self.key_store.get(ACTIVE_KEY_VERSION)
        if key:
            self._validate_key(key)
        with database.session_factory.begin() as session:
            session.execute(text("BEGIN IMMEDIATE"))
            expected = set(import_module("Application.credentials.migrations.versions.0001_initial").STANDARD_SEGMENTS)
            segments = list(session.scalars(select(Segment)))
            if ({(item.display_name, item.normalized_key) for item in segments} != expected
                    or any(item.status != "active" or item.created_at != item.updated_at for item in segments)):
                raise CredentialRecoveryRequired("The segment catalog is not an untouched default catalog.")
            tables = session.execute(text("SELECT name FROM sqlite_master WHERE type='table'"))
            for (table,) in tables:
                if table in {"segments", "alembic_version", "sqlite_sequence"}:
                    continue
                escaped = table.replace('"', '""')
                if session.execute(text(f'SELECT 1 FROM "{escaped}" LIMIT 1')).first() is not None:
                    raise CredentialRecoveryRequired("The database is not an empty interrupted initialization.")
            if (session.scalar(select(CredentialKeyState.key_version).limit(1)) is not None
                    or session.scalar(select(Client.client_id).limit(1)) is not None
                    or session.scalar(select(ClientLogin.login_id).limit(1)) is not None
                    or session.scalar(select(AppUser.user_id).limit(1)) is not None):
                raise CredentialRecoveryRequired("The database is not an empty interrupted initialization.")
            if not key:
                if self.key_store.get(ACTIVE_KEY_VERSION):
                    raise CredentialRecoveryRequired("The credential key changed. Retry recovery.")
                key = Fernet.generate_key().decode("ascii")
                self.key_store.set(ACTIVE_KEY_VERSION, key)
            database_id = f"db_{uuid.uuid4().hex}"
            session.add(CredentialKeyState(key_version=ACTIVE_KEY_VERSION, database_id=database_id,
                encrypted_canary=self._encrypt_canary(key.encode("ascii"), database_id), is_active=1))

    @staticmethod
    def _validate_key(key: str) -> None:
        try:
            raw = base64.urlsafe_b64decode(key.encode("ascii"))
        except Exception as exc:
            raise CredentialRecoveryRequired("The supplied recovery key is invalid.") from exc
        if len(raw) != 32:
            raise CredentialRecoveryRequired("The supplied recovery key is invalid.")

    @staticmethod
    def _encrypt_canary(key: bytes, database_id: str) -> bytes:
        payload = json.dumps(
            {"database_id": database_id, "purpose": "credential-canary", "schema_version": 1},
            separators=(",", ":"),
            sort_keys=True,
        ).encode("utf-8")
        return Fernet(key).encrypt(payload)

    @staticmethod
    def _verify_canary(key: bytes, state: CredentialKeyState) -> None:
        try:
            payload = json.loads(Fernet(key).decrypt(state.encrypted_canary))
        except (InvalidToken, ValueError, TypeError, json.JSONDecodeError) as exc:
            raise CredentialRecoveryRequired("The recovery key does not belong to this credential database.") from exc
        if payload != {"database_id": state.database_id, "purpose": "credential-canary", "schema_version": 1}:
            raise CredentialIntegrityError("Credential database canary validation failed.")

    def _fernet(self) -> Fernet:
        if self._key is None:
            raise CredentialRecoveryRequired("Credential service has not been initialized.")
        return Fernet(self._key)

    def validate_database_canary(self, database: ClientDatabase) -> None:
        if self._key is None:
            raise CredentialRecoveryRequired("Credential service has not been initialized.")
        with database.session_factory() as session:
            state = session.scalar(select(CredentialKeyState).where(CredentialKeyState.is_active == 1))
            if state is None:
                raise CredentialIntegrityError("Credential database canary is missing.")
            self._verify_canary(self._key, state)

    def encrypt_password(self, *, client_id: str, login_id: str, portal_type: str, password: str) -> bytes:
        if not password:
            raise ValueError("Password cannot be empty.")
        envelope = json.dumps(
            {
                "client_id": client_id,
                "login_id": login_id,
                "password": password,
                "portal_type": portal_type,
                "schema_version": 1,
            },
            ensure_ascii=False,
            separators=(",", ":"),
            sort_keys=True,
        ).encode("utf-8")
        return self._fernet().encrypt(envelope)

    def decrypt_password(self, login: ClientLogin) -> str:
        try:
            envelope = json.loads(self._fernet().decrypt(login.encrypted_password))
        except (InvalidToken, UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise CredentialIntegrityError("Stored credential authentication failed.") from exc
        expected = {
            "client_id": login.client_id,
            "login_id": login.login_id,
            "portal_type": login.portal_type,
            "schema_version": 1,
        }
        if any(envelope.get(key) != value for key, value in expected.items()) or not envelope.get("password"):
            raise CredentialIntegrityError("Stored credential identity binding failed.")
        return str(envelope["password"])

    def confirmation_token(self, payload: dict) -> str:
        canonical = json.dumps(payload, separators=(",", ":"), sort_keys=True).encode("utf-8")
        secret = base64.urlsafe_b64decode(self._key or b"")
        return hmac.new(secret, canonical, hashlib.sha256).hexdigest()
