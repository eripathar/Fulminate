export type SchedulePreferences = {
  remindersEnabled: boolean;
  reminderMinutes: number;
  nativeNotifications: boolean;
  scheduleReminders: Record<string, { enabled: boolean; minutes: number }>;
};

const STORAGE_KEY = "fulminate:schedules:preferences:v1";
const DISMISSED_ACTIONS_STORAGE_KEY = "fulminate:schedules:dismissed-actions:v1";
const RUN_ID_PATTERN = /^task_[0-9a-f]{32}$/;
const MAX_DISMISSED_ACTIONS = 200;
const DEFAULTS: SchedulePreferences = {
  remindersEnabled: true,
  reminderMinutes: 15,
  nativeNotifications: true,
  scheduleReminders: {},
};

export function readSchedulePreferences(): SchedulePreferences {
  try {
    const source = JSON.parse(localStorage.getItem(STORAGE_KEY) || "{}") as Partial<SchedulePreferences>;
    const reminderMinutes = [5, 10, 15, 30, 60].includes(Number(source.reminderMinutes)) ? Number(source.reminderMinutes) : 15;
    const scheduleReminders = Object.fromEntries(
      Object.entries(source.scheduleReminders ?? {}).flatMap(([scheduleId, value]) => {
        if (!/^sch_[0-9a-f]{32}$/.test(scheduleId) || !value || typeof value !== "object") return [];
        const item = value as { enabled?: unknown; minutes?: unknown };
        return [[scheduleId, { enabled: item.enabled === true, minutes: [5, 10, 15, 30, 60].includes(Number(item.minutes)) ? Number(item.minutes) : reminderMinutes }]];
      }),
    );
    return {
      remindersEnabled: source.remindersEnabled !== false,
      reminderMinutes,
      nativeNotifications: source.nativeNotifications !== false,
      scheduleReminders,
    };
  } catch {
    return DEFAULTS;
  }
}

export function writeSchedulePreferences(value: SchedulePreferences): void {
  const safeValue: SchedulePreferences = {
    remindersEnabled: value.remindersEnabled === true,
    reminderMinutes: [5, 10, 15, 30, 60].includes(value.reminderMinutes) ? value.reminderMinutes : 15,
    nativeNotifications: value.nativeNotifications === true,
    scheduleReminders: Object.fromEntries(Object.entries(value.scheduleReminders).filter(([key]) => /^sch_[0-9a-f]{32}$/.test(key))),
  };
  localStorage.setItem(STORAGE_KEY, JSON.stringify(safeValue));
  window.dispatchEvent(new CustomEvent("fulminate:schedule-preferences"));
}

export function saveScheduleReminder(scheduleId: string, enabled: boolean, minutes: number): void {
  const settings = readSchedulePreferences();
  writeSchedulePreferences({
    ...settings,
    scheduleReminders: { ...settings.scheduleReminders, [scheduleId]: { enabled, minutes } },
  });
}

export function isScheduleActionDismissed(taskId: string): boolean {
  return readDismissedScheduleActions().includes(taskId);
}

export function dismissScheduleAction(taskId: string): void {
  if (!RUN_ID_PATTERN.test(taskId)) return;
  const dismissed = readDismissedScheduleActions();
  if (dismissed.includes(taskId)) return;
  try {
    localStorage.setItem(
      DISMISSED_ACTIONS_STORAGE_KEY,
      JSON.stringify([...dismissed, taskId].slice(-MAX_DISMISSED_ACTIONS)),
    );
  } catch {
    // Dismissal remains session-only when local storage is unavailable.
  }
}

function readDismissedScheduleActions(): string[] {
  try {
    const value = JSON.parse(localStorage.getItem(DISMISSED_ACTIONS_STORAGE_KEY) || "[]");
    return Array.isArray(value)
      ? value.filter((item): item is string => typeof item === "string" && RUN_ID_PATTERN.test(item))
      : [];
  } catch {
    return [];
  }
}
