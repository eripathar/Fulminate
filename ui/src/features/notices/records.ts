import type { SelectedClient } from "../clients/records";

export type CanonicalNoticeField =
  | "notice_type" | "description" | "period" | "issue_date" | "due_date"
  | "status_mode" | "custom_status" | "follow_up_type" | "follow_up_custom_text"
  | "follow_up_due_date" | "assigned_to" | "notes";
export type LegacyNoticeField = "status" | "timeline" | "fy" | "due";
export type EditableNoticeField = CanonicalNoticeField | LegacyNoticeField;
export type NoticeOverrides = Partial<Record<EditableNoticeField, string>>;
export type NoticeStatusMode = "auto_due" | "responded" | "drop_order_received" | "demand_order_received" | "just_fyi" | "custom";
export type NoticeFollowUpType = "none" | "appeal" | "payment" | "hearing" | "custom";

export type NoticeAttachment = {
  name: string;
  path: string;
  saved: boolean;
  error: string;
  sha256?: string;
};

export type NoticeTabRecord = Record<string, unknown> & {
  downloaded_attachments?: NoticeAttachment[];
  attachments?: Array<string | { filename?: string; local_path?: string; sha256?: string }>;
};

export type NoticeTab = {
  tab_name?: string;
  columns?: string[];
  records?: NoticeTabRecord[];
  tables?: Array<{ table_index?: number; columns?: string[]; records?: NoticeTabRecord[] }>;
  capture_status?: string;
  capture_warnings?: string[];
  drift_log_ref?: string;
  sections?: NoticeSection[];
};

export type NoticeSection = {
  section_id: string;
  label: string;
  path: string[];
  capture_status: string;
  capture_warnings?: string[];
  fields?: Array<{ label: string; text: string; attachment_refs?: string[] }>;
  tables?: Array<{ columns?: string[]; rows?: Array<{ cells?: Array<{ label: string; text: string }> }> }>;
  children?: NoticeSection[];
};

export type ManifestCase = {
  case_id: string;
  gstin?: string;
  notice_type?: string;
  financial_year?: string;
  tax_periods?: string;
  fy?: string;
  issue_date?: string;
  created_on?: string;
  due_date?: string;
  case_status?: string;
  status?: string;
  timeline?: string;
  docket_type?: "full" | "file_only";
  case_dir?: string;
  metadata?: Record<string, string>;
  source_entries?: Array<Record<string, string>>;
  tabs?: Record<string, NoticeTab> | NoticeTab[];
  file_attachments?: NoticeAttachment[];
  portal_schema?: Record<string, unknown>;
  source_entry_id?: string;
  discovery_status?: "new" | "updated" | "known";
  view_status?: "new" | "updated" | "seen";
  details_status?: "downloaded" | "summary_only";
  capture_status?: "captured" | "captured_with_warnings" | "failed" | "summary_only";
  capture_warnings?: string[];
  currently_present?: boolean;
  last_seen_at?: string;
  last_capture_attempt_at?: string;
  last_capture_success_at?: string;
  detail_fingerprint?: string;
};

export type ManifestResponse = {
  version: number;
  synced_at: string;
  partial: boolean;
  gstin: string;
  gstin_folder: string;
  notice_history_count: number;
  cases: ManifestCase[];
  case_summary: { total: number; pending: number; due_soon: number; resolved: number; files: number };
  case_type_schemas?: Record<string, unknown>;
  discovery_revision?: number;
  last_checked_at?: string;
  last_scan_status?: "" | "complete" | "partial";
  issue_codes?: string[];
};

