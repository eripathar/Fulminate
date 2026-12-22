import { lazy, Suspense, useEffect, useId, useLayoutEffect, useMemo, useRef, useState, type FocusEvent, type KeyboardEvent, type PointerEvent, type ReactNode } from "react";
import { useQuery } from "@tanstack/react-query";
import { createPortal } from "react-dom";
import { ChevronRight, Pencil, UserRound, X } from "lucide-react";
import { isRemoteBrowser } from "../../../api/runtimeMode";
import { LazyFeatureBoundary } from "../../../shared/components/LazyFeatureBoundary";
import { publicUpcomingKey, readUpcomingFeed, type PrivateUpcomingEvent, type UpcomingNoticeTarget } from "../upcomingApi";
import { buildUpcomingCalendar, type UpcomingEntry } from "../upcomingModel";
import "./upcoming.css";

const Instrument = lazy(() => import("./upcomingInstrument").then((module) => ({ default: module.UpcomingInstrument })));
const UpcomingNoticeEditor = lazy(() => import("../../notices/components/UpcomingNoticeEditor"));
const VISIBLE_UPCOMING = 6;
const NO_PRIVATE_EVENTS: readonly PrivateUpcomingEvent[] = [];
const WITHOUT_HOVER = "(hover: none)";
const SIDEBAR_MIN_WIDTH = 1080;
const DAY_MS = 86_400_000;
const IST_OFFSET_MS = 330 * 60_000;
const formatDate = new Intl.DateTimeFormat("en-GB", { day: "numeric", month: "short", timeZone: "UTC" });

function istDay(now: number) {
  return new Date(now + IST_OFFSET_MS).toISOString().slice(0, 10);
}

function useLocalDay() {
  const [today, setToday] = useState(() => istDay(Date.now()));
  useEffect(() => {
    let timer: number;
    function update() {
      const now = Date.now();
      setToday(istDay(now));
      window.clearTimeout(timer);
      const untilMidnight = DAY_MS - ((now + IST_OFFSET_MS) % DAY_MS);
      timer = window.setTimeout(update, untilMidnight + 10);
    }
    update();
    window.addEventListener("focus", update);
    document.addEventListener("visibilitychange", update);
    return () => {
      window.clearTimeout(timer);
      window.removeEventListener("focus", update);
      document.removeEventListener("visibilitychange", update);
    };
  }, []);
  return today;
}

function EventDate({ date }: { date: string }) {
  return <time dateTime={date}>{formatDate.format(new Date(`${date}T00:00:00Z`))}</time>;
}

function useEventPreview() {
  const [hovered, setHovered] = useState(false);
  const [focused, setFocused] = useState(false);
  return {
    open: hovered || focused,
    dismiss: () => { setHovered(false); setFocused(false); },
    pointerProps: {
      onPointerEnter: (event: PointerEvent) => { if (event.pointerType === "mouse") setHovered(true); },
      onPointerLeave: () => setHovered(false),
    },
    focusProps: {
      onFocus: (event: FocusEvent<HTMLDivElement>) => setFocused(event.target.matches(":focus-visible")),
      onBlur: (event: FocusEvent<HTMLDivElement>) => {
        if (!event.currentTarget.contains(event.relatedTarget)) setFocused(false);
      },
    },
  };
}

function EventDetails({ id, open, notice = false, children }: {
  id?: string;
  open: boolean;
  notice?: boolean;
  children: ReactNode;
}) {
  return <div id={id} className={notice ? "tu-details tu-notice-preview" : "tu-details"} aria-hidden={notice ? undefined : !open}>
    <div><p>{children}</p></div>
  </div>;
}

type EditNotice = (event: PrivateUpcomingEvent, trigger: HTMLButtonElement) => void;

function noticeLabel(event: PrivateUpcomingEvent, reminders: readonly PrivateUpcomingEvent[]) {
  const groupedUnread = event.kind !== "notice_unread" && reminders.some((reminder) => reminder.kind === "notice_unread");
  return [event.notice_type, groupedUnread ? "Unread" : ""].filter(Boolean).join(" · ");
}

function isOverdue(event: PrivateUpcomingEvent, today: string) {
  return event.kind !== "notice_unread" && Boolean(event.date && event.date < today);
}

function EditButton({ event, onEdit }: { event: PrivateUpcomingEvent; onEdit: EditNotice }) {
  return <button type="button" className="tu-edit" aria-label={`Edit notice for ${event.client_name}`} onClick={(click) => {
    click.stopPropagation();
    onEdit(event, click.currentTarget);
  }}><span><Pencil size={15} aria-hidden="true" /></span></button>;
}

