from __future__ import annotations

import os
import csv
import sqlite3
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Iterator

from platformdirs import PlatformDirs
from sqlalchemy import (
    CheckConstraint,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    LargeBinary,
    String,
    Text,
    UniqueConstraint,
    create_engine,
    event,
    select,
    text,
    update,
)
from sqlalchemy.engine import Engine
from sqlalchemy.orm import DeclarativeBase, Mapped, Session, mapped_column, relationship, sessionmaker
from sqlalchemy.pool import NullPool

BUSY_TIMEOUT_MS = 5_000
SAFE_WAL_BACKPORTS = {(3, 50, 7), (3, 44, 6)}


def _restrict_storage_to_current_user(directory: Path, database_path: Path) -> None:
    if os.name != "nt":
        os.chmod(directory, 0o700)
        os.chmod(database_path, 0o600)
        return
    identity = subprocess.run(
        ["whoami", "/user", "/fo", "csv", "/nh"], check=True, capture_output=True, text=True, timeout=5
    )
    rows = list(csv.reader(identity.stdout.splitlines()))
    if not rows or len(rows[0]) < 2 or not rows[0][1].startswith("S-"):
        raise OSError("Could not resolve the current Windows user SID for credential storage.")
    sid = rows[0][1]
    for path, permission in ((directory, "(OI)(CI)F"), (database_path, "F")):
        secured = subprocess.run(
            ["icacls", str(path), "/inheritance:r", "/grant:r", f"*{sid}:{permission}"],
            check=False, capture_output=True, text=True, timeout=5,
        )
        if secured.returncode != 0:
            raise OSError("Could not restrict credential database permissions to the current user.")


def utc_now() -> datetime:
    return datetime.now(timezone.utc)


def resolve_client_database_path() -> Path:
    app_name = "fulminate" if sys.platform.startswith("linux") else "Fulminate"
    root = PlatformDirs(app_name, appauthor=False).user_data_path
    if os.name == "nt":
        return root / "data" / "clients.sqlite3"
    return root / "clients.sqlite3"


def sqlite_supports_safe_wal(version: tuple[int, int, int] | None = None) -> bool:
    resolved = version or sqlite3.sqlite_version_info
    return resolved >= (3, 51, 3) or resolved in SAFE_WAL_BACKPORTS


class Base(DeclarativeBase):
    pass


class Client(Base):
    __tablename__ = "clients"
    __table_args__ = (CheckConstraint("status IN ('active','inactive')", name="ck_clients_status"),)

    client_id: Mapped[str] = mapped_column(String(35), primary_key=True)
    name: Mapped[str] = mapped_column(String(255), nullable=False)
    mobile: Mapped[str] = mapped_column(String(40), default="", nullable=False)
    email: Mapped[str] = mapped_column(String(320), default="", nullable=False)
    status: Mapped[str] = mapped_column(String(10), default="active", nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now, onupdate=utc_now, nullable=False)
    record_version: Mapped[int] = mapped_column(Integer, default=1, nullable=False)
    logins: Mapped[list[ClientLogin]] = relationship(back_populates="client", cascade="all, delete-orphan")


class ClientLogin(Base):
    __tablename__ = "client_logins"
    __table_args__ = (
        UniqueConstraint("client_id", "portal_type", name="uq_client_login_portal"),
        CheckConstraint("status IN ('active','disabled')", name="ck_client_logins_status"),
    )

    login_id: Mapped[str] = mapped_column(String(38), primary_key=True)
    client_id: Mapped[str] = mapped_column(ForeignKey("clients.client_id", ondelete="CASCADE"), nullable=False)
    portal_type: Mapped[str] = mapped_column(String(32), nullable=False)
    username: Mapped[str] = mapped_column(String(255), nullable=False)
    encrypted_password: Mapped[bytes] = mapped_column(LargeBinary, nullable=False)
    identifier_type: Mapped[str] = mapped_column(String(16), nullable=False)
    identifier_value: Mapped[str] = mapped_column(String(32), nullable=False)
    status: Mapped[str] = mapped_column(String(10), default="active", nullable=False)
    key_version: Mapped[str] = mapped_column(String(16), nullable=False)
    password_updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now, nullable=False)
    last_successful_login_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now, onupdate=utc_now, nullable=False)
    record_version: Mapped[int] = mapped_column(Integer, default=1, nullable=False)
    client: Mapped[Client] = relationship(back_populates="logins")


