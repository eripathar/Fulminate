import type { CanonicalNoticeField, EditableNoticeField, NoticeOverrides, NoticeView } from "./records";

export const NOTICE_EDIT_FIELDS: CanonicalNoticeField[] = [
  "notice_type", "description", "period", "issue_date", "due_date", "status_mode",
  "custom_status", "follow_up_type", "follow_up_custom_text", "follow_up_due_date",
  "assigned_to", "notes",
];

const LEGACY_FIELDS: EditableNoticeField[] = ["status", "timeline", "fy", "due"];

export function getBaseNoticeField(notice: NoticeView, field: EditableNoticeField): string {
  const base: Record<EditableNoticeField, string> = {
    notice_type: notice.baseNoticeType,
    description: notice.baseDescription,
    period: notice.basePeriod,
    issue_date: notice.baseIssueDate,
    due_date: notice.baseDueDate,
    status_mode: notice.baseStatusMode,
    custom_status: notice.baseCustomStatus,
    follow_up_type: notice.baseFollowUpType,
    follow_up_custom_text: notice.baseFollowUpCustomText,
    follow_up_due_date: notice.baseFollowUpDueDate,
    assigned_to: notice.baseAssignedTo,
    notes: notice.baseNotes,
    status: notice.legacyStatus,
    timeline: notice.legacyTimeline,
    fy: notice.basePeriod,
    due: notice.baseDueDate,
  };
  return base[field];
}

export function getNoticeBaseValues(notice: NoticeView): Record<EditableNoticeField, string> {
  return Object.fromEntries([...NOTICE_EDIT_FIELDS, ...LEGACY_FIELDS].map((field) => [field, getBaseNoticeField(notice, field)])) as Record<EditableNoticeField, string>;
}

export function getNoticeEffectiveValues(notice: NoticeView, overrides: NoticeOverrides | undefined): Record<EditableNoticeField, string> {
  const values = getNoticeBaseValues(notice);
  for (const field of [...NOTICE_EDIT_FIELDS, ...LEGACY_FIELDS]) {
    if (overrides?.[field] != null) values[field] = String(overrides[field]);
  }
  if (overrides?.fy != null && overrides.period == null) values.period = values.fy;
  if (overrides?.due != null && overrides.due_date == null) values.due_date = values.due;
  if (overrides?.status != null && overrides.status_mode == null) {
    values.status_mode = "custom";
    values.custom_status = values.status;
  }
  return values;
}

export function getNoticeEditValues(notice: NoticeView, overrides: NoticeOverrides | undefined): Record<CanonicalNoticeField, string> {
  const values = getNoticeEffectiveValues(notice, overrides);
  return Object.fromEntries(NOTICE_EDIT_FIELDS.map((field) => [field, values[field]])) as Record<CanonicalNoticeField, string>;
}
