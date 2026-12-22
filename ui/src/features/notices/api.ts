import { requestBlob, requestJson } from "../../api/client";
import type { CanonicalNoticePage, CanonicalNoticeSummary, DueValue } from "./records";

export const noticeKeys = {
  list: (clientId: string, filter = "all", sort = "portal_order", direction = "asc") => ["notices", "list", clientId, filter, sort, direction] as const,
  details: (clientId: string, noticeKey: string) => ["notices", "details", clientId, noticeKey] as const,
  history: (clientId: string, noticeKey: string) => ["notices", "history", clientId, noticeKey] as const,
};

const query = (params: Record<string, string>) => new URLSearchParams(params).toString();

export function fetchNotices(clientId: string, options: { cursor?: string; filter?: string; sort?: string; direction?: string } = {}) {
  return requestJson<CanonicalNoticePage>(`/api/notices?${query({
    client_id: clientId, cursor: options.cursor ?? "", filter: options.filter ?? "all",
    sort: options.sort ?? "portal_order", direction: options.direction ?? "asc",
  })}`);
}

export function fetchNoticeDetails(clientId: string, noticeKey: string) {
  return requestJson<{ notice_key: string; case: Record<string, unknown> | null; linked_notices: Array<{ notice_key: string; noticeOrderId: string }> }>(
    `/api/notices/${encodeURIComponent(noticeKey)}/details?${query({ client_id: clientId })}`,
  );
}

export function fetchUpcomingNoticeForEdit(clientId: string, noticeKey: string, signal: AbortSignal) {
  return requestJson<CanonicalNoticeSummary & { upcoming_binding: string }>(`/api/notices/upcoming/edit?${query({ client_id: clientId, notice_key: noticeKey })}`, { signal });
}

export function fetchNoticeHistory(clientId: string, noticeKey: string, cursor = "") {
  return requestJson<{ history: Array<{ at: string; edited_by: string; field_name: string; action: string; old_value: unknown; new_value: unknown }>; next_cursor: string }>(
    `/api/notices/${encodeURIComponent(noticeKey)}/history?${query({ client_id: clientId, cursor })}`,
  );
}

export function saveNoticeEffectiveFields(noticeKey: string, payload: {
  clientId: string; expectedEditRevision: number; editedBy: string;
  upcomingBinding?: string;
  updates: Record<string, string | DueValue>;
}) {
  return requestJson<{ notice: CanonicalNoticeSummary; aggregate_counts: Record<string, number>; store_revision: number; discovery_revision: number }>(`/api/notices/${encodeURIComponent(noticeKey)}/effective-fields`, {
    method: "PATCH",
    body: JSON.stringify({ client_id: payload.clientId, expected_edit_revision: payload.expectedEditRevision, edited_by: payload.editedBy, updates: payload.updates, upcoming_binding: payload.upcomingBinding }),
  });
}

export function setNoticeViewStatus(payload: { clientId: string; noticeKeys?: string[]; filter?: string; seen: boolean }) {
  return requestJson<{ updated_count: number; notices: CanonicalNoticeSummary[]; aggregate_counts: Record<string, number>; store_revision: number; discovery_revision: number }>("/api/notices/view-status", {
    method: "PATCH",
    body: JSON.stringify({ client_id: payload.clientId, notice_keys: payload.noticeKeys ?? [], filter: payload.filter ?? "", seen: payload.seen }),
  });
}

export function exportNotices(payload: { clientId: string; noticeKeys?: string[]; filter?: string }) {
  return requestBlob("/api/notices/export", {
    method: "POST", body: JSON.stringify({ client_id: payload.clientId, notice_keys: payload.noticeKeys ?? [], filter: payload.filter ?? "" }),
  });
}

export function startNoticeSync(payload: { clientId: string; sessionId?: string | null; mode?: "basic" | "detailed" }) {
  return requestJson<{ job_id: string; status: string }>("/api/notices/sync", {
    method: "POST", body: JSON.stringify({ client_id: payload.clientId, session_id: payload.sessionId ?? "", mode: payload.mode ?? "detailed" }),
  });
}

export function pauseNoticeSync(jobId: string) { return requestJson<{ status: string }>(`/api/notices/sync/${encodeURIComponent(jobId)}/pause`, { method: "POST" }); }
export function endNoticeSync(jobId: string) { return requestJson<{ status: string }>(`/api/notices/sync/${encodeURIComponent(jobId)}/end`, { method: "POST" }); }
export function resumeNoticeSync(jobId: string, payload: { clientId: string; sessionId?: string | null }) {
  return requestJson<{ status: string }>(`/api/notices/sync/${encodeURIComponent(jobId)}/resume`, { method: "POST", body: JSON.stringify({ client_id: payload.clientId, session_id: payload.sessionId ?? "", mode: "detailed" }) });
}

export function fetchNoticeSync(jobId: string) {
  return requestJson<{
    status: "running" | "done" | "error" | "paused" | "ended" | "stopped"; mode: "basic" | "detailed"; pause_reason: string; last_message: string; messages: string[];
    completed_case_ids: string[]; resolved_notice_ids: string[]; remaining_notice_ids: string[];
    summary?: { dashboard_rows: number; cases_checked: number; new_count: number; updated_count: number; unchanged_count: number; failed_count: number; new_file_count: number; reused_file_count: number; partial: boolean; issue_codes: string[] };
  }>(`/api/notices/sync/progress/${encodeURIComponent(jobId)}`);
}

export function openNoticesFolder(clientId: string) {
  return requestJson<{ opened: boolean }>("/api/notices/open-folder", { method: "POST", body: JSON.stringify({ client_id: clientId }) });
}

export function openNoticePath(path: string, context: { clientId: string }) {
  return requestJson<{ opened: boolean }>("/api/notices/open-path", { method: "POST", body: JSON.stringify({ client_id: context.clientId, path }) });
}
