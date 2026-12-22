from __future__ import annotations

import hmac
import re
import uuid
from dataclasses import dataclass
from functools import lru_cache

from sqlalchemy import delete, func, select, update
from sqlalchemy.exc import IntegrityError

from Application.business_rules.gstin_rules import validate_gstin
from Application.business_rules.gstin_validation import validate_pan
from Application.credentials.database import (
    Client,
    ClientDatabase,
    ClientLogin,
    ClientSegment,
    LoginJob,
    Segment,
    utc_now,
)
from Application.credentials.crypto import (
    ACTIVE_KEY_VERSION,
    CredentialCipher,
    CredentialError,
    KeyStore,
)

PORTAL_IDENTIFIERS = {"GST": "GSTIN", "IT": "PAN", "TDS": "TAN"}
TAN_PATTERN = re.compile(r"^[A-Z]{4}[0-9]{5}[A-Z]$")
SEGMENT_KEY_PATTERN = re.compile(r"[^a-z0-9]+")
class StaleRecordVersion(CredentialError):
    code = "STALE_RECORD_VERSION"
class DuplicateConfirmationRequired(CredentialError):
    code = "DUPLICATE_CONFIRMATION_REQUIRED"

    def __init__(self, warnings: list[str], confirmation_token: str, confirmation_key: str) -> None:
        super().__init__("Duplicate identifiers require explicit confirmation.")
        self.warnings = warnings
        self.confirmation_token = confirmation_token
        self.confirmation_key = confirmation_key
@dataclass(frozen=True)
class CredentialLease:
    client_id: str
    login_id: str
    portal_type: str
    username: str
    password: str
    record_version: int
def _new_id(prefix: str) -> str:
    return f"{prefix}_{uuid.uuid4().hex}"
def normalize_segment_key(value: object) -> str:
    return SEGMENT_KEY_PATTERN.sub("-", str(value or "").strip().lower()).strip("-")
def _validate_identifier(portal_type: str, identifier_value: str) -> None:
    if portal_type == "GST":
        result = validate_gstin(identifier_value)
        if not result.is_valid:
            raise ValueError(result.message)
    elif portal_type == "IT":
        if not validate_pan(identifier_value).is_valid:
            raise ValueError("Enter a valid PAN.")
    elif portal_type == "TDS" and not TAN_PATTERN.fullmatch(identifier_value):
        raise ValueError("Enter a valid TAN.")
