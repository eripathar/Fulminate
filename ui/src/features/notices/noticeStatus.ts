import type { NoticeFollowUpType, NoticeStatusMode } from "./records";

export type NoticeStatusValues = {
  status_mode: string;
  custom_status: string;
  due_date: string;
  follow_up_type: string;
  follow_up_custom_text: string;
  follow_up_due_date: string;
};

function parseDate(value: string): Date | null {
  const normalized = String(value || "").trim();
  const iso = /^(\d{4})-(\d{2})-(\d{2})$/.exec(normalized);
  const dmy = /^(\d{2})\/(\d{2})\/(\d{4})$/.exec(normalized);
  const parts = iso ? [iso[1], iso[2], iso[3]] : dmy ? [dmy[3], dmy[2], dmy[1]] : null;
  if (!parts) return null;
  const date = new Date(Number(parts[0]), Number(parts[1]) - 1, Number(parts[2]));
  return Number.isNaN(date.getTime()) ? null : date;
}

export function formatNoticeDate(value: string): string {
  const date = parseDate(value);
  return date ? date.toLocaleDateString("en-GB") : "—";
}

export function dueLabel(value: string): string {
  const due = parseDate(value);
  if (!due) return "Not available";
  const today = new Date();
  today.setHours(0, 0, 0, 0);
  const days = Math.round((due.getTime() - today.getTime()) / 86_400_000);
  if (days < 0) return `${Math.abs(days)}d overdue!`;
  if (days === 0) return "Due today!";
  return `${days}d left!`;
}

export function primaryStatus(values: NoticeStatusValues): string {
  const mode = values.status_mode as NoticeStatusMode;
  if (mode === "auto_due") return dueLabel(values.due_date);
  if (mode === "responded") return "Responded";
  if (mode === "drop_order_received") return "Drop order rec'd";
  if (mode === "demand_order_received") return "Demand order rec'd";
  if (mode === "just_fyi") return "Just FYI";
  return values.custom_status.trim() || "Not available";
}

export function followUpStatus(values: NoticeStatusValues): { label: string; tooltip: string } | null {
  const type = values.follow_up_type as NoticeFollowUpType;
  if (!type || type === "none") return null;
  const name = type === "custom" ? values.follow_up_custom_text.trim() : type[0].toUpperCase() + type.slice(1);
  if (!name) return null;
  if (!values.follow_up_due_date) return { label: name, tooltip: "" };
  const date = parseDate(values.follow_up_due_date);
  return {
    label: `${name} · ${dueLabel(values.follow_up_due_date)}`,
    tooltip: date ? `${name} due: ${date.toLocaleDateString("en-GB", { day: "2-digit", month: "short", year: "numeric" })}` : "",
  };
}

export function statusTone(mode: string, dueDate = ""): "danger" | "warning" | "success" | "neutral" {
  if (mode === "demand_order_received") return "danger";
  if (mode === "auto_due" && dueLabel(dueDate).includes("overdue")) return "danger";
  if (mode === "responded" || mode === "drop_order_received") return "success";
  if (mode === "auto_due") return "warning";
  return "neutral";
}