class Segment(Base):
    __tablename__ = "segments"
    __table_args__ = (CheckConstraint("status IN ('active','inactive')", name="ck_segments_status"),)

    segment_id: Mapped[str] = mapped_column(String(38), primary_key=True)
    display_name: Mapped[str] = mapped_column(String(255), nullable=False)
    normalized_key: Mapped[str] = mapped_column(String(255), unique=True, nullable=False)
    status: Mapped[str] = mapped_column(String(10), default="active", nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now, onupdate=utc_now, nullable=False)


class ClientSegment(Base):
    __tablename__ = "client_segments"
    client_id: Mapped[str] = mapped_column(ForeignKey("clients.client_id", ondelete="CASCADE"), primary_key=True)
    segment_id: Mapped[str] = mapped_column(ForeignKey("segments.segment_id", ondelete="CASCADE"), primary_key=True)
    assigned_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now, nullable=False)


class LoginJob(Base):
    __tablename__ = "login_jobs"
    __table_args__ = (
        CheckConstraint(
            "state IN ('queued','running','retrying','needs_user_action','completed','failed','cancelled')",
            name="ck_login_jobs_state",
        ),
        Index(
            "uq_login_jobs_active_login",
            "login_id",
            unique=True,
            sqlite_where=text("state IN ('queued','running','retrying','needs_user_action')"),
            postgresql_where=text("state IN ('queued','running','retrying','needs_user_action')"),
        ),
    )

    job_id: Mapped[str] = mapped_column(String(38), primary_key=True)
    client_id: Mapped[str] = mapped_column(ForeignKey("clients.client_id", ondelete="CASCADE"), nullable=False)
    login_id: Mapped[str] = mapped_column(ForeignKey("client_logins.login_id", ondelete="CASCADE"), nullable=False)
    state: Mapped[str] = mapped_column(String(32), nullable=False)
    caller_type: Mapped[str] = mapped_column(String(32), nullable=False)
    initiator_type: Mapped[str] = mapped_column(String(32), nullable=False)
    actor_label: Mapped[str] = mapped_column(String(48), default="", nullable=False)
    progress_code: Mapped[str] = mapped_column(String(64), default="", nullable=False)
    progress_message: Mapped[str] = mapped_column(String(255), default="", nullable=False)
    completion_reason: Mapped[str] = mapped_column(String(64), default="", nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now, onupdate=utc_now, nullable=False)
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class ActivityHistory(Base):
    __tablename__ = "activity_history"
    __table_args__ = (CheckConstraint("result IN ('success','failure')", name="ck_activity_result"),)

    activity_id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    result: Mapped[str] = mapped_column(String(8), nullable=False)
    job_id: Mapped[str] = mapped_column(String(38), nullable=False)
    client_id: Mapped[str] = mapped_column(String(35), nullable=False)
    login_id: Mapped[str] = mapped_column(String(38), nullable=False)
    caller_type: Mapped[str] = mapped_column(String(32), nullable=False)
    initiator_type: Mapped[str] = mapped_column(String(32), nullable=False)
    completion_reason: Mapped[str] = mapped_column(String(64), nullable=False)
    actor_reference: Mapped[str] = mapped_column(String(128), default="", nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now, nullable=False)