class CredentialService:
    def __init__(self, database: ClientDatabase | None = None, key_store: KeyStore | None = None) -> None:
        self.database = database or ClientDatabase()
        self.cipher = CredentialCipher(key_store)

    def initialize(self, *, recovery_key: str | None = None, fresh_confirmed: bool = False) -> None:
        self.cipher.initialize(self.database, recovery_key=recovery_key, fresh_confirmed=fresh_confirmed)
        self.database.mark_interrupted_jobs()

    def backup_to(self, destination) -> None:
        path = self.database.backup_to(destination)
        self.cipher.validate_database_canary(ClientDatabase(path))

    def create_client(self, *, name: str, mobile: str = "", email: str = "", client_id: str | None = None) -> str:
        resolved_id = str(client_id or _new_id("cl")).strip()
        if not re.fullmatch(r"cl_[0-9a-f]{32}", resolved_id):
            raise ValueError("Client ID must use the cl_<uuidhex> format.")
        if not name.strip():
            raise ValueError("Name is required.")
        with self.database.session_factory.begin() as session:
            session.add(Client(client_id=resolved_id, name=name.strip(), mobile=mobile.strip(), email=email.strip()))
        return resolved_id

    def create_client_bundle(
        self,
        *,
        name: str,
        portals: list[dict],
        mobile: str = "",
        email: str = "",
        client_id: str | None = None,
        segments: list[str] | None = None,
        confirmations: dict[str, str] | None = None,
    ) -> str:
        resolved_id = str(client_id or _new_id("cl")).strip()
        if not re.fullmatch(r"cl_[0-9a-f]{32}", resolved_id) or not name.strip():
            raise ValueError("A valid client ID and name are required.")
        confirmations = confirmations or {}
        with self.database.session_factory.begin() as session:
            session.add(Client(client_id=resolved_id, name=name.strip(), mobile=mobile.strip(), email=email.strip()))
            session.flush()
            for item in portals:
                portal = str(item["portal_type"]).upper()
                username = str(item["username"]).strip()
                password = str(item["password"])
                identifier = str(item["identifier_value"]).strip().upper()
                _validate_identifier(portal, identifier)
                warnings = self._duplicate_warnings(
                    session, username=username, identifier_value=identifier, client_id=resolved_id
                )
                payload = {"client_id": resolved_id, "identifier": identifier, "portal": portal, "username": username}
                expected = self._confirmation_token(payload)
                if warnings and not hmac.compare_digest(confirmations.get(portal, ""), expected):
                    raise DuplicateConfirmationRequired(warnings, expected, portal)
                login_id = _new_id("login")
                session.add(ClientLogin(
                    login_id=login_id, client_id=resolved_id, portal_type=portal, username=username,
                    encrypted_password=self.cipher.encrypt_password(
                        client_id=resolved_id, login_id=login_id, portal_type=portal, password=password
                    ),
                    identifier_type=PORTAL_IDENTIFIERS[portal], identifier_value=identifier,
                    key_version=ACTIVE_KEY_VERSION,
                ))
            self._replace_client_segments(session, resolved_id, segments or [])
        return resolved_id

    def update_client(self, client_id: str, *, expected_record_version: int, **changes: str) -> dict:
        segments = changes.pop("segments", None)
        if segments is not None and not isinstance(segments, list):
            raise ValueError("Segments must be a list of names.")
        allowed = {key: str(value).strip() for key, value in changes.items() if key in {"name", "mobile", "email", "status"}}
        if "name" in allowed and not allowed["name"]:
            raise ValueError("Name is required.")
        allowed.update(updated_at=utc_now(), record_version=Client.record_version + 1)
        with self.database.session_factory.begin() as session:
            result = session.execute(
                update(Client)
                .where(Client.client_id == client_id, Client.record_version == expected_record_version)
                .values(**allowed)
            )
            if result.rowcount != 1:
                if session.get(Client, client_id) is None:
                    raise KeyError(client_id)
                raise StaleRecordVersion("Client changed after it was loaded.")
            if segments is not None:
                self._replace_client_segments(session, client_id, list(segments))
        return self.get_client(client_id)

    @staticmethod
    def _replace_client_segments(session, client_id: str, names: list[str]) -> None:
        normalized = [(name.strip(), normalize_segment_key(name)) for name in names if normalize_segment_key(name)]
        unique = dict((key, display) for display, key in normalized)
        segment_ids: list[str] = []
        for key, display in unique.items():
            segment = session.scalar(select(Segment).where(Segment.normalized_key == key))
            if segment is None:
                segment = Segment(segment_id=_new_id("segment"), display_name=display, normalized_key=key)
                session.add(segment)
                session.flush()
            segment_ids.append(segment.segment_id)
        session.execute(delete(ClientSegment).where(ClientSegment.client_id == client_id))
        session.add_all(ClientSegment(client_id=client_id, segment_id=segment_id) for segment_id in segment_ids)

    def _duplicate_warnings(self, session, *, username: str, identifier_value: str, client_id: str) -> list[str]:
        rows = session.scalars(
            select(ClientLogin).where(
                ClientLogin.client_id != client_id,
                (ClientLogin.username == username) | (ClientLogin.identifier_value == identifier_value),
            )
        ).all()
        warnings: list[str] = []
        if any(row.username == username for row in rows):
            warnings.append("DUPLICATE_PORTAL_USERNAME")
        if any(row.identifier_value == identifier_value for row in rows):
            warnings.append("DUPLICATE_PORTAL_IDENTIFIER")
        return warnings

    def _confirmation_token(self, payload: dict) -> str:
        return self.cipher.confirmation_token(payload)

    def add_login(
        self,
        *,
        client_id: str,
        portal_type: str,
        username: str,
        password: str,
        identifier_value: str,
        confirmation_token: str = "",
    ) -> str:
        portal = portal_type.strip().upper()
        if portal not in PORTAL_IDENTIFIERS:
            raise ValueError("Unsupported portal type.")
        username = username.strip()
        identifier = identifier_value.strip().upper()
        if not username or not password or not identifier:
            raise ValueError(f"{portal} username, password, and identifier are required.")
        _validate_identifier(portal, identifier)
        login_id = _new_id("login")
        payload = {"client_id": client_id, "identifier": identifier, "portal": portal, "username": username}
        with self.database.session_factory.begin() as session:
            if session.get(Client, client_id) is None:
                raise KeyError(client_id)
            warnings = self._duplicate_warnings(
                session, username=username, identifier_value=identifier, client_id=client_id
            )
            expected_confirmation = self._confirmation_token(payload)
            if warnings and not hmac.compare_digest(confirmation_token, expected_confirmation):
                raise DuplicateConfirmationRequired(warnings, expected_confirmation, portal)
            login = ClientLogin(
                login_id=login_id,
                client_id=client_id,
                portal_type=portal,
                username=username,
                encrypted_password=self.cipher.encrypt_password(
                    client_id=client_id, login_id=login_id, portal_type=portal, password=password
                ),
                identifier_type=PORTAL_IDENTIFIERS[portal],
                identifier_value=identifier,
                key_version=ACTIVE_KEY_VERSION,
            )
            session.add(login)
            try:
                session.flush()
            except IntegrityError as exc:
                raise ValueError(f"Client already has a {portal} login.") from exc
        return login_id

    def acquire_lease(self, login_id: str) -> CredentialLease:
        with self.database.session_factory() as session:
            login = session.get(ClientLogin, login_id)
            if login is None or login.status != "active":
                raise KeyError(login_id)
            return CredentialLease(
                client_id=login.client_id,
                login_id=login.login_id,
                portal_type=login.portal_type,
                username=login.username,
                password=self.cipher.decrypt_password(login),
                record_version=login.record_version,
            )

    def reveal_password(self, login_id: str) -> str:
        return self.acquire_lease(login_id).password

    def update_login(
        self,
        login_id: str,
        *,
        expected_record_version: int,
        username: str | None = None,
        identifier_value: str | None = None,
        password: str | None = None,
        confirmation_token: str = "",
    ) -> dict:
        if password == "":
            raise ValueError("Password cannot be empty.")
        with self.database.session_factory.begin() as session:
            login = session.get(ClientLogin, login_id)
            if login is None:
                raise KeyError(login_id)
            active = session.scalar(
                select(LoginJob.job_id).where(LoginJob.login_id == login_id, LoginJob.state.in_(("running", "retrying")))
            )
            if active:
                raise CredentialError("Credential changes are blocked while credentials are being submitted.")
            next_username = username.strip() if username is not None else login.username
            next_identifier = identifier_value.strip().upper() if identifier_value is not None else login.identifier_value
            _validate_identifier(login.portal_type, next_identifier)
            if not next_username:
                raise ValueError("Username cannot be empty.")
            warnings = self._duplicate_warnings(
                session, username=next_username, identifier_value=next_identifier, client_id=login.client_id
            )
            confirmation_payload = {
                "client_id": login.client_id, "identifier": next_identifier,
                "portal": login.portal_type, "username": next_username,
            }
            if warnings and not hmac.compare_digest(confirmation_token, self._confirmation_token(confirmation_payload)):
                raise DuplicateConfirmationRequired(
                    warnings, self._confirmation_token(confirmation_payload), login.portal_type
                )
            values = {"username": next_username, "identifier_value": next_identifier, "updated_at": utc_now()}
            if password is not None:
                values["encrypted_password"] = self.cipher.encrypt_password(
                    client_id=login.client_id,
                    login_id=login.login_id,
                    portal_type=login.portal_type,
                    password=password,
                )
                values["password_updated_at"] = utc_now()
            values["record_version"] = ClientLogin.record_version + 1
            result = session.execute(
                update(ClientLogin)
                .where(ClientLogin.login_id == login_id, ClientLogin.record_version == expected_record_version)
                .values(**values)
            )
            if result.rowcount != 1:
                raise StaleRecordVersion("Login changed after it was loaded.")
        return self.get_login(login_id)

    def disable_login(self, login_id: str, *, expected_record_version: int) -> dict:
        with self.database.session_factory.begin() as session:
            result = session.execute(
                update(ClientLogin)
                .where(ClientLogin.login_id == login_id, ClientLogin.record_version == expected_record_version)
                .values(status="disabled", record_version=ClientLogin.record_version + 1, updated_at=utc_now())
            )
            if result.rowcount != 1:
                if session.get(ClientLogin, login_id) is None:
                    raise KeyError(login_id)
                raise StaleRecordVersion("Login changed after it was loaded.")
        return self.get_login(login_id)

    def set_client_segments(self, client_id: str, names: list[str], *, expected_record_version: int) -> dict:
        with self.database.session_factory.begin() as session:
            changed = session.execute(
                update(Client)
                .where(Client.client_id == client_id, Client.record_version == expected_record_version)
                .values(record_version=Client.record_version + 1, updated_at=utc_now())
            )
            if changed.rowcount != 1:
                if session.get(Client, client_id) is None:
                    raise KeyError(client_id)
                raise StaleRecordVersion("Client changed after it was loaded.")
            self._replace_client_segments(session, client_id, names)
        return self.get_client(client_id)

    def list_segments(self) -> list[dict]:
        with self.database.session_factory() as session:
            rows = session.execute(
                select(Segment.segment_id, Segment.display_name, func.count(ClientSegment.client_id).label("member_count"))
                .outerjoin(ClientSegment, ClientSegment.segment_id == Segment.segment_id)
                .where(Segment.status == "active")
                .group_by(Segment.segment_id, Segment.display_name)
                .order_by(func.count(ClientSegment.client_id).desc(), func.lower(Segment.display_name))
            ).all()
        return [
            {"segment_id": segment_id, "display_name": display_name, "member_count": int(member_count)}
            for segment_id, display_name, member_count in rows
        ]

    def create_segment(self, display_name: str) -> dict:
        display = str(display_name or "").strip()
        key = normalize_segment_key(display)
        if not key:
            raise ValueError("Enter a segment name.")
        if len(display) > 64:
            raise ValueError("Segment names must be 64 characters or fewer.")
        with self.database.session_factory.begin() as session:
            segment = session.scalar(select(Segment).where(Segment.normalized_key == key))
            created = segment is None
            if segment is None:
                segment = Segment(segment_id=_new_id("segment"), display_name=display, normalized_key=key)
                session.add(segment)
                session.flush()
            elif segment.status != "active":
                segment.status = "active"
                segment.updated_at = utc_now()
            member_count = int(session.scalar(
                select(func.count()).select_from(ClientSegment).where(ClientSegment.segment_id == segment.segment_id)
            ) or 0)
            result = {
                "segment_id": segment.segment_id,
                "display_name": segment.display_name,
                "member_count": member_count,
                "created": created,
            }
        return result

    def rename_segment(self, segment_id: str, display_name: str) -> dict:
        display = str(display_name or "").strip()
        key = normalize_segment_key(display)
        if not key:
            raise ValueError("Enter a segment name.")
        if len(display) > 64:
            raise ValueError("Segment names must be 64 characters or fewer.")
        with self.database.session_factory.begin() as session:
            segment = session.get(Segment, segment_id)
            if segment is None:
                raise KeyError(segment_id)
            duplicate = session.scalar(
                select(Segment).where(Segment.normalized_key == key, Segment.segment_id != segment_id)
            )
            if duplicate is not None:
                raise ValueError("A segment with this name already exists.")
            segment.display_name = display
            segment.normalized_key = key
            segment.updated_at = utc_now()
            member_count = int(session.scalar(
                select(func.count()).select_from(ClientSegment).where(ClientSegment.segment_id == segment_id)
            ) or 0)
            result = {
                "segment_id": segment.segment_id,
                "display_name": segment.display_name,
                "member_count": member_count,
            }
        return result

    def delete_segment(self, segment_id: str) -> None:
        with self.database.session_factory.begin() as session:
            segment = session.get(Segment, segment_id)
            if segment is None:
                raise KeyError(segment_id)
            client_ids = list(session.scalars(
                select(ClientSegment.client_id).where(ClientSegment.segment_id == segment_id)
            ))
            if client_ids:
                session.execute(
                    update(Client)
                    .where(Client.client_id.in_(client_ids))
                    .values(record_version=Client.record_version + 1, updated_at=utc_now())
                )
            session.delete(segment)

    def list_segment_summaries(self) -> list[dict]:
        """Return safe immutable segment identities for schedule targeting."""
        with self.database.session_factory() as session:
            rows = session.execute(
                select(
                    Segment.segment_id,
                    Segment.display_name,
                    ClientSegment.client_id,
                )
                .outerjoin(ClientSegment, ClientSegment.segment_id == Segment.segment_id)
                .where(Segment.status == "active")
                .order_by(Segment.normalized_key, ClientSegment.client_id)
            ).all()
        summaries: dict[str, dict] = {}
        for segment_id, display_name, client_id in rows:
            item = summaries.setdefault(
                str(segment_id),
                {"segment_id": str(segment_id), "segment": str(display_name), "member_count": 0},
            )
            if client_id:
                item["member_count"] += 1
        return list(summaries.values())

    def list_segment_member_ids(self, segment_id: str) -> list[str]:
        with self.database.session_factory() as session:
            segment = session.scalar(
                select(Segment).where(
                    Segment.segment_id == segment_id,
                    Segment.status == "active",
                )
            )
            if segment is None:
                raise KeyError(segment_id)
            return list(
                session.scalars(
                    select(Client.client_id)
                    .join(ClientSegment, ClientSegment.client_id == Client.client_id)
                    .where(
                        ClientSegment.segment_id == segment_id,
                        Client.status == "active",
                    )
                    .order_by(Client.name, Client.client_id)
                ).all()
            )

    @staticmethod
    def _login_metadata(login: ClientLogin) -> dict:
        return {
            "login_id": login.login_id,
            "portal_type": login.portal_type,
            "username": login.username,
            "identifier_type": login.identifier_type,
            "identifier_value": login.identifier_value,
            "status": login.status,
            "has_password": bool(login.encrypted_password),
            "record_version": login.record_version,
            "password_updated_at": login.password_updated_at.isoformat(),
            "last_successful_login_at": login.last_successful_login_at.isoformat() if login.last_successful_login_at else None,
        }

    def get_login(self, login_id: str) -> dict:
        with self.database.session_factory() as session:
            login = session.get(ClientLogin, login_id)
            if login is None:
                raise KeyError(login_id)
            return self._login_metadata(login)

    def get_client(self, client_id: str) -> dict:
        with self.database.session_factory() as session:
            client = session.get(Client, client_id)
            if client is None:
                raise KeyError(client_id)
            logins = session.scalars(
                select(ClientLogin).where(ClientLogin.client_id == client_id).order_by(ClientLogin.portal_type)
            ).all()
            segments = session.scalars(
                select(Segment.display_name)
                .join(ClientSegment, ClientSegment.segment_id == Segment.segment_id)
                .where(ClientSegment.client_id == client_id, Segment.status == "active")
                .order_by(Segment.normalized_key)
            ).all()
            return {
                "client_id": client.client_id,
                "name": client.name,
                "mobile": client.mobile,
                "email": client.email,
                "status": client.status,
                "record_version": client.record_version,
                "segments": list(segments),
                "logins": [self._login_metadata(login) for login in logins],
            }

    def list_clients(self, *, portal_type: str | None = None, segment: str | None = None) -> list[dict]:
        with self.database.session_factory() as session:
            statement = select(Client.client_id).where(Client.status == "active").order_by(Client.name, Client.client_id)
            if portal_type:
                statement = statement.join(ClientLogin).where(
                    ClientLogin.portal_type == portal_type.strip().upper(), ClientLogin.status == "active"
                )
            if segment:
                statement = statement.join(ClientSegment).join(Segment).where(
                    Segment.normalized_key == normalize_segment_key(segment), Segment.status == "active"
                )
            ids = session.scalars(statement).unique().all()
        return [self.get_client(client_id) for client_id in ids]


@lru_cache(maxsize=1)
def get_credential_service() -> CredentialService:
    service = CredentialService()
    service.initialize()
    return service
