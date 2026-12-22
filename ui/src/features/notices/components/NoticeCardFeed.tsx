import { Pencil } from "lucide-react";
import { PortalReadBadge } from "../../../shared/components/portal-cases/PortalReadBadge";
import { getNoticeEffectiveValues } from "../noticeEffectiveState";
import { formatNoticeDate } from "../noticeStatus";
import type { NoticeOverrides, NoticeView } from "../records";
import { NoticeDueDate } from "./NoticeCalendarAction";
import { NoticeStatusCell } from "./NoticeStatusCell";

type Props = {
  notices: NoticeView[];
  clientName: string;
  overlays: Record<string, NoticeOverrides>;
  onEdit: (notice: NoticeView) => void;
  onViewStatusToggle: (key: string, seen: boolean) => void;
};

export function NoticeCardFeed({ notices, clientName, overlays, onEdit, onViewStatusToggle }: Props) {
  return <div className="notice-card-feed">
    {notices.map((notice) => {
      const values = getNoticeEffectiveValues(notice, overlays[notice.noticeKey]);
      return <article className="notice-card" key={notice.noticeKey} data-notice-key={notice.noticeKey}>
        <header className="notice-card__header">
          <div><strong className="u-mono-code">{notice.portalNoticeId || "ID pending"}</strong><PortalReadBadge read={notice.viewStatus === "seen"} viewStatus={notice.viewStatus} onToggle={() => onViewStatusToggle(notice.noticeKey, notice.viewStatus !== "seen")} /></div>
          <button className="portal-case-edit" type="button" disabled={notice.identityKind === "provisional"} onClick={() => onEdit(notice)}><Pencil size={14} /> Edit</button>
        </header>
        <p className="notice-card__meta">Period: <b>{values.period || "—"}</b><span>{values.notice_type || "—"}</span></p>
        <div className="notice-card__description"><small>Notice / Order Description</small><strong>{values.description || "—"}</strong></div>
        <div className="notice-card__details">
          <div><small>Date of Issuance</small><strong>{formatNoticeDate(values.issue_date)}</strong></div>
          <div><small>Due Date</small><em><NoticeDueDate notice={notice} clientName={clientName} details={values} /></em></div>
          <div><small>Status</small><NoticeStatusCell values={values} notice={notice} clientName={clientName} /></div>
          <div><small>Assigned To / Notes</small><strong>{values.assigned_to || values.notes || "—"}</strong></div>
        </div>
      </article>;
    })}
  </div>;
}
