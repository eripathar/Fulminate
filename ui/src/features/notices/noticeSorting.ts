import { getNoticeEffectiveValues } from "./noticeEffectiveState";
import type { CanonicalNoticeField, NoticeOverrides, NoticeView } from "./records";

export type NoticeSortKey = "caseId" | CanonicalNoticeField;
export type NoticeSort = { key: NoticeSortKey; ascending: boolean } | null;

function valueFor(notice: NoticeView, overlays: Record<string, NoticeOverrides>, key: NoticeSortKey): string {
  if (key === "caseId") return notice.caseId;
  return getNoticeEffectiveValues(notice, overlays[notice.caseId])[key];
}

export function sortNotices(notices: NoticeView[], overlays: Record<string, NoticeOverrides>, sort: NoticeSort): NoticeView[] {
  if (!sort) return [...notices];
  return notices.map((notice, index) => ({ notice, index })).sort((left, right) => {
    const compared = valueFor(left.notice, overlays, sort.key).localeCompare(
      valueFor(right.notice, overlays, sort.key), undefined, { numeric: true, sensitivity: "base" },
    );
    return (sort.ascending ? compared : -compared) || left.index - right.index;
  }).map(({ notice }) => notice);
}
