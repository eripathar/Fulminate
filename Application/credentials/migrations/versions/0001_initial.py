"""Create the initial client credential and application account schema."""

import uuid

import sqlalchemy as sa
from alembic import op

revision = "0001_initial"
down_revision = None
branch_labels = None
depends_on = None

STANDARD_SEGMENTS = (
    ("Appeals", "appeals"),
    ("GST Monthly Returns", "gst-monthlyreturns"),
    ("GST Refunds", "gst-refunds"),
    ("GSTAT Cases", "gstat-cases"),
    ("ITR", "itr"),
    ("Notices", "notices"),
    ("TDS Quarterly", "tds-qly"),
)


def _timestamps() -> tuple[sa.Column, sa.Column]:
    return (
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
    )


def upgrade() -> None:
    op.create_table(
        "clients",
        sa.Column("client_id", sa.String(35), primary_key=True),
        sa.Column("name", sa.String(255), nullable=False),
        sa.Column("mobile", sa.String(40), nullable=False),
        sa.Column("email", sa.String(320), nullable=False),
        sa.Column("status", sa.String(10), nullable=False),
        *_timestamps(),
        sa.Column("record_version", sa.Integer, nullable=False),
        sa.CheckConstraint("status IN ('active','inactive')", name="ck_clients_status"),
    )
    op.create_table(
        "segments",
        sa.Column("segment_id", sa.String(38), primary_key=True),
        sa.Column("display_name", sa.String(255), nullable=False),
        sa.Column("normalized_key", sa.String(255), nullable=False, unique=True),
        sa.Column("status", sa.String(10), nullable=False),
        *_timestamps(),
        sa.CheckConstraint("status IN ('active','inactive')", name="ck_segments_status"),
    )
    op.create_table(
        "credential_key_state",
        sa.Column("key_version", sa.String(16), primary_key=True),
        sa.Column("database_id", sa.String(38), nullable=False, unique=True),
        sa.Column("encrypted_canary", sa.LargeBinary, nullable=False),
        sa.Column("is_active", sa.Integer, nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_table(
        "import_batches",
        sa.Column("batch_id", sa.String(38), primary_key=True),
        sa.Column("source_hash", sa.String(64), nullable=False),
        sa.Column("filename", sa.String(255), nullable=False),
        sa.Column("final_status", sa.String(32), nullable=False),
        sa.Column("created_count", sa.Integer, nullable=False),
        sa.Column("updated_count", sa.Integer, nullable=False),
        sa.Column("warning_count", sa.Integer, nullable=False),
        sa.Column("error_count", sa.Integer, nullable=False),
        sa.Column("safe_error_codes", sa.Text, nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("completed_at", sa.DateTime(timezone=True)),
    )
    op.create_table(
        "client_logins",
        sa.Column("login_id", sa.String(38), primary_key=True),
        sa.Column("client_id", sa.String(35), sa.ForeignKey("clients.client_id", ondelete="CASCADE"), nullable=False),
        sa.Column("portal_type", sa.String(32), nullable=False),
        sa.Column("username", sa.String(255), nullable=False),
        sa.Column("encrypted_password", sa.LargeBinary, nullable=False),
        sa.Column("identifier_type", sa.String(16), nullable=False),
        sa.Column("identifier_value", sa.String(32), nullable=False),
        sa.Column("status", sa.String(10), nullable=False),
        sa.Column("key_version", sa.String(16), nullable=False),
        sa.Column("password_updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("last_successful_login_at", sa.DateTime(timezone=True)),
        *_timestamps(),
        sa.Column("record_version", sa.Integer, nullable=False),
        sa.UniqueConstraint("client_id", "portal_type", name="uq_client_login_portal"),
        sa.CheckConstraint("status IN ('active','disabled')", name="ck_client_logins_status"),
    )
    op.create_table(
        "client_segments",
        sa.Column("client_id", sa.String(35), sa.ForeignKey("clients.client_id", ondelete="CASCADE"), primary_key=True),
        sa.Column("segment_id", sa.String(38), sa.ForeignKey("segments.segment_id", ondelete="CASCADE"), primary_key=True),
        sa.Column("assigned_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_table(
        "login_jobs",
        sa.Column("job_id", sa.String(38), primary_key=True),
        sa.Column("client_id", sa.String(35), sa.ForeignKey("clients.client_id", ondelete="CASCADE"), nullable=False),
        sa.Column("login_id", sa.String(38), sa.ForeignKey("client_logins.login_id", ondelete="CASCADE"), nullable=False),
        sa.Column("state", sa.String(32), nullable=False),
        sa.Column("caller_type", sa.String(32), nullable=False),
        sa.Column("initiator_type", sa.String(32), nullable=False),
        sa.Column("progress_code", sa.String(64), nullable=False),
        sa.Column("progress_message", sa.String(255), nullable=False),
        sa.Column("completion_reason", sa.String(64), nullable=False),
        *_timestamps(),
        sa.Column("completed_at", sa.DateTime(timezone=True)),
        sa.Column("actor_label", sa.String(48), nullable=False, server_default=""),
        sa.CheckConstraint(
            "state IN ('queued','running','retrying','needs_user_action','completed','failed','cancelled')",
            name="ck_login_jobs_state",
        ),
    )
    active = sa.text("state IN ('queued','running','retrying','needs_user_action')")
    op.create_index(
        "uq_login_jobs_active_login", "login_jobs", ["login_id"], unique=True,
        sqlite_where=active, postgresql_where=active,
    )
    op.create_table(
        "activity_history",
        sa.Column("activity_id", sa.Integer, primary_key=True, autoincrement=True),
        sa.Column("result", sa.String(8), nullable=False),
        sa.Column("job_id", sa.String(38), nullable=False),
        sa.Column("client_id", sa.String(35), nullable=False),
        sa.Column("login_id", sa.String(38), nullable=False),
        sa.Column("caller_type", sa.String(32), nullable=False),
        sa.Column("initiator_type", sa.String(32), nullable=False),
        sa.Column("completion_reason", sa.String(64), nullable=False),
        sa.Column("actor_reference", sa.String(128), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint("result IN ('success','failure')", name="ck_activity_result"),
    )
    op.create_table(
        "import_batch_rows",
        sa.Column("receipt_id", sa.Integer, primary_key=True, autoincrement=True),
        sa.Column("batch_id", sa.String(38), sa.ForeignKey("import_batches.batch_id", ondelete="CASCADE"), nullable=False),
        sa.Column("row_number", sa.Integer, nullable=False),
        sa.Column("client_id", sa.String(35), nullable=False),
        sa.Column("row_fingerprint", sa.String(64), nullable=False),
        sa.Column("fingerprint_version", sa.Integer, nullable=False),
        sa.Column("key_version", sa.String(16), nullable=False),
        sa.Column("outcome", sa.String(24), nullable=False),
    )
    op.create_index("ix_import_batch_rows_fingerprint", "import_batch_rows", ["row_fingerprint"])

    op.create_table(
        "app_users",
        sa.Column("user_id", sa.String(36), primary_key=True),
        sa.Column("username", sa.String(128), nullable=False, unique=True),
        sa.Column("password_hash", sa.String(256), nullable=False),
        sa.Column("role", sa.String(8), nullable=False),
        sa.Column("enabled", sa.Integer(), nullable=False, server_default="1"),
        sa.Column("must_change_password", sa.Integer(), nullable=False, server_default="0"),
        sa.CheckConstraint("role IN ('admin','user')", name="ck_app_user_role"),
    )
    op.create_table(
        "app_sessions",
        sa.Column("token_hash", sa.String(64), primary_key=True),
        sa.Column("user_id", sa.String(36), sa.ForeignKey("app_users.user_id", ondelete="CASCADE"), nullable=False),
        sa.Column("expires_at", sa.Integer(), nullable=False),
    )
    op.create_index("ix_app_sessions_user_id", "app_sessions", ["user_id"])
    op.create_table(
        "app_user_client_grants",
        sa.Column("user_id", sa.String(36), sa.ForeignKey("app_users.user_id", ondelete="CASCADE"), primary_key=True),
        sa.Column("client_id", sa.String(35), sa.ForeignKey("clients.client_id", ondelete="CASCADE"), primary_key=True),
    )
    op.create_table(
        "app_user_segment_grants",
        sa.Column("user_id", sa.String(36), sa.ForeignKey("app_users.user_id", ondelete="CASCADE"), primary_key=True),
        sa.Column("segment_id", sa.String(38), sa.ForeignKey("segments.segment_id", ondelete="CASCADE"), primary_key=True),
    )

    connection = op.get_bind()
    for display_name, normalized_key in STANDARD_SEGMENTS:
        connection.execute(
            sa.text(
                "INSERT INTO segments (segment_id, display_name, normalized_key, status, created_at, updated_at) "
                "VALUES (:id, :display, :key, 'active', CURRENT_TIMESTAMP, CURRENT_TIMESTAMP)"
            ),
            {"id": f"segment_{uuid.uuid4().hex}", "display": display_name, "key": normalized_key},
        )


def downgrade() -> None:
    op.drop_table("app_user_segment_grants")
    op.drop_table("app_user_client_grants")
    op.drop_table("app_sessions")
    op.drop_table("app_users")
    op.drop_index("ix_import_batch_rows_fingerprint", table_name="import_batch_rows")
    op.drop_table("import_batch_rows")
    op.drop_table("activity_history")
    op.drop_index("uq_login_jobs_active_login", table_name="login_jobs")
    op.drop_table("login_jobs")
    op.drop_table("client_segments")
    op.drop_table("client_logins")
    op.drop_table("import_batches")
    op.drop_table("credential_key_state")
    op.drop_table("segments")
    op.drop_table("clients")
