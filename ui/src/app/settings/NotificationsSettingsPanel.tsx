import { useState } from "react";
import { readSchedulePreferences, writeSchedulePreferences, type SchedulePreferences } from "../../features/automations/schedulePreferences";

export function NotificationsSettingsPanel() {
  const [settings, setSettings] = useState<SchedulePreferences>(readSchedulePreferences);
  function update(patch: Partial<SchedulePreferences>) {
    const next = { ...settings, ...patch };
    setSettings(next);
    writeSchedulePreferences(next);
  }
  return <div className="unified-settings-page" data-settings-page="notifications">
    <section className="unified-settings-group" aria-label="Schedule reminders">
      <label className="unified-settings-row"><span><strong>Schedule reminders</strong><small>Show reminders (use Windows when not active).</small></span><select aria-label="Schedule reminders" value={settings.remindersEnabled ? settings.reminderMinutes : 0} onChange={(event) => { const minutes = Number(event.target.value); update({ remindersEnabled: minutes > 0, reminderMinutes: minutes > 0 ? minutes : settings.reminderMinutes }); }}>{[[0, "None"], ...[5, 10, 15, 30, 60].map((minutes) => [minutes, `${minutes} mins before`] as const)].map(([value, label]) => <option key={value} value={value}>{label}</option>)}</select></label>
    </section>
  </div>;
}