class ImportBatch(Base):
    __tablename__ = "import_batches"
    batch_id: Mapped[str] = mapped_column(String(38), primary_key=True)
    source_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    filename: Mapped[str] = mapped_column(String(255), nullable=False)
    final_status: Mapped[str] = mapped_column(String(32), nullable=False)
    created_count: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    updated_count: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    warning_count: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    error_count: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    safe_error_codes: Mapped[str] = mapped_column(Text, default="[]", nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now, nullable=False)
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class ImportBatchRow(Base):
    __tablename__ = "import_batch_rows"
    receipt_id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    batch_id: Mapped[str] = mapped_column(ForeignKey("import_batches.batch_id", ondelete="CASCADE"), nullable=False)
    row_number: Mapped[int] = mapped_column(Integer, nullable=False)
    client_id: Mapped[str] = mapped_column(String(35), nullable=False)
    row_fingerprint: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    fingerprint_version: Mapped[int] = mapped_column(Integer, default=1, nullable=False)
    key_version: Mapped[str] = mapped_column(String(16), nullable=False)
    outcome: Mapped[str] = mapped_column(String(24), nullable=False)


class CredentialKeyState(Base):
    __tablename__ = "credential_key_state"
    key_version: Mapped[str] = mapped_column(String(16), primary_key=True)
    database_id: Mapped[str] = mapped_column(String(38), unique=True, nullable=False)
    encrypted_canary: Mapped[bytes] = mapped_column(LargeBinary, nullable=False)
    is_active: Mapped[int] = mapped_column(Integer, default=1, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now, nullable=False)


class ClientDatabase:
    def __init__(self, path: Path | None = None) -> None:
        self.path = Path(path or resolve_client_database_path()).expanduser().resolve()
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.engine = self._build_engine()
        self.session_factory = sessionmaker(self.engine, expire_on_commit=False)

    def _build_engine(self) -> Engine:
        engine = create_engine(
            f"sqlite:///{self.path.as_posix()}",
            future=True,
            poolclass=NullPool,
            connect_args={"timeout": BUSY_TIMEOUT_MS / 1000},
        )

        @event.listens_for(engine, "connect")
        def configure_connection(connection, _record) -> None:
            cursor = connection.cursor()
            cursor.execute("PRAGMA foreign_keys=ON")
            cursor.execute(f"PRAGMA busy_timeout={BUSY_TIMEOUT_MS}")
            cursor.execute("PRAGMA synchronous=FULL")
            cursor.execute("PRAGMA journal_mode=WAL" if sqlite_supports_safe_wal() else "PRAGMA journal_mode=DELETE")
            cursor.close()

        return engine

    def initialize_schema(self) -> None:
        from alembic import command
        from alembic.config import Config

        migrations_root = Path(__file__).resolve().parent / "migrations"
        config = Config()
        config.set_main_option("script_location", str(migrations_root))
        config.attributes["connection"] = self.engine
        command.upgrade(config, "head")
        _restrict_storage_to_current_user(self.path.parent, self.path)

    def session(self) -> Iterator[Session]:
        with self.session_factory() as session:
            yield session

    def mark_interrupted_jobs(self) -> int:
        with self.session_factory.begin() as session:
            jobs = session.scalars(
                select(LoginJob).where(LoginJob.state.in_(("queued", "running", "retrying", "needs_user_action")))
            ).all()
            for job in jobs:
                job.state = "failed"
                job.completion_reason = "PROCESS_INTERRUPTED"
                job.completed_at = utc_now()
                session.add(
                    ActivityHistory(
                        result="failure",
                        job_id=job.job_id,
                        client_id=job.client_id,
                        login_id=job.login_id,
                        caller_type=job.caller_type,
                        initiator_type=job.initiator_type,
                        completion_reason="PROCESS_INTERRUPTED",
                        actor_reference="",
                    )
                )
            return len(jobs)

    def backup_to(self, destination: Path) -> Path:
        destination = Path(destination).expanduser().resolve()
        destination.parent.mkdir(parents=True, exist_ok=True)
        source = sqlite3.connect(self.path)
        target = sqlite3.connect(destination)
        try:
            source.backup(target)
            result = target.execute("PRAGMA integrity_check").fetchone()
            if not result or result[0] != "ok":
                raise RuntimeError("Credential database backup failed integrity verification.")
        finally:
            target.close()
            source.close()
        return destination

    def has_key_state(self) -> bool:
        with self.session_factory() as session:
            return session.scalar(select(CredentialKeyState.key_version).limit(1)) is not None
