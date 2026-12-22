export type RecurrenceKind = "manual" | "once" | "hourly" | "daily" | "weekly" | "monthly" | "yearly" | "custom";

export type RecurrenceDraft = {
  kind: RecurrenceKind;
  time: string;
  weekdays: number[];
  monthDays: number[];
  hourlyInterval: number;
  yearMonth: number;
  yearDay: number;
  onceAt: string;
  customCron: string;
};

export type ScheduleTriggerDraft = { triggerKind: "cron"; cron: string; runAt: "" } | { triggerKind: "date"; cron: ""; runAt: string } | { triggerKind: "manual"; cron: ""; runAt: "" };
export type MonthlyDatesParseResult = { monthDays: number[]; error: string };

const WEEKDAYS = ["sun", "mon", "tue", "wed", "thu", "fri", "sat"];
const WEEKDAY_LABELS = ["Sunday", "Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday"];
const MONTH_LABELS = ["January", "February", "March", "April", "May", "June", "July", "August", "September", "October", "November", "December"];
export const HOURLY_INTERVALS = [1, 2, 3, 4, 6, 8, 12];

export const DEFAULT_RECURRENCE: RecurrenceDraft = {
  kind: "monthly", time: "10:00", weekdays: [1], monthDays: [14], hourlyInterval: 2,
  yearMonth: 1, yearDay: 14, onceAt: "", customCron: "",
};

export function parseMonthlyDates(value: string): MonthlyDatesParseResult {
  const tokens = value.trim().split(/[\s,]+/).filter(Boolean);
  if (!tokens.length) return { monthDays: [], error: "Enter at least one date." };
  if (tokens.some((token) => !/^\d+$/.test(token))) return { monthDays: [], error: "Use dates from 1 to 31, separated by commas or spaces." };
  const monthDays = [...new Set(tokens.map(Number))].sort((left, right) => left - right);
  if (monthDays.some((day) => day < 1 || day > 31)) return { monthDays: [], error: "Use dates from 1 to 31." };
  return { monthDays, error: "" };
}

function timeParts(value: string): [number, number] {
  const [hour, minute] = value.split(":").map(Number);
  return [Number.isInteger(hour) ? hour : 8, Number.isInteger(minute) ? minute : 0];
}

export function recurrenceToCron(draft: RecurrenceDraft): string {
  const [hour, minute] = timeParts(draft.time);
  if (draft.kind === "hourly") return `0 */${draft.hourlyInterval} * * *`;
  if (draft.kind === "daily") return `${minute} ${hour} * * *`;
  if (draft.kind === "weekly") {
    if (!draft.weekdays.length) throw new Error("Choose at least one weekday.");
    return `${minute} ${hour} * * ${[...draft.weekdays].sort((a, b) => a - b).map((day) => WEEKDAYS[day]).join(",")}`;
  }
  if (draft.kind === "monthly") {
    if (!draft.monthDays.length) throw new Error("Choose at least one date.");
    return `${minute} ${hour} ${[...draft.monthDays].sort((a, b) => a - b).join(",")} * *`;
  }
  if (draft.kind === "yearly") return `${minute} ${hour} ${draft.yearDay} ${draft.yearMonth} *`;
  if (draft.kind === "custom") {
    if (!draft.customCron.trim()) throw new Error("Enter a cron expression.");
    return draft.customCron.trim();
  }
  throw new Error("Choose a date and time.");
}

export function recurrenceToTrigger(draft: RecurrenceDraft): ScheduleTriggerDraft {
  if (draft.kind === "manual") return { triggerKind: "manual", cron: "", runAt: "" };
  if (draft.kind !== "once") return { triggerKind: "cron", cron: recurrenceToCron(draft), runAt: "" };
  if (!/^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}$/.test(draft.onceAt)) throw new Error("Choose a date and time.");
  const runAt = new Date(`${draft.onceAt}:00+05:30`);
  if (Number.isNaN(runAt.getTime()) || runAt.getTime() <= Date.now()) throw new Error("Choose a future date and time.");
  return { triggerKind: "date", cron: "", runAt: runAt.toISOString() };
}

