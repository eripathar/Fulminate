import type { ScheduleRecord } from "./api";

export function chooseScheduleDemo(): number {
  const value = window.prompt("Open Schedules demo flow (1-10):", "6");
  const flow = Number(value);
  return Number.isInteger(flow) && flow >= 1 && flow <= 10 ? flow : 0;
}

export function getDemoSchedule(): ScheduleRecord {
  return {
    schedule_id: "sch_00000000000000000000000000000000",
    name: "Monthly GSTR 2B Download",
    tool_ref: "fetch_returns@1",
    target: { kind: "segment", value: "monthly" },
    period: { policy: "previous_month", periods: [] },
    arguments: { artifacts: ["gstr2b_json"], overwrite_policy: "skip_existing" },
    cron: "0 8 12 * *",
    trigger_kind: "cron",
    run_at: "",
    timezone: "Asia/Kolkata",
    misfire_policy: "run_once",
    revision: 1,
    enabled: true,
    reminder_enabled: true,
    reminder_minutes: 15,
    created_at: "",
    updated_at: "",
  };
}
