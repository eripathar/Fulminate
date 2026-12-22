export type NoticeDeadline = "due" | "follow-up";

export function noticeCalendarDates(value: string) {
  if (!/^\d{4}-\d{2}-\d{2}$/.test(value) || value.startsWith("0000-")) return null;
  const nextDay = new Date(`${value}T00:00:00Z`);
  if (Number.isNaN(nextDay.getTime()) || nextDay.toISOString().slice(0, 10) !== value) return null;
  nextDay.setUTCDate(nextDay.getUTCDate() + 1);
  if (nextDay.getUTCFullYear() > 9999) return null;
  return { start: value, end: nextDay.toISOString().slice(0, 10) };
}

export function noticeCalendarTitle(deadline: NoticeDeadline, followUpType?: string) {
  if (deadline === "due") return "GST Notice Due";
  switch (followUpType) {
    case "appeal": return "GST Appeal Due";
    case "payment": return "GST Payment Due";
    case "hearing": return "GST Hearing";
    default: return "GST Follow-up Due";
  }
}

type CalendarDates = NonNullable<ReturnType<typeof noticeCalendarDates>>;
export type NoticeCalendarDetails = { notice_type?: string; period?: string; description?: string };
type CalendarEvent = { dates: CalendarDates; title: string; clientName?: string; details?: NoticeCalendarDetails };

const compact = (date: string) => date.replace(/-/g, "");

function titleWithClient(title: string, clientName?: string) {
  const name = clientName?.trim();
  return name ? `${title} - ${name}` : title;
}

function calendarDescription(details: NoticeCalendarDetails = {}) {
  return [
    ["Notice type", details.notice_type?.trim()],
    ["Period", details.period?.trim()],
    ["Notice description", details.description?.trim()],
  ].flatMap(([label, value]) => value ? [`${label}: ${value}`] : []).join("\n");
}

export function noticeCalendarUrl(provider: "google" | "outlook", { dates, title, clientName, details }: CalendarEvent) {
  const description = calendarDescription(details);
  const summary = titleWithClient(title, clientName);
  if (provider === "google") {
    const query = new URLSearchParams({
      action: "TEMPLATE",
      text: summary,
      dates: `${compact(dates.start)}/${compact(dates.end)}`,
      ctz: "Asia/Kolkata",
    });
    if (description) query.set("details", description);
    return `https://calendar.google.com/calendar/render?${query}`;
  }
  const query = new URLSearchParams({
    path: "/calendar/action/compose",
    rru: "addevent",
    subject: summary,
    startdt: dates.start,
    enddt: dates.end,
    allday: "true",
  });
  if (description) query.set("body", description);
  return `https://outlook.office.com/calendar/0/deeplink/compose?${query}`;
}

function escapeText(value: string) {
  return value.replace(/\\/g, "\\\\").replace(/\r\n?|\n/g, "\\n").replace(/[,;]/g, "\\$&");
}

function foldLine(line: string) {
  const encoder = new TextEncoder();
  let result = "";
  let length = 0;
  for (const character of line) {
    const bytes = encoder.encode(character).length;
    if (length + bytes > 75) {
      result += "\r\n ";
      length = 1;
    }
    result += character;
    length += bytes;
  }
  return result;
}

// The UID is a one-way hash of the notice key, so the exported file never carries the app's notice identifier.
const CALENDAR_UID_LABEL = "fulminate-notice-calendar-v1";
const CALENDAR_UID_PATTERN = /^[a-f0-9]{64}@fulminate$/;

export async function noticeCalendarUid(noticeKey: string, deadline: NoticeDeadline) {
  if (!/^[a-f0-9]{64}$/.test(noticeKey)) throw new Error("Invalid notice identity.");
  const kind = deadline === "due" ? "original" : "followup";
  const digest = await crypto.subtle.digest("SHA-256", new TextEncoder().encode(`${CALENDAR_UID_LABEL}\0${noticeKey}\0${kind}`));
  const hex = [...new Uint8Array(digest)].map((byte) => byte.toString(16).padStart(2, "0")).join("");
  return `${hex}@fulminate`;
}

export function serializeNoticeCalendar(
  { dates, title, clientName, details }: CalendarEvent,
  uid: string,
  now = new Date(),
) {
  if (!CALENDAR_UID_PATTERN.test(uid)) throw new Error("Invalid calendar identity.");
  const summary = titleWithClient(title, clientName);
  const description = calendarDescription(details);
  return [
    "BEGIN:VCALENDAR",
    "VERSION:2.0",
    "PRODID:-//Fulminate//Notice Tracker//EN",
    "CALSCALE:GREGORIAN",
    "BEGIN:VEVENT",
    `UID:${uid}`,
    `DTSTAMP:${now.toISOString().replace(/[-:]/g, "").slice(0, 15)}Z`,
    `DTSTART;VALUE=DATE:${compact(dates.start)}`,
    `DTEND;VALUE=DATE:${compact(dates.end)}`,
    `SUMMARY:${escapeText(summary)}`,
    ...(description ? [`DESCRIPTION:${escapeText(description)}`] : []),
    "CATEGORIES:GST,COMPLIANCE",
    "CLASS:PRIVATE",
    "TRANSP:TRANSPARENT",
    "END:VEVENT",
    "END:VCALENDAR",
    "",
  ].map(foldLine).join("\r\n");
}
