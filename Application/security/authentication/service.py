"""Persistence for human accounts; HTTP callers must enforce admin authorization."""
from __future__ import annotations

import hashlib
import secrets
import time
from dataclasses import dataclass
from uuid import uuid4

from sqlalchemy import delete, select, text
from sqlalchemy.exc import IntegrityError

from Application.credentials.database import Client, ClientDatabase, ClientLogin, Segment
from Application.security.authentication.models import AppSession, AppUser, UserClientGrant, UserSegmentGrant
from Application.security.authentication.passwords import hash_password, validate_password, verify_password

SESSION_LIFETIME_SECONDS = 12 * 60 * 60
DEFAULT_ADMIN_USERNAME = "63N"
MANUAL_BOOTSTRAP_REQUIRED = (
    "Existing client data requires administrator setup. Run: "
    "python -m Application.security.authentication.bootstrap"
)
_DUMMY_HASH = hash_password("unused-timing-padding-password")


@dataclass(frozen=True)
class UserIdentity:
    user_id: str
    username: str
    role: str
    must_change_password: bool = False


def _identity(user: AppUser) -> UserIdentity:
    name = DEFAULT_ADMIN_USERNAME if user.username == _username(DEFAULT_ADMIN_USERNAME) else user.username
    return UserIdentity(user.user_id, name, user.role, user.must_change_password != 0)


def _username(value: str) -> str:
    name = str(value).strip().casefold()
    if not name or len(name) > 128 or any(character.isspace() or ord(character) < 32 for character in name):
        raise ValueError("Username must contain 1 to 128 characters without spaces.")
    return name