export type NoticeView = {
  noticeKey: string;
  portalNoticeId: string;
  viewStatus: "new" | "updated" | "seen";
  editRevision: number;
  dueValue: DueValue;
  portalChanges: CanonicalNoticeSummary["portal_changes"];
  identityKind: "portal_id" | "provisional";
  identityConflict: boolean;
  gstin: string;
  caseId: string;
  baseNoticeType: string;
  baseDescription: string;
  basePeriod: string;
  baseIssueDate: string;
  baseDueDate: string;
  baseStatusMode: NoticeStatusMode;
  baseCustomStatus: string;
  baseFollowUpType: NoticeFollowUpType;
  baseFollowUpCustomText: string;
  baseFollowUpDueDate: string;
  baseAssignedTo: string;
  baseNotes: string;
  legacyStatus: string;
  legacyTimeline: string;
  docketType: "full" | "file_only";
  caseDirectoryRelativePath: string;
  metadata: Record<string, string>;
  sourceEntries: Array<Record<string, string>>;
  tabs: Array<NoticeTab & { tab_name: string }>;
  fileAttachments: NoticeAttachment[];
  portalSchema: Record<string, unknown>;
  discoveryEntryId?: string;
  detailsDownloaded?: boolean;
  captureStatus?: "captured" | "captured_with_warnings" | "failed" | "summary_only";
  captureWarnings: string[];
};

export type NoticeDiscoveryEntry = {
  entry_id: string;
  portal_notice_id: string;
  status: "new" | "updated" | "known";
  latest_row: {
    notice_id: string; type: string; description: string; issued_date: string; due_date: string;
    actions: Array<{ label: string; classification: string }>;
  };
};

export type NoticeDiscoveryState = {
  revision: number;
  scan_sequence: number;
  last_checked_at: string;
  last_scan_status: "" | "complete" | "partial";
  entries: NoticeDiscoveryEntry[];
  state_recovered?: boolean;
};

export type NoticeHistoryEntry = {
  edit_date: string;
  edit_time: string;
  daily_sequence: number;
  edited_by: string;
  field_name: string;
  old_value: string;
  new_value: string;
};

export type NoticeClientContext = {
  selectedClient: SelectedClient;
  baseDir: string;
};

export type DueValue =
  | { kind: "dated"; date: string }
  | { kind: "not_applicable" }
  | { kind: "unclear" };

export type CanonicalNoticeSummary = {
  notice_key: string;
  portal_notice_id: string;
  portal_position: number;
  identity_kind: "portal_id" | "provisional";
  currently_present: boolean;
  case_id: string | null;
  portal_fields: Record<string, unknown>;
  effective_fields: Record<string, unknown> & { dueDate: DueValue };
  business_fields: {
    notice_id: string | null;
    period: string | null;
    type: string | null;
    description: string | null;
    issued_on: string | null;
    due_on: string | null;
    due_status: string | null;
    notice_status: "new" | "updated" | "seen";
    follow_up: string | null;
    follow_up_due_on: string | null;
    days_left: number | null;
    assigned_to: string | null;
    notes: string | null;
  };
  portal_changes: Record<string, { acknowledged_base_value: unknown; portal_value: unknown; user_value: unknown }>;
  notice_version: number;
  seen_version: number | null;
  seen_at: string | null;
  view_status: "new" | "updated" | "seen";
  edit_revision: number;
  details_status: "downloaded" | "summary_only";
  capture_status: "captured" | "captured_with_warnings" | "failed" | "summary_only";
  capture_warnings: string[];
  identity_conflict: boolean;
};

export type CanonicalNoticePage = {
  store_revision: number;
  discovery_revision: number;
  notices: CanonicalNoticeSummary[];
  aggregate_counts: Record<string, number>;
  next_cursor: string;
  total_count: number;
  scan_state: { last_checked_at: string; last_scan_status: string; pages_scanned: number; portal_page_limit_reached: boolean; issue_codes: string[] };
};

export type NoticeArtifact = {
  source_name: string;
  source_relative_path: string;
  raw_exists: boolean;
  redacted_exists: boolean;
  redaction_key_exists: boolean;
  summary_exists: boolean;
  stale: boolean;
  raw_relative_path: string;
  redacted_relative_path: string;
  summary_relative_path: string;
  updated_at: string;
  redaction_counts: Record<string, number>;
  total_replacements: number;
};

export type NoticeAiJob = {
  job_id: string;
  status: "running" | "done" | "error" | "cancelled";
  operation: "summarize" | "redact";
  scope: "case" | "attachment";
  case_id: string;
  completed: number;
  total: number;
  percent: number;
  message: string;
  messages: string[];
  artifacts: NoticeArtifact[];
  errors: string[];
};
