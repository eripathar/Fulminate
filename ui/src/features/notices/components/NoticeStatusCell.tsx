import { followUpStatus, primaryStatus, statusTone, type NoticeStatusValues } from "../noticeStatus";
import type { NoticeView } from "../records";
import { PortalStatusCell } from "../../../shared/components/portal-cases/PortalStatusCell";
import { NoticeCalendarAction } from "./NoticeCalendarAction";
import type { NoticeCalendarDetails } from "../noticeCalendar";

export function NoticeStatusCell({ values, notice, clientName }: { values: NoticeStatusValues & NoticeCalendarDetails; notice: NoticeView; clientName: string }) {
  const followUp = followUpStatus(values);
  const due = notice.dueValue;
  const primary = values.status_mode === "auto_due" && due.kind === "not_applicable" ? "Not Applicable" : values.status_mode === "auto_due" && due.kind === "unclear" ? "Refer to notice document" : primaryStatus(values);
  const date = values.follow_up_due_date;
  const secondary = followUp && <span className="notice-calendar-line">
    <span title={followUp.tooltip || undefined}>{followUp.label}</span>
    <NoticeCalendarAction key={date} date={date} deadline="follow-up" followUpType={values.follow_up_type} clientName={clientName} details={values}
      noticeKey={notice.identityKind === "portal_id" ? notice.noticeKey : undefined} />
  </span>;
  return <PortalStatusCell primary={primary} secondary={secondary} tone={statusTone(values.status_mode, values.due_date)} />;
}
