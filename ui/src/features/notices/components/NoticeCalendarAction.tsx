import { ArrowUpRight, CalendarPlus } from "lucide-react";
import { useEffect, useId, useRef, useState, type KeyboardEvent } from "react";
import { useAppStatus } from "../../../app/status/AppStatusContext";
import { openExternalUrl } from "../../../lib/native";
import { noticeCalendarDates, noticeCalendarTitle, noticeCalendarUid, noticeCalendarUrl, serializeNoticeCalendar, type NoticeCalendarDetails, type NoticeDeadline } from "../noticeCalendar";
import { formatNoticeDate } from "../noticeStatus";
import type { NoticeView } from "../records";

type CalendarClick = "menu" | "google" | "outlook" | "ics";
// Keep "menu" for all choices, or set "google", "outlook", or "ics" for one-click access.
const CALENDAR_CLICK: { action: CalendarClick } = { action: "menu" };
const CALENDAR_CLICK_LABEL = {
  menu: "Add to calendar",
  google: "Open Google Calendar",
  outlook: "Open Outlook Calendar",
  ics: "Download .ics",
}[CALENDAR_CLICK.action];
// WebView2 can start reading the file after the click returns, so keep its temporary link alive for a while.
const CALENDAR_FILE_URL_LIFETIME_MS = 60_000;

export function NoticeDueDate({ notice, clientName, details }: { notice: NoticeView; clientName: string; details: NoticeCalendarDetails }) {
  if (notice.dueValue.kind !== "dated") {
    return notice.dueValue.kind === "not_applicable" ? "Not Applicable" : "Refer to notice document";
  }
  const date = notice.dueValue.date;
  return <span className="notice-calendar-line">{formatNoticeDate(date)}
    <NoticeCalendarAction key={date} date={date} deadline="due" clientName={clientName} details={details}
      noticeKey={notice.identityKind === "portal_id" ? notice.noticeKey : undefined} />
  </span>;
}

