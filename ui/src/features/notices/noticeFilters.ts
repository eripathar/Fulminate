import { getNoticeEffectiveValues } from "./noticeEffectiveState";
import type { NoticeOverrides, NoticeView } from "./records";

export type NoticeQuickFilter = "all" | "overdue" | "due_3" | "due_7" | "responded" | "dropped" | "not_applicable" | "due_unclear";
export const QUICK_FILTER_LABELS: Record<NoticeQuickFilter, string> = {
  all: "All", overdue: "Overdue", due_3: "Due ≤3d", due_7: "Due ≤7d", responded: "Responded",
  dropped: "Dropped", not_applicable: "Not Applicable", due_unclear: "Due Unclear",
};

function dueDays(notice: NoticeView): number | null {
  if (notice.dueValue.kind !== "dated") return null;
  const date = new Date(`${notice.dueValue.date}T00:00:00`);
  const today = new Date(); today.setHours(0, 0, 0, 0);
  return Math.round((date.getTime() - today.getTime()) / 86_400_000);
}

export function noticeMatchesFilter(notice: NoticeView, overrides: NoticeOverrides | undefined, filter: NoticeQuickFilter): boolean {
  if (filter === "all") return true;
  if (filter === "not_applicable") return notice.dueValue.kind === "not_applicable";
  if (filter === "due_unclear") return notice.dueValue.kind === "unclear";
  const mode = getNoticeEffectiveValues(notice, overrides).status_mode;
  if (filter === "responded") return mode === "responded";
  if (filter === "dropped") return mode === "drop_order_received";
  const days = dueDays(notice);
  if (mode !== "auto_due" || days == null) return false;
  if (filter === "overdue") return days < 0;
  if (filter === "due_3") return days >= 0 && days <= 3;
  return days >= 0 && days <= 7;
}

export function quickFilterCounts(notices: NoticeView[], overlays: Record<string, NoticeOverrides>): Record<NoticeQuickFilter, number> {
  return (Object.keys(QUICK_FILTER_LABELS) as NoticeQuickFilter[]).reduce((counts, filter) => {
    counts[filter] = notices.filter((notice) => noticeMatchesFilter(notice, overlays[notice.noticeKey], filter)).length;
    return counts;
  }, {} as Record<NoticeQuickFilter, number>);
}