function noticePreview(event: PrivateUpcomingEvent, reminders: readonly PrivateUpcomingEvent[]) {
  const responseDate = reminders.find((reminder) => reminder.kind === "notice_due")?.date;
  const dueDate = responseDate ?? event.due_on;
  const followUpDate = reminders.find((reminder) => reminder.kind === "notice_followup")?.date;
  if (!event.notice_type && !dueDate && !followUpDate && !event.status && !event.assigned_to) return null;
  return <>
    {event.notice_type && <span>{event.notice_type}</span>}
    {dueDate && <span>{responseDate ? "Response due" : "Response date"} <EventDate date={dueDate} /></span>}
    {followUpDate && <span>Follow-up <EventDate date={followUpDate} /></span>}
    {event.status && <span>{event.status}</span>}
    {event.assigned_to && <span className="tu-assignee" role="img" aria-label={`Assigned to ${event.assigned_to}`}>
      <UserRound size={13} aria-hidden="true" />
      <span>{event.assigned_to}</span>
    </span>}
  </>;
}

function EventRow({ entry, today, onOpenNotice, onEdit }: {
  entry: UpcomingEntry;
  today: string;
  onOpenNotice: (event: PrivateUpcomingEvent) => void;
  onEdit: EditNotice;
}) {
  const { primary: event, reminders } = entry;
  const [pinned, setPinned] = useState(false);
  const preview = useEventPreview();
  const previewId = useId();
  const isPublic = event.kind === "public";
  const details = isPublic ? event.message : noticePreview(event, reminders);
  const editable = !isPublic && event.editable === true && !isRemoteBrowser();
  const overdue = !isPublic && isOverdue(event, today);
  const reminderStatus = isPublic ? null : event.kind === "notice_followup" ? event.follow_up ?? "Follow-up" : event.status;
  const status = overdue ? "Overdue" : reminderStatus;
  const label = isPublic ? "" : noticeLabel(event, reminders) || event.title;
  const expanded = Boolean(details) && (pinned || preview.open);
  return <div className="tu-row" data-open={expanded} data-editable={editable} data-overdue={overdue}
    {...preview.pointerProps} {...preview.focusProps}
    onKeyDown={(key) => {
      if (key.key !== "Escape" || !expanded) return;
      if (!isPublic && !window.matchMedia(WITHOUT_HOVER).matches) key.preventDefault();
      setPinned(false);
      preview.dismiss();
    }}>
    <div className="tu-row-main">
      <button type="button" className="tu-row-button"
        aria-expanded={isPublic ? expanded : undefined}
        aria-describedby={!isPublic && details ? previewId : undefined}
        onClick={() => {
          if (event.kind !== "public") {
            onOpenNotice(event);
            return;
          }
          if (pinned) preview.dismiss();
          setPinned(!pinned);
        }}>
        <span className="tu-row-label">
          <strong>{isPublic ? event.title : event.client_name}</strong>
          {label && <small>{label}</small>}
        </span>
        {(event.date || status || editable) && <span className="tu-row-meta">
          <span className="tu-row-date">{event.date && <EventDate date={event.date} />}</span>
          {status && <span className="tu-status" data-follow-up={!isPublic && event.kind === "notice_followup"}>{status}</span>}
        </span>}
      </button>
      {editable && <EditButton event={event} onEdit={onEdit} />}
    </div>
    {details && <EventDetails id={isPublic ? undefined : previewId} open={expanded} notice={!isPublic}>
      {details}
    </EventDetails>}
  </div>;
}

function FeaturedNotice({ event, reminders, instrument, onOpenNotice, onEdit }: {
  event: PrivateUpcomingEvent;
  reminders: readonly PrivateUpcomingEvent[];
  instrument: ReactNode;
  onOpenNotice: (event: PrivateUpcomingEvent) => void;
  onEdit: EditNotice;
}) {
  const preview = useEventPreview();
  const previewId = useId();
  const details = noticePreview(event, reminders);
  const label = noticeLabel(event, reminders);
  const editable = event.editable === true && !isRemoteBrowser();
  function dismissPreview(key: KeyboardEvent) {
    if (key.key !== "Escape" || !preview.open || !details) return;
    if (!window.matchMedia(WITHOUT_HOVER).matches) key.preventDefault();
    preview.dismiss();
  }
  return <div className="tu-hero" data-editable={editable} {...preview.pointerProps} {...preview.focusProps} onKeyDown={dismissPreview}>
    <div className="tu-copy" data-open={preview.open}>
      <div className="tu-meta">
        {event.date && <EventDate date={event.date} />}
      </div>
      <h3><button type="button" className="tu-hero-link" aria-describedby={details ? previewId : undefined}
        onClick={() => onOpenNotice(event)}>
        {event.client_name}
      </button></h3>
      <p className="tu-hero-reason">{event.title}<ChevronRight size={14} aria-hidden="true" /></p>
      {label && <p className="tu-hero-type">{label}</p>}
      {details && <EventDetails id={previewId} open={preview.open} notice>{details}</EventDetails>}
    </div>
    {instrument}
    {editable && <EditButton event={event} onEdit={onEdit} />}
  </div>;
}