def _token_hash(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


class AuthService:
    def __init__(self, database: ClientDatabase) -> None:
        self.database = database

    def has_users(self) -> bool:
        with self.database.session_factory() as session:
            return session.scalar(select(AppUser.user_id).limit(1)) is not None

    def initialize_default_admin(self, *, allow_creation: bool = True) -> str | None:
        """Seed only an account-free database without clients or portal logins."""
        with self.database.session_factory.begin() as session:
            session.execute(text("BEGIN IMMEDIATE"))
            if session.scalar(select(AppUser.user_id).limit(1)) is not None:
                return
            if not allow_creation:
                raise ValueError(MANUAL_BOOTSTRAP_REQUIRED)
            if (session.scalar(select(Client.client_id).limit(1)) is not None
                    or session.scalar(select(ClientLogin.login_id).limit(1)) is not None):
                raise ValueError(MANUAL_BOOTSTRAP_REQUIRED)
            password = secrets.token_urlsafe(24)
            session.add(AppUser(
                user_id=uuid4().hex, username=_username(DEFAULT_ADMIN_USERNAME),
                password_hash=hash_password(password), role="admin", enabled=1,
                must_change_password=2,
            ))
            return password

    def confirm_initial_display(self, username: str = DEFAULT_ADMIN_USERNAME) -> None:
        with self.database.session_factory.begin() as session:
            session.execute(text("BEGIN IMMEDIATE"))
            user = session.scalar(select(AppUser).where(AppUser.username == _username(username)))
            if user is None or user.must_change_password != 2:
                raise ValueError("Administrator setup state changed.")
            user.must_change_password = 1

    def reset_admin_locally(self, username: str) -> str:
        with self.database.session_factory.begin() as session:
            session.execute(text("BEGIN IMMEDIATE"))
            user = session.scalar(select(AppUser).where(AppUser.username == _username(username), AppUser.role == "admin", AppUser.enabled == 1))
            if user is None or user.must_change_password == -1:
                raise ValueError("Administrator not found or account is unavailable.")
            password = secrets.token_urlsafe(24)
            user.password_hash = hash_password(password)
            user.must_change_password = 2
            session.execute(delete(AppSession).where(AppSession.user_id == user.user_id))
            return password

    def setup_pending(self) -> bool:
        with self.database.session_factory() as session:
            return session.scalar(select(AppUser.user_id).where(AppUser.must_change_password != 0).limit(1)) is not None

    def setup_requires_local_recovery(self) -> bool:
        with self.database.session_factory() as session:
            return session.scalar(select(AppUser.user_id).where(AppUser.must_change_password.in_((-1, 2))).limit(1)) is not None

    def change_initial_password(self, token: str, password: str, confirmation: str) -> None:
        validate_password(password)
        if password != confirmation:
            raise ValueError("Passwords do not match.")
        with self.database.session_factory.begin() as session:
            session.execute(text("BEGIN IMMEDIATE"))
            user = session.scalar(select(AppUser).join(AppSession, AppSession.user_id == AppUser.user_id).where(
                AppSession.token_hash == _token_hash(token), AppSession.expires_at > int(time.time()),
                AppUser.enabled == 1))
            if user is None or user.must_change_password != 1:
                raise ValueError("Password setup session is invalid.")
            if verify_password(password, user.password_hash):
                raise ValueError("Choose a different password.")
            user.password_hash = hash_password(password)
            user.must_change_password = 0
            session.execute(delete(AppSession).where(AppSession.user_id == user.user_id))

    def bootstrap_admin(self, username: str, password: str) -> UserIdentity:
        name, encoded = _username(username), hash_password(password)
        with self.database.session_factory.begin() as session:
            # Serialize the check and insert across processes, not only threads.
            session.execute(text("BEGIN IMMEDIATE"))
            if session.scalar(select(AppUser.user_id).limit(1)) is not None:
                raise ValueError("Application administrator has already been configured.")
            user = AppUser(user_id=uuid4().hex, username=name, password_hash=encoded, role="admin", enabled=1)
            session.add(user)
            session.flush()
            return _identity(user)

    def create_user(self, username: str, password: str, role: str = "user") -> UserIdentity:
        if role not in {"admin", "user"}:
            raise ValueError("Role must be admin or user.")
        name, encoded = _username(username), hash_password(password)
        try:
            with self.database.session_factory.begin() as session:
                user = AppUser(user_id=uuid4().hex, username=name, password_hash=encoded, role=role, enabled=1)
                session.add(user)
                session.flush()
                return _identity(user)
        except IntegrityError:
            raise ValueError("Username is already in use.") from None

    def has_login_account(self, username: str) -> bool:
        try:
            name = _username(username)
        except ValueError:
            return False
        with self.database.session_factory() as session:
            return session.scalar(select(AppUser.user_id).where(AppUser.username == name, AppUser.enabled)) is not None

    def authenticate(self, username: str, password: str) -> tuple[UserIdentity, str] | None:
        try:
            name = _username(username)
        except ValueError:
            verify_password(password, _DUMMY_HASH)
            return None
        with self.database.session_factory() as session:
            user = session.scalar(select(AppUser).where(AppUser.username == name))
            encoded = user.password_hash if user else _DUMMY_HASH
            user_id = user.user_id if user else None
        if not verify_password(password, encoded) or user_id is None:
            return None
        token = secrets.token_urlsafe(32)
        with self.database.session_factory.begin() as session:
            session.execute(text("BEGIN IMMEDIATE"))
            user = session.get(AppUser, user_id)
            if user is None or not user.enabled or user.password_hash != encoded or user.must_change_password in (-1, 2):
                return None
            now = int(time.time())
            session.execute(delete(AppSession).where(AppSession.expires_at <= now))
            session.add(AppSession(token_hash=_token_hash(token), user_id=user_id,
                                   expires_at=now + SESSION_LIFETIME_SECONDS))
            return _identity(user), token

    def session(self, raw_token: str) -> UserIdentity | None:
        if not isinstance(raw_token, str) or not 32 <= len(raw_token) <= 128:
            return None
        with self.database.session_factory() as session:
            user = session.scalar(select(AppUser).join(AppSession, AppSession.user_id == AppUser.user_id).where(
                AppSession.token_hash == _token_hash(raw_token), AppSession.expires_at > int(time.time()),
                AppUser.enabled == 1))
            return _identity(user) if user else None

    def session_remaining_seconds(self, raw_token: str) -> int:
        with self.database.session_factory() as session:
            expires_at = session.scalar(select(AppSession.expires_at).where(
                AppSession.token_hash == _token_hash(raw_token)))
        return max(0, int(expires_at or 0) - int(time.time()))

    def revoke_session(self, raw_token: str) -> None:
        with self.database.session_factory.begin() as session:
            session.execute(delete(AppSession).where(AppSession.token_hash == _token_hash(raw_token)))

    def list_users(self) -> list[dict]:
        with self.database.session_factory() as session:
            return [{"user_id": user.user_id, "username": user.username, "role": user.role,
                     "enabled": bool(user.enabled)} for user in session.scalars(select(AppUser).order_by(AppUser.username))]

    def get_user(self, user_id: str) -> UserIdentity | None:
        with self.database.session_factory() as session:
            user = session.get(AppUser, user_id)
            return _identity(user) if user else None

    def grants(self, user_id: str) -> dict[str, list[str]]:
        with self.database.session_factory() as session:
            if session.get(AppUser, user_id) is None:
                raise ValueError("User was not found.")
            return {"client_ids": sorted(session.scalars(select(UserClientGrant.client_id).where(UserClientGrant.user_id == user_id))),
                    "segment_ids": sorted(session.scalars(select(UserSegmentGrant.segment_id).where(UserSegmentGrant.user_id == user_id)))}

    def replace_grants(self, user_id: str, client_ids: list[str], segment_ids: list[str]) -> None:
        clients, segments = set(client_ids), set(segment_ids)
        with self.database.session_factory.begin() as session:
            session.execute(text("BEGIN IMMEDIATE"))
            if session.get(AppUser, user_id) is None:
                raise ValueError("User was not found.")
            known_clients = set(session.scalars(select(Client.client_id).where(Client.client_id.in_(clients))))
            known_segments = set(session.scalars(select(Segment.segment_id).where(Segment.segment_id.in_(segments))))
            if clients != known_clients or segments != known_segments:
                raise ValueError("A selected client or segment was not found.")
            session.execute(delete(UserClientGrant).where(UserClientGrant.user_id == user_id))
            session.execute(delete(UserSegmentGrant).where(UserSegmentGrant.user_id == user_id))
            session.add_all(UserClientGrant(user_id=user_id, client_id=value) for value in clients)
            session.add_all(UserSegmentGrant(user_id=user_id, segment_id=value) for value in segments)

    def update_user(self, user_id: str, *, username: str, role: str, password: str = "") -> UserIdentity:
        if role not in {"admin", "user"}:
            raise ValueError("Role must be admin or user.")
        name = _username(username)
        with self.database.session_factory.begin() as session:
            session.execute(text("BEGIN IMMEDIATE"))
            user = session.get(AppUser, user_id)
            if user is None:
                raise ValueError("User was not found.")
            if user.role == "admin" and user.enabled and role != "admin":
                other_admin = session.scalar(select(AppUser.user_id).where(
                    AppUser.role == "admin", AppUser.enabled == 1, AppUser.user_id != user_id
                ).limit(1))
                if other_admin is None:
                    raise ValueError("The last enabled administrator must remain an administrator.")
            duplicate = session.scalar(select(AppUser.user_id).where(AppUser.username == name, AppUser.user_id != user_id))
            if duplicate is not None:
                raise ValueError("Username is already in use.")
            user.username = name
            role_changed = user.role != role
            user.role = role
            if password:
                user.password_hash = hash_password(password)
            if role_changed or password:
                session.execute(delete(AppSession).where(AppSession.user_id == user_id))
            return _identity(user)

    def disable(self, user_id: str) -> None:
        with self.database.session_factory.begin() as session:
            session.execute(text("BEGIN IMMEDIATE"))
            user = session.get(AppUser, user_id)
            if user is None:
                raise ValueError("User was not found.")
            if user.role == "admin" and user.enabled:
                other_admin = session.scalar(select(AppUser.user_id).where(
                    AppUser.role == "admin", AppUser.enabled == 1, AppUser.user_id != user_id).limit(1))
                if other_admin is None:
                    raise ValueError("The last enabled administrator cannot be disabled.")
            user.enabled = 0
            session.execute(delete(AppSession).where(AppSession.user_id == user_id))
