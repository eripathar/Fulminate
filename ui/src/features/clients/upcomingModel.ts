import type { PrivateUpcomingEvent, PublicUpcomingEvent } from "./upcomingApi";

type CalendarEvent = PublicUpcomingEvent | PrivateUpcomingEvent;

export type UpcomingEntry = {
  id: string;
  primary: CalendarEvent;
  reminders: PrivateUpcomingEvent[];
};

function todayPriority(event: CalendarEvent, today: string) {
  if (event.kind === "notice_unread") return 3;
  if (event.kind === "public") return 2;
  return event.date && event.date < today ? 0 : 1;
}

function byDate(a: CalendarEvent, b: CalendarEvent) {
  return (a.date ?? "").localeCompare(b.date ?? "") || a.id.localeCompare(b.id);
}

function group(section: string, events: CalendarEvent[]): UpcomingEntry[] {
  const entries = new Map<string, UpcomingEntry>();
  for (const event of events) {
    const identity = event.kind === "public" ? [event.kind, event.id] : [event.client_id, event.notice_key];
    const id = JSON.stringify([section, ...identity]);
    const entry: UpcomingEntry = entries.get(id) ?? { id, primary: event, reminders: [] };
    if (event.kind !== "public") entry.reminders.push(event);
    entries.set(id, entry);
  }
  return [...entries.values()];
}

export function buildUpcomingCalendar(
  publicEvents: readonly PublicUpcomingEvent[],
  privateEvents: readonly PrivateUpcomingEvent[],
  today: string,
  horizon: string,
) {
  const immediate: CalendarEvent[] = publicEvents.filter((event) => event.date === today);
  const future: CalendarEvent[] = publicEvents.filter((event) => event.date > today && event.date <= horizon);
  for (const event of privateEvents) {
    if (event.kind === "notice_unread" || (event.date && event.date <= today)) immediate.push(event);
    else if (event.date && event.date <= horizon) future.push(event);
  }
  immediate.sort((a, b) => todayPriority(a, today) - todayPriority(b, today) || byDate(a, b));
  future.sort(byDate);
  return { immediate: group("today", immediate), upcoming: group("upcoming", future) };
}
