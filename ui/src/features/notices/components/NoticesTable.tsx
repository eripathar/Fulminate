import { ChevronDown, ChevronRight, Pencil } from "lucide-react";
import { lazy, Suspense } from "react";
import { PortalCasesTable, type PortalCaseColumn } from "../../../shared/components/portal-cases/PortalCasesTable";
import { PortalReadBadge } from "../../../shared/components/portal-cases/PortalReadBadge";
import { getNoticeEffectiveValues } from "../noticeEffectiveState";
import { formatNoticeDate } from "../noticeStatus";
import type { NoticeOverrides, NoticeView } from "../records";
import type { NoticeSort, NoticeSortKey } from "../noticeSorting";
import { NoticeDueDate } from "./NoticeCalendarAction";
import { NoticeStatusCell } from "./NoticeStatusCell";

const NoticeDetails = lazy(() => import("./NoticeDetails").then((module) => ({ default: module.NoticeDetails })));
const COLUMNS: Array<{ key: NoticeSortKey; label: string; priority?: string }> = [
  { key: "caseId", label: "Notice / Order ID" }, { key: "period", label: "Period" }, { key: "notice_type", label: "Type" },
  { key: "description", label: "Notice / Order Description", priority: "portal-cases-priority-low" }, { key: "issue_date", label: "Date of Issuance" },
  { key: "due_date", label: "Due Date" }, { key: "status_mode", label: "Status" },
  { key: "assigned_to", label: "Assigned To", priority: "portal-cases-priority-low" }, { key: "notes", label: "Notes / Comments", priority: "portal-cases-priority-low" },
];
function SortMark({ column, sort }: { column: NoticeSortKey; sort: NoticeSort }) { return <span className="notice-sort-mark" aria-hidden="true">{sort?.key !== column ? "↕" : sort.ascending ? "↑" : "↓"}</span>; }
function displayValue(value: string) { return value === "—" ? <span className="portal-cases-table__empty">{value}</span> : value; }

export function NoticesTable(props: {
  notices: NoticeView[]; overlays: Record<string, NoticeOverrides>;
  clientName: string;
  expanded: Record<string, boolean>; selectedCaseId: string; sort: NoticeSort; detailedAvailable: boolean;
  context: { clientId: string; gstin: string; gstinFolder: string; baseDir: string };
  onSelect: (key: string) => void; onToggle: (key: string) => void; onSort: (key: NoticeSortKey) => void;
  onEdit: (notice: NoticeView) => void; onViewStatusToggle: (key: string, seen: boolean) => void;
}) {
  const columns: PortalCaseColumn<NoticeView>[] = COLUMNS.map((column) => {
    const layoutClass = column.key === "caseId"
      ? "portal-cases-table__identity"
      : column.key === "issue_date" || column.key === "due_date"
        ? "portal-cases-table__date"
        : `portal-cases-table__${column.key}`;
    const className = `${layoutClass}${column.key === "due_date" ? " notice-calendar-column" : ""}${column.priority ? ` ${column.priority}` : ""}`;
    return {
      key: column.key,
      header: <button type="button" onClick={() => props.onSort(column.key)}>{column.label}<SortMark column={column.key} sort={props.sort} /></button>,
      headerClassName: className,
      cellClassName: className,
      ariaSort: props.sort?.key === column.key ? (props.sort.ascending ? "ascending" : "descending") : "none",
      render: (notice) => {
      const values = getNoticeEffectiveValues(notice, props.overlays[notice.noticeKey]);
      if (column.key === "caseId") return <><span className="u-mono-code">{notice.portalNoticeId || "ID pending"}</span><PortalReadBadge read={notice.viewStatus === "seen"} viewStatus={notice.viewStatus} onToggle={() => props.onViewStatusToggle(notice.noticeKey, notice.viewStatus !== "seen")} /></>;
      if (column.key === "period") return displayValue(values.period || "—");
      if (column.key === "notice_type") return displayValue(values.notice_type || "—");
      if (column.key === "description") return <span title={values.description || undefined}>{displayValue(values.description || "—")}</span>;
      if (column.key === "issue_date") return displayValue(formatNoticeDate(values.issue_date));
      if (column.key === "due_date") return <NoticeDueDate notice={notice} clientName={props.clientName} details={values} />;
      if (column.key === "status_mode") return <NoticeStatusCell values={values} notice={notice} clientName={props.clientName} />;
      return displayValue(values[column.key] || "—");
      },
    };
  });
  return <PortalCasesTable rows={props.notices} columns={columns} rowKey={(notice) => notice.noticeKey}
    rowClassName={(notice) => props.selectedCaseId === notice.noticeKey ? "notice-row notice-row--selected" : "notice-row"}
    onRowActivate={(notice) => props.onSelect(notice.noticeKey)}
    {...(props.detailedAvailable ? {
      renderLeadingHeader: () => null,
      leadingColumnLabel: "Expand notice details",
      renderLeadingCell: (notice: NoticeView) => <button className="notice-row__toggle" type="button" aria-label={props.expanded[notice.noticeKey] ? "Collapse notice details" : "Expand notice details"} onClick={(event) => { event.stopPropagation(); props.onToggle(notice.noticeKey); }}>{props.expanded[notice.noticeKey] ? <ChevronDown size={16} /> : <ChevronRight size={16} />}</button>,
    } : {})}
    renderActionHeader={() => "Action"}
    renderActionCell={(notice) => <button className="portal-case-edit" type="button" disabled={notice.identityKind === "provisional"} onClick={(event) => { event.stopPropagation(); props.onEdit(notice); }}><Pencil size={14} /> Edit</button>}
    {...(props.detailedAvailable ? {
      isExpanded: (notice: NoticeView) => Boolean(props.expanded[notice.noticeKey]),
      renderDetailRow: (notice: NoticeView) => <Suspense fallback={<p>Loading notice details...</p>}><NoticeDetails notice={notice} context={props.context} /></Suspense>,
    } : {})}
    wrapperClassName="notices-table-wrap" />;
}