export function describeRecurrence(cron: string): string {
  const [minute, hour, monthDay, month, weekday] = cron.trim().split(/\s+/);
  if (!weekday) return `Cron: ${cron}`;
  if (minute === "0" && hour.startsWith("*/") && monthDay === "*" && weekday === "*") return `Every ${hour.slice(2)} hours, aligned to the clock`;
  if (!/^\d+$/.test(minute) || !/^\d+$/.test(hour)) return `Cron: ${cron}`;
  const time = `${String(Number(hour)).padStart(2, "0")}:${String(Number(minute)).padStart(2, "0")}`;
  if (monthDay !== "*" && month !== "*" && weekday === "*") return `Yearly on ${MONTH_LABELS[Number(month) - 1] ?? month} ${monthDay}, at ${time}`;
  if (monthDay !== "*" && month === "*" && weekday === "*") return `Monthly on ${monthDay.split(",").join(", ")} at ${time}`;
  if (monthDay === "*" && month === "*" && weekday !== "*") {
    const days = weekday.split(",").map((value) => WEEKDAY_LABELS[WEEKDAYS.indexOf(value)] ?? value).join(", ");
    return `Weekly on ${days}, at ${time}`;
  }
  if (monthDay === "*" && month === "*" && weekday === "*") return `Daily at ${time}`;
  return `Cron: ${cron}`;
}

export function describeScheduleTrigger(triggerKind: string, cron: string, runAt: string): string {
  if (triggerKind === "manual") return "Manual — runs only when you click Run now";
  if (triggerKind !== "date") return describeRecurrence(cron);
  const value = new Date(runAt);
  return Number.isNaN(value.getTime()) ? "One-time schedule" : `Once on ${value.toLocaleString("en-IN", { timeZone: "Asia/Kolkata" })}`;
}

export function cronToDraft(cron: string): RecurrenceDraft | null {
  const expression = cron.trim();
  const fields = expression.split(/\s+/);
  if (fields.length !== 5) return null;
  const [minute, hour, monthDay, month, weekday] = fields;
  if (!/^\d+$/.test(minute)) return null;
  let draft: RecurrenceDraft;
  if (minute === "0" && hour.startsWith("*/") && monthDay === "*" && month === "*" && weekday === "*") {
    const interval = Number(hour.slice(2));
    if (!HOURLY_INTERVALS.includes(interval)) return null;
    draft = { ...DEFAULT_RECURRENCE, kind: "hourly", hourlyInterval: interval };
  } else {
    if (!/^\d+$/.test(hour)) return null;
    const time = `${hour.padStart(2, "0")}:${minute.padStart(2, "0")}`;
    if (monthDay !== "*" && month !== "*" && weekday === "*") {
      draft = { ...DEFAULT_RECURRENCE, kind: "yearly", time, yearMonth: Number(month), yearDay: Number(monthDay) };
    } else if (monthDay !== "*" && month === "*" && weekday === "*") {
      const monthDays = monthDay.split(",").map(Number);
      if (monthDays.some((day) => !Number.isInteger(day) || day < 1 || day > 31)) return null;
      draft = { ...DEFAULT_RECURRENCE, kind: "monthly", time, monthDays };
    } else if (monthDay === "*" && month === "*" && weekday !== "*") {
      const weekdays = weekday.split(",").map((day) => WEEKDAYS.indexOf(day));
      if (weekdays.includes(-1)) return null;
      draft = { ...DEFAULT_RECURRENCE, kind: "weekly", time, weekdays };
    } else if (monthDay === "*" && month === "*" && weekday === "*") {
      draft = { ...DEFAULT_RECURRENCE, kind: "daily", time };
    } else {
      return null;
    }
  }
  return recurrenceToCron(draft) === expression ? draft : null;
}