function fitPreview(body: HTMLElement, button: HTMLButtonElement, todayCount: number, capped: boolean, showAll: boolean) {
  const rows = Array.from(body.querySelectorAll<HTMLElement>(":scope > .tu-row"));
  for (const row of rows) row.hidden = false;
  button.hidden = false;
  if (showAll) return;

  const overflow = body.scrollHeight - body.clientHeight;
  const buttonSpace = button.offsetHeight + parseFloat(getComputedStyle(button).marginBlockEnd);
  button.hidden = !capped && (rows.length === 0 || overflow <= buttonSpace);
  if (button.hidden || overflow <= 0) return;

  // Keep the first Upcoming row ahead of extra Today rows when space is tight.
  const heights = rows.map((row) => row.getBoundingClientRect().height);
  let available = heights.reduce((total, height) => total + height, 0) - overflow;
  const upcomingHeight = heights[todayCount] ?? 0;
  const upcomingFits = upcomingHeight <= available;
  if (upcomingFits) available -= upcomingHeight;
  for (const [index, row] of rows.entries()) {
    if (index === todayCount) {
      row.hidden = !upcomingFits;
    } else {
      row.hidden = heights[index] > available || (index > 0 && rows[index - 1].hidden);
      if (!row.hidden) available -= heights[index];
    }
  }
}

