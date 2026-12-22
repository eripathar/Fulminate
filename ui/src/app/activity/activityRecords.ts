export type ActivityStatus =
  | "queued"
  | "waiting_for_automation"
  | "running"
  | "stopping"
  | "paused"
  | "action_required"
  | "succeeded"
  | "completed_with_issues"
  | "failed"
  | "rejected"
  | "expired"
  | "cancelled";
export type ActivityTab = "queue" | "notifications";
export type ActivityDock = "bottom" | "right";

export type ApprovalReview = {
  schema_version: 1;
  source: "ui" | "chat" | "mcp" | "schedule" | "workflow" | "agent";
  requester_label: string;
  tool_title: string;
  tool_ref: string;
  risk: "low" | "medium" | "high";
  created_at: string;
  expires_at: string;
  overwrite_policy: string;
  periods: string[];
  artifact_labels: string[];
  targets: Array<{
    client_id: string;
    client_name: string;
    portal_type: "" | "GST" | "IT" | "TDS";
    identifier_type: "" | "GSTIN" | "PAN";
    identifier_value: string;
  }>;
  target_count: number;
  target_resolution_note: string;
};

export type TaskOutcome = {
  client_id: string;
  artifact: string;
  status: "queued" | "running" | "retry_wait" | "succeeded" | "skipped_existing" | "unavailable" | "failed" | "cancelled" | "action_required";
  periods: string[];
  count: number;
  error_code: string;
  message: string;
};

export type ActivityRecord = {
  activity_id: string;
  source_type: string;
  source_job_id: string;
  client_scope: "current_client" | "other_client" | "global";
  client_id: string;
  portal_type: "" | "GST" | "IT" | "TDS";
  safe_client_label: string;
  source_label: string;
  title: string;
  status: ActivityStatus;
  percent: number;
  latest_message: string;
  messages: string[];
  started_at: string;
  updated_at: string;
  completed_at: string;
  can_cancel: boolean;
  can_approve: boolean;
  can_reject: boolean;
  can_retry: boolean;
  can_open_file: boolean;
  can_open_folder: boolean;
  approval_review: ApprovalReview | null;
  outcomes: TaskOutcome[];
};

export type ActivityNotification = {
  notification_id: number;
  activity_id: string;
  client_scope: "current_client" | "other_client" | "global";
  client_id: string;
  portal_type: "" | "GST" | "IT" | "TDS";
  safe_client_label: string;
  source_label: string;
  event_type: string;
  title: string;
  message: string;
  severity: "info" | "success" | "warning" | "error";
  created_at: string;
  read: boolean;
};

export type ActivitySnapshot = {
  revision: number;
  activities: ActivityRecord[];
  notifications: ActivityNotification[];
  active_count: number;
  unread_count: number;
};
