import { useState, type ReactNode } from "react";
import { PageHeader } from "../../../shared/components/PageHeader";
import { ApiError } from "../../../api/requestTransport";
import {
  useSavedUpcomingNotice, useUpcomingClientNotices, type SavedUpcomingNotice, type UpcomingNoticeTarget,
} from "../../clients/upcomingApi";
import "./upcoming-saved-notices.css";

const dateFormat = new Intl.DateTimeFormat("en-GB", { day: "numeric", month: "short", year: "numeric", timeZone: "UTC" });

function dateLabel(date: string) {
  return dateFormat.format(new Date(`${date}T00:00:00Z`));
}

export function UpcomingNoticeFields({ notice }: { notice: SavedUpcomingNotice }) {
  return <dl className="tu-notice-detail">
    {notice.notice_type && <><dt>Notice type</dt><dd>{notice.notice_type}</dd></>}
    {notice.issued_on && <><dt>Issued</dt><dd>{dateLabel(notice.issued_on)}</dd></>}
    {notice.status && <><dt>Status</dt><dd>{notice.status}</dd></>}
    {notice.due_on && <><dt>Response date</dt><dd>{dateLabel(notice.due_on)}</dd></>}
    {notice.follow_up && <><dt>Follow-up</dt><dd>{notice.follow_up}{notice.follow_up_on && <> · {dateLabel(notice.follow_up_on)}</>}</dd></>}
    {notice.view_status !== "seen" && <><dt>Unread</dt><dd>{notice.view_status === "updated" ? "Updated" : "New"}</dd></>}
  </dl>;
}

export function UpcomingHostNotice({
  target, onBack, renderPage,
}: {
  target: UpcomingNoticeTarget;
  onBack: () => void;
  renderPage: (notice?: SavedUpcomingNotice) => ReactNode;
}) {
  const { data, lastVerified, failed } = useSavedUpcomingNotice(target);
  // Retain the mounted page during ordinary rechecks to preserve its local view state.
  return <>
    {!data && <section className="upcoming-client-notices">
      <PageHeader title="GST Notices & Orders" onBack={onBack} />
      <p role="status">{failed ? "The saved notice is no longer available." : "Checking access to the saved notice…"}</p>
    </section>}
    {lastVerified && <div className="upcoming-host-notices" hidden={!data}>{renderPage(lastVerified)}</div>}
  </>;
}

export function UpcomingClientNotices({
  clientId, clientName, noticeKey, onBack,
}: {
  clientId: string;
  clientName: string;
  noticeKey?: string;
  onBack: () => void;
}) {
  const [cursors, setCursors] = useState([""]);
  const { data, pending, error } = useUpcomingClientNotices(clientId, noticeKey, cursors[cursors.length - 1]);
  const notices = data?.notices.filter((notice) => notice.notice_key !== data.selected?.notice_key) ?? [];
  const nextCursor = data?.next_cursor;
  const changed = error instanceof ApiError && error.status === 409;
  return <section className="upcoming-client-notices">
    <PageHeader title="GST Notices & Orders" badge="Read only" subtext={data ? clientName : undefined} onBack={onBack} />
    {!data ? <>
      <p role="status">{pending ? "Checking access to saved notices…" : changed ? "Saved notices changed." : "Saved notices are unavailable."}</p>
      {changed && <button type="button" className="ghost-button" onClick={() => setCursors([""])}>Return to first page</button>}
    </> : <>
      {data.selected ? <section className="upcoming-selected-notice" aria-label="Selected notice">
        <h2>Selected notice</h2>
        <UpcomingNoticeFields notice={data.selected} />
      </section> : noticeKey && <p role="status">The selected notice is unavailable.</p>}
      {!data.notices.length && !data.selected && <p>No saved notices on this page.</p>}
      {notices.map((notice) => <details className="upcoming-saved-notice" key={notice.notice_key}>
        <summary>
          {notice.notice_type || "GST notice"}
          {notice.issued_on && <span> · {dateLabel(notice.issued_on)}</span>}
        </summary>
        <UpcomingNoticeFields notice={notice} />
      </details>)}
      {(cursors.length > 1 || nextCursor) && <nav className="upcoming-notice-pages" aria-label="Saved notice pages">
        {cursors.length > 1 && <button type="button" className="ghost-button" onClick={() => setCursors(cursors.slice(0, -1))}>Previous</button>}
        {nextCursor && <button type="button" className="ghost-button" onClick={() => setCursors([...cursors, nextCursor])}>Next</button>}
      </nav>}
    </>}
  </section>;
}
