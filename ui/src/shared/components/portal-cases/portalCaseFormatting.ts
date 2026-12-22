const EMPTY_VALUE = "—";

function validIsoDate(value: string) {
  const match = /^(\d{4})-(\d{2})-(\d{2})$/.exec(value);
  if (!match) return false;
  const [year, month, day] = match.slice(1).map(Number);
  const date = new Date(Date.UTC(year, month - 1, day));
  return date.getUTCFullYear() === year && date.getUTCMonth() === month - 1 && date.getUTCDate() === day;
}

export function formatPortalApplicationDate(value: string): string {
  const trimmed = value.trim();
  if (!trimmed) return EMPTY_VALUE;
  return validIsoDate(trimmed) ? `${trimmed.slice(8, 10)}/${trimmed.slice(5, 7)}/${trimmed.slice(0, 4)}` : value;
}

export function formatPortalApplicationPeriod(value: string): string {
  const trimmed = value.trim();
  const match = /^(\d{4})-(0[1-9]|1[0-2])$/.exec(trimmed);
  if (!trimmed) return EMPTY_VALUE;
  return match ? `${["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"][Number(match[2]) - 1]} ${match[1]}` : value;
}
