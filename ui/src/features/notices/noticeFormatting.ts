export function displayNoticeValue(value: unknown): string {
  const text = String(value ?? "").trim();
  return text && !["NA", "N/A", "NONE", "NULL"].includes(text.toUpperCase()) ? text : "Not available";
}

export function formatNoticeTimestamp(value: string): string {
  if (!value) return "Not synced yet";
  const date = new Date(value);
  return Number.isNaN(date.getTime()) ? value : date.toLocaleString();
}
