"""Account tables share the existing client database and migration history."""
from sqlalchemy import CheckConstraint, ForeignKey, Integer, String
from sqlalchemy.orm import Mapped, mapped_column

from Application.credentials.database import Base


class AppUser(Base):
    __tablename__ = "app_users"
    __table_args__ = (CheckConstraint("role IN ('admin','user')", name="ck_app_user_role"),)
    user_id: Mapped[str] = mapped_column(String(36), primary_key=True)
    username: Mapped[str] = mapped_column(String(128), unique=True, nullable=False)
    password_hash: Mapped[str] = mapped_column(String(256), nullable=False)
    role: Mapped[str] = mapped_column(String(8), nullable=False)
    enabled: Mapped[int] = mapped_column(Integer, default=1, nullable=False)
    must_change_password: Mapped[int] = mapped_column(Integer, default=0, server_default="0", nullable=False)


class AppSession(Base):
    __tablename__ = "app_sessions"
    token_hash: Mapped[str] = mapped_column(String(64), primary_key=True)
    user_id: Mapped[str] = mapped_column(ForeignKey("app_users.user_id", ondelete="CASCADE"), index=True)
    expires_at: Mapped[int] = mapped_column(Integer, nullable=False)


class UserClientGrant(Base):
    __tablename__ = "app_user_client_grants"
    user_id: Mapped[str] = mapped_column(ForeignKey("app_users.user_id", ondelete="CASCADE"), primary_key=True)
    client_id: Mapped[str] = mapped_column(ForeignKey("clients.client_id", ondelete="CASCADE"), primary_key=True)


class UserSegmentGrant(Base):
    __tablename__ = "app_user_segment_grants"
    user_id: Mapped[str] = mapped_column(ForeignKey("app_users.user_id", ondelete="CASCADE"), primary_key=True)
    segment_id: Mapped[str] = mapped_column(String(38), ForeignKey("segments.segment_id", ondelete="CASCADE"), primary_key=True)
