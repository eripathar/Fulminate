from Application.tool_runtime.task_config import TASK_POLL_INTERVAL_MS

SCHEMA_VERSION = 14

SCHEMA_SQL = """
BEGIN IMMEDIATE;
CREATE TABLE IF NOT EXISTS runtime_meta (
    key TEXT PRIMARY KEY,
    value TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS tool_calls (
    call_id TEXT PRIMARY KEY,
    proposal_id TEXT NOT NULL UNIQUE,
    proposal_hash TEXT NOT NULL UNIQUE,
    tool_ref TEXT NOT NULL,
    source TEXT NOT NULL,
    source_request_id TEXT NOT NULL,
    target_hint TEXT NOT NULL,
    period_hint TEXT NOT NULL,
    arguments_json TEXT NOT NULL,
    created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS tasks (
    task_id TEXT PRIMARY KEY,
    call_id TEXT NOT NULL REFERENCES tool_calls(call_id),
    tool_ref TEXT NOT NULL,
    source TEXT NOT NULL,
    caller_label TEXT NOT NULL DEFAULT '',
    principal_id TEXT NOT NULL DEFAULT '',
    status TEXT NOT NULL,
    status_message TEXT NOT NULL,
    approval_status TEXT NOT NULL DEFAULT 'not_required',
    input_requests_json TEXT NOT NULL DEFAULT '{}',
    result_json TEXT NOT NULL,
    error_json TEXT NOT NULL DEFAULT '{}',
    ttl_ms INTEGER,
    poll_interval_ms INTEGER NOT NULL DEFAULT __TASK_POLL_INTERVAL_MS__,
    idempotency_key TEXT NOT NULL,
    approval_mode TEXT NOT NULL DEFAULT 'ask',
    approval_decision TEXT NOT NULL DEFAULT 'require_approval',
    approval_policy_version INTEGER NOT NULL DEFAULT 1,
    tool_safety_fingerprint TEXT NOT NULL DEFAULT '',
    model_profile TEXT NOT NULL DEFAULT 'custom',
    approval_snapshot_json TEXT NOT NULL DEFAULT '{}',
    resolved_json TEXT NOT NULL DEFAULT '{}',
    approved_at TEXT NOT NULL DEFAULT '',
    execution_deadline TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL,
    last_updated_at TEXT NOT NULL
);
CREATE UNIQUE INDEX IF NOT EXISTS tasks_active_idempotency
    ON tasks(idempotency_key)
    WHERE idempotency_key <> '' AND status IN ('working', 'input_required');
CREATE TABLE IF NOT EXISTS dispatch_queue (
    task_id TEXT PRIMARY KEY REFERENCES tasks(task_id) ON DELETE CASCADE,
    resolved_json TEXT NOT NULL,
    queue_state TEXT NOT NULL DEFAULT 'queued',
    created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS task_targets (
    task_id TEXT NOT NULL REFERENCES tasks(task_id) ON DELETE CASCADE,
    ordinal INTEGER NOT NULL,
    client_id TEXT NOT NULL,
    login_id TEXT NOT NULL DEFAULT '',
    portal_type TEXT NOT NULL DEFAULT '',
    status TEXT NOT NULL,
    message TEXT NOT NULL,
    PRIMARY KEY (task_id, client_id)
);
CREATE TABLE IF NOT EXISTS task_items (
    item_id TEXT PRIMARY KEY,
    task_id TEXT NOT NULL REFERENCES tasks(task_id) ON DELETE CASCADE,
    ordinal INTEGER NOT NULL,
    client_id TEXT NOT NULL,
    period TEXT NOT NULL,
    artifact TEXT NOT NULL,
    status TEXT NOT NULL,
    attempt_count INTEGER NOT NULL DEFAULT 0,
    next_attempt_at TEXT NOT NULL DEFAULT '',
    error_code TEXT NOT NULL DEFAULT '',
    retryable INTEGER NOT NULL DEFAULT 0,
    message TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    UNIQUE(task_id, client_id, period, artifact)
);
CREATE INDEX IF NOT EXISTS task_items_ready
    ON task_items(task_id, status, next_attempt_at, ordinal);
CREATE TABLE IF NOT EXISTS portal_task_controls (
    task_id TEXT PRIMARY KEY REFERENCES tasks(task_id) ON DELETE CASCADE,
    pause_requested INTEGER NOT NULL DEFAULT 0,
    paused_for_task_id TEXT NOT NULL DEFAULT '',
    blocker_task_id TEXT NOT NULL DEFAULT '',
    resolution TEXT NOT NULL DEFAULT '',
    updated_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS approvals (
    approval_id TEXT PRIMARY KEY,
    task_id TEXT NOT NULL REFERENCES tasks(task_id) ON DELETE CASCADE,
    fingerprint TEXT NOT NULL,
    status TEXT NOT NULL,
    expires_at TEXT NOT NULL,
    payload_json TEXT NOT NULL,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS mcp_access_grants (
    grant_id TEXT PRIMARY KEY,
    client_ids_json TEXT NOT NULL,
    access_level TEXT NOT NULL,
    session_id TEXT NOT NULL,
    expires_at TEXT NOT NULL,
    created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS mcp_access_grants_active
    ON mcp_access_grants(session_id, expires_at);
CREATE TABLE IF NOT EXISTS tool_permissions (
    principal_id TEXT NOT NULL,
    tool_name TEXT NOT NULL,
    permission TEXT NOT NULL CHECK(permission IN ('allow', 'ask', 'off')),
    updated_at TEXT NOT NULL,
    PRIMARY KEY (principal_id, tool_name)
);
CREATE TABLE IF NOT EXISTS task_artifacts (
    artifact_id TEXT PRIMARY KEY,
    task_id TEXT NOT NULL REFERENCES tasks(task_id) ON DELETE CASCADE,
    client_id TEXT NOT NULL,
    artifact_type TEXT NOT NULL,
    period TEXT NOT NULL,
    display_name TEXT NOT NULL,
    mime_type TEXT NOT NULL,
    byte_size INTEGER NOT NULL,
    sha256 TEXT NOT NULL,
    modified_at TEXT NOT NULL,
    managed_relative_path TEXT NOT NULL,
    created_at TEXT NOT NULL,
    UNIQUE(task_id, client_id, artifact_type, period, managed_relative_path)
);
CREATE TABLE IF NOT EXISTS clarifications (
    clarification_id TEXT PRIMARY KEY,
    proposal_id TEXT NOT NULL,
    source TEXT NOT NULL,
    status TEXT NOT NULL,
    candidates_json TEXT NOT NULL,
    expires_at TEXT NOT NULL,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS schedules (
    schedule_id TEXT PRIMARY KEY,
    name TEXT NOT NULL,
    tool_ref TEXT NOT NULL,
    target_json TEXT NOT NULL,
    period_json TEXT NOT NULL,
    arguments_json TEXT NOT NULL,
    cron TEXT NOT NULL,
    trigger_kind TEXT NOT NULL DEFAULT 'cron',
    run_at TEXT NOT NULL DEFAULT '',
    timezone TEXT NOT NULL,
    misfire_policy TEXT NOT NULL,
    revision INTEGER NOT NULL,
    enabled INTEGER NOT NULL,
    reminder_enabled INTEGER NOT NULL DEFAULT 0,
    reminder_minutes INTEGER NOT NULL DEFAULT 15,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    owner_id TEXT NOT NULL DEFAULT ''
);
CREATE TABLE IF NOT EXISTS schedule_grants (
    grant_id TEXT PRIMARY KEY,
    schedule_id TEXT NOT NULL REFERENCES schedules(schedule_id) ON DELETE CASCADE,
    revision INTEGER NOT NULL,
    fingerprint TEXT NOT NULL,
    dynamic_segment_membership INTEGER NOT NULL,
    revoked_at TEXT NOT NULL,
    created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS schedule_occurrences (
    occurrence_id TEXT PRIMARY KEY,
    schedule_id TEXT NOT NULL REFERENCES schedules(schedule_id) ON DELETE CASCADE,
    revision INTEGER NOT NULL,
    fire_time_utc TEXT NOT NULL,
    task_id TEXT NOT NULL,
    status TEXT NOT NULL,
    occurrence_kind TEXT NOT NULL DEFAULT 'cron',
    periods_json TEXT NOT NULL DEFAULT '[]',
    snapshot_json TEXT NOT NULL DEFAULT '{}',
    resolution_note TEXT NOT NULL DEFAULT '',
    updated_at TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL,
    UNIQUE(schedule_id, revision, fire_time_utc)
);
CREATE UNIQUE INDEX IF NOT EXISTS schedule_occurrences_pending_manual
    ON schedule_occurrences(schedule_id)
    WHERE occurrence_kind='manual' AND status IN (
        'reserved', 'preparing', 'awaiting_approval', 'queued',
        'waiting_for_automation', 'running', 'paused', 'action_required'
    );
CREATE INDEX IF NOT EXISTS schedule_occurrences_period_backlog
    ON schedule_occurrences(schedule_id, revision, periods_json, status);
CREATE TABLE IF NOT EXISTS schedule_events (
    event_id TEXT PRIMARY KEY,
    schedule_id TEXT NOT NULL REFERENCES schedules(schedule_id) ON DELETE CASCADE,
    revision INTEGER NOT NULL,
    event_type TEXT NOT NULL,
    fire_time_utc TEXT NOT NULL,
    due_at TEXT NOT NULL,
    payload_json TEXT NOT NULL DEFAULT '{}',
    created_at TEXT NOT NULL,
    UNIQUE(schedule_id, revision, event_type, fire_time_utc)
);
CREATE TABLE IF NOT EXISTS model_profiles (
    profile_id TEXT PRIMARY KEY,
    provider TEXT NOT NULL,
    model TEXT NOT NULL,
    role TEXT NOT NULL,
    enabled INTEGER NOT NULL,
    evaluation_version TEXT NOT NULL,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
INSERT INTO runtime_meta(key, value) VALUES('schema_version', '14')
    ON CONFLICT(key) DO UPDATE SET value=excluded.value;
COMMIT;
""".replace("__TASK_POLL_INTERVAL_MS__", str(TASK_POLL_INTERVAL_MS))