export function Upcoming({
  privateEvents = NO_PRIVATE_EVENTS,
  privatePending = false,
  onOpenNotice,
}: {
  privateEvents?: readonly PrivateUpcomingEvent[];
  privatePending?: boolean;
  onOpenNotice: (event: PrivateUpcomingEvent) => boolean;
}) {
  const today = useLocalDay();
  const [showAll, setShowAll] = useState(false);
  const [wide, setWide] = useState(false);
  const [dialogOpen, setDialogOpen] = useState(false);
  const [dialogVisited, setDialogVisited] = useState(false);
  const [editTarget, setEditTarget] = useState<UpcomingNoticeTarget | null>(null);
  const placement = useRef<HTMLDivElement>(null);
  const list = useRef<HTMLDivElement>(null);
  const toggle = useRef<HTMLButtonElement>(null);
  const trigger = useRef<HTMLButtonElement>(null);
  const dialog = useRef<HTMLDialogElement>(null);
  const editOrigin = useRef<{ target: UpcomingNoticeTarget; button: HTMLButtonElement; dialogOpen: boolean } | null>(null);
  const dialogId = useId();
  const { data, isPending: publicPending, isPaused: publicPaused } = useQuery({
    queryKey: publicUpcomingKey,
    queryFn: ({ signal }) => readUpcomingFeed(signal),
    retry: false,
  });
  const loading = privatePending || (publicPending && !publicPaused);
  const horizon = new Date(Date.parse(`${today}T00:00:00Z`) + 45 * DAY_MS).toISOString().slice(0, 10);
  const { immediate, upcoming } = useMemo(
    () => buildUpcomingCalendar(data?.events ?? [], privateEvents, today, horizon),
    [data, horizon, privateEvents, today],
  );
  const featured = immediate[0] ?? upcoming[0];
  const hasPlacement = loading || Boolean(featured) || dialogOpen || editTarget !== null;
  useLayoutEffect(() => {
    const workspace = placement.current?.parentElement;
    if (!workspace) {
      setDialogOpen(false);
      return;
    }
    function update(workspace: HTMLElement) {
      const showSidebar = workspace.getBoundingClientRect().width >= SIDEBAR_MIN_WIDTH;
      if (showSidebar && dialog.current?.open) {
        dialog.current.close();
        setDialogOpen(false);
      }
      setWide(showSidebar);
      if (showSidebar === wide && (wide || dialogOpen) && list.current && toggle.current) {
        fitPreview(list.current, toggle.current, Math.max(0, immediate.length - 1), upcoming.length > VISIBLE_UPCOMING, showAll);
      }
    }
    update(workspace);
    const instrument = list.current?.querySelector(".tu-instrument");
    const observer = new ResizeObserver(() => {
      if (instrument?.clientHeight) observer.unobserve(instrument);
      update(workspace);
    });
    observer.observe(workspace);
    if (instrument && !instrument.clientHeight) observer.observe(instrument);
    return () => observer.disconnect();
  }, [hasPlacement, wide, dialogOpen, loading, immediate, upcoming, showAll]);
  useLayoutEffect(() => {
    if (!editTarget && dialogOpen && !dialog.current?.contains(document.activeElement)) {
      dialog.current?.querySelector("button")?.focus({ preventScroll: true });
    }
  }, [dialogOpen, editTarget, privateEvents]);
  if (!hasPlacement) return null;

  const isToday = immediate.length > 0;
  const rows = (showAll ? upcoming : upcoming.slice(0, VISIBLE_UPCOMING)).slice(isToday ? 0 : 1);
  const primary = featured?.primary;
  function openNotice(event: PrivateUpcomingEvent) {
    if (onOpenNotice(event)) dialog.current?.close();
  }
  function editNotice(event: PrivateUpcomingEvent, button: HTMLButtonElement) {
    const target = { client_id: event.client_id, notice_key: event.notice_key };
    editOrigin.current = { target, button, dialogOpen: dialog.current?.open === true };
    dialog.current?.close();
    setEditTarget(target);
  }
  function closeEditor(target: UpcomingNoticeTarget) {
    const origin = editOrigin.current;
    if (origin?.target !== target) return;
    editOrigin.current = null;
    setEditTarget(null);
    if (origin?.dialogOpen && dialog.current?.isConnected && !dialog.current.open) {
      dialog.current.showModal();
      setDialogOpen(true);
    }
    requestAnimationFrame(() => {
      if (origin?.button.isConnected) origin.button.focus({ preventScroll: true });
      else dialog.current?.querySelector("button")?.focus({ preventScroll: true });
    });
  }
  function renderRow(entry: UpcomingEntry) {
    return <EventRow key={entry.id} entry={entry} today={today} onOpenNotice={openNotice} onEdit={editNotice} />;
  }
  const firstHeading = loading ? <span className="tu-loading-heading" aria-hidden="true" /> : featured && (
    <h2 className="tu-heading">{isToday ? "Today" : "Upcoming"}</h2>
  );
  const instrument = <div className="tu-instrument"><Suspense><Instrument visible={wide || dialogOpen} /></Suspense></div>;
  const calendar = loading ? <div className="tu-loading" role="status" aria-label="Loading reminders" /> : featured && primary ? <>
    {primary.kind === "public" ? <div className="tu-hero">
      <div className="tu-copy">
        <div className="tu-meta">{isToday && "Today · "}<EventDate date={primary.date} /></div>
        <h3>{primary.title}</h3>
        <p>{primary.message}</p>
      </div>
      {instrument}
    </div> : <FeaturedNotice key={featured.id} event={primary} reminders={featured.reminders}
      instrument={instrument} onOpenNotice={openNotice} onEdit={editNotice} />}
    {immediate.slice(1).map(renderRow)}
    {isToday && upcoming.length > 0 && <h2 className="tu-next">Upcoming</h2>}
    {rows.map(renderRow)}
  </> : <p role="status">No upcoming reminders.</p>;
  const body = <div ref={list} className={wide ? "tu-body" : "tu-dialog-body"} data-show-all={showAll}>{calendar}</div>;
  const more = !loading && featured && <button ref={toggle} className="tu-more" type="button" aria-expanded={showAll} onClick={() => {
    if (showAll && list.current) list.current.scrollTop = 0;
    setShowAll(!showAll);
  }}>{showAll ? "Show less" : "Show all"}</button>;

  return <div ref={placement} className={`tu-placement${wide ? " tu-placement--wide" : ""}`}>
    {wide ? <aside className="tu-panel" aria-label="Today and Upcoming"><header>{firstHeading}</header>{body}{more}</aside> : <>
      <button ref={trigger} type="button" className="tu-open" aria-haspopup="dialog" aria-controls={dialogId}
        onClick={() => {
          dialog.current?.showModal();
          setDialogVisited(true);
          setDialogOpen(true);
        }}>
        Upcoming
      </button>
      <dialog ref={dialog} id={dialogId} className="tu-dialog" aria-label="Upcoming"
        onClose={() => {
          setDialogOpen(false);
          if (!editOrigin.current) trigger.current?.focus({ preventScroll: true });
        }}>
        <header className="tu-dialog-header">
          {dialogVisited && firstHeading}
          <button type="button" className="tu-dialog-close" aria-label="Close Upcoming" onClick={() => dialog.current?.close()}>
            <X size={20} aria-hidden="true" />
          </button>
        </header>
        {dialogVisited && <>{body}{more}</>}
      </dialog>
    </>}
    {editTarget && createPortal(<LazyFeatureBoundary label="Edit Notice" onClose={() => closeEditor(editTarget)}>
      <UpcomingNoticeEditor target={editTarget} clientName={privateEvents.find((event) => event.client_id === editTarget.client_id && event.notice_key === editTarget.notice_key)?.client_name} onClose={() => closeEditor(editTarget)} />
    </LazyFeatureBoundary>, document.body)}
  </div>;
}