export function NoticeCalendarAction({ date, deadline, noticeKey, clientName, details, followUpType, unsaved, showWhenUnavailable }: {
  date: string;
  deadline: NoticeDeadline;
  noticeKey?: string;
  clientName?: string;
  details: NoticeCalendarDetails;
  followUpType?: string;
  unsaved?: boolean;
  showWhenUnavailable?: boolean;
}) {
  const id = useId();
  const trigger = useRef<HTMLButtonElement>(null);
  const menu = useRef<HTMLSpanElement>(null);
  const [open, setOpen] = useState(false);
  const [error, setError] = useState("");
  const { pushNotification } = useAppStatus();
  const showMenu = CALENDAR_CLICK.action === "menu";

  useEffect(() => {
    if (!open) return;
    const dismiss = (event: Event) => {
      const popup = menu.current;
      if (!popup?.matches(":popover-open")) return;
      if (event.target instanceof Node && popup.contains(event.target)) return;
      if (popup.contains(document.activeElement)) trigger.current?.focus({ preventScroll: true });
      popup.hidePopover();
    };
    window.addEventListener("resize", dismiss);
    window.addEventListener("scroll", dismiss, true);
    return () => {
      window.removeEventListener("resize", dismiss);
      window.removeEventListener("scroll", dismiss, true);
    };
  }, [open]);

  const deadlineLabel = deadline === "due" ? "Due date" : "Follow-up due date";
  const dates = noticeCalendarDates(date);
  if (!dates || !noticeKey || (showMenu && typeof globalThis.HTMLElement?.prototype.showPopover !== "function")) {
    if (!showWhenUnavailable) return null;
    const reason = dates ? "Calendar action unavailable" : `Set a ${deadlineLabel.toLowerCase()} to add to calendar`;
    return <span className="notice-calendar" title={reason}>
      <button type="button" className="notice-calendar__trigger" aria-label={reason} disabled>
        <CalendarPlus size={16} aria-hidden="true" />
      </button>
    </span>;
  }

  const dateLabel = date.split("-").reverse().join("/");
  const accessibleLabel = `${CALENDAR_CLICK_LABEL}: ${deadlineLabel} ${dateLabel}${unsaved ? " (unsaved)" : ""}`;
  const calendarEvent = { dates, title: noticeCalendarTitle(deadline, followUpType), clientName, details };

  function close() {
    if (!menu.current?.matches(":popover-open")) return;
    menu.current.hidePopover();
    trigger.current?.focus({ preventScroll: true });
  }

  function toggle() {
    const popup = menu.current;
    const button = trigger.current;
    if (!popup || !button) return;
    if (popup.matches(":popover-open")) return close();
    setError("");
    popup.showPopover();
    const anchor = button.getBoundingClientRect();
    const { width, height } = popup.getBoundingClientRect();
    const below = anchor.bottom + 4;
    const top = below + height <= window.innerHeight - 8 ? below : Math.max(8, anchor.top - height - 4);
    popup.style.left = `${Math.max(8, Math.min(anchor.left, window.innerWidth - width - 8))}px`;
    popup.style.top = `${top}px`;
    popup.querySelector("button")?.focus({ preventScroll: true });
  }

  function handleKeyDown(event: KeyboardEvent<HTMLSpanElement>) {
    if (event.key === "Enter" || event.key === " ") event.stopPropagation();
    if (event.key === "Escape" && menu.current?.matches(":popover-open")) {
      event.preventDefault();
      event.stopPropagation();
      close();
    }
  }

  function reportError(message: string) {
    if (showMenu) setError(message);
    else pushNotification(message, { severity: "error" });
  }

  async function openProvider(provider: "google" | "outlook") {
    setError("");
    try {
      await openExternalUrl(noticeCalendarUrl(provider, calendarEvent));
      close();
    } catch {
      reportError(showMenu ? "Could not open the calendar. Try Download .ics." : `Could not open ${provider === "google" ? "Google Calendar" : "Outlook Calendar"}.`);
    }
  }

  async function download() {
    if (!noticeKey) return;
    try {
      const contents = serializeNoticeCalendar(calendarEvent, await noticeCalendarUid(noticeKey, deadline));
      const url = URL.createObjectURL(new Blob([contents], { type: "text/calendar;charset=utf-8" }));
      const link = document.createElement("a");
      try {
        link.href = url;
        link.download = `GST_Deadline_${date}.ics`;
        link.hidden = true;
        document.body.appendChild(link);
        link.click();
      } finally {
        link.remove();
        window.setTimeout(() => URL.revokeObjectURL(url), CALENDAR_FILE_URL_LIFETIME_MS);
      }
      close();
    } catch {
      reportError("Could not prepare the calendar file.");
    }
  }

  function activate() {
    const { action } = CALENDAR_CLICK;
    if (action === "menu") toggle();
    else if (action === "ics") void download();
    else void openProvider(action);
  }

  return (
    <span className="notice-calendar" onClick={(event) => event.stopPropagation()} onKeyDown={handleKeyDown}>
      <button ref={trigger} type="button" className="notice-calendar__trigger" title={CALENDAR_CLICK_LABEL}
        aria-label={accessibleLabel} aria-expanded={showMenu ? open : undefined} aria-controls={showMenu ? id : undefined} onClick={activate}>
        <CalendarPlus size={16} aria-hidden="true" />
      </button>
      {showMenu && <span ref={menu} id={id} popover="auto" className="notice-calendar__popover" role="group"
        aria-label={accessibleLabel} onToggle={() => setOpen(Boolean(menu.current?.matches(":popover-open")))}>
        <button type="button" title="Opens Google Calendar with the client name and notice details" onClick={() => void openProvider("google")}>Google Calendar <ArrowUpRight size={14} aria-hidden="true" /></button>
        <button type="button" title="Opens Outlook Calendar with the client name and notice details" onClick={() => void openProvider("outlook")}>Outlook Calendar <ArrowUpRight size={14} aria-hidden="true" /></button>
        <button type="button" title="Downloads a file with the client name and notice details" onClick={() => void download()}>Download .ics</button>
        {error && <span className="notice-calendar__error" role="alert">{error}</span>}
      </span>}
    </span>
  );
}
