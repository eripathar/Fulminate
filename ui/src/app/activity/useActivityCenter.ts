import { useQuery, useQueryClient } from "@tanstack/react-query";
import { useEffect, useState } from "react";
import { isTauri, showMcpApprovalOverlay } from "../../lib/native";
import { fetchActivity, markActivityRead } from "./activityApi";
import { subscribeRuntimeChanges } from "../../api/runtimeChangeStream";
import type { ActivityDock, ActivityTab } from "./activityRecords";

const DOCK_KEY = "gst:activity:dock-position";
const TAB_KEY = "gst:activity:last-tab";
const COLLAPSED_KEY = "gst:activity:collapsed";
const RIGHT_OFFSET_KEY = "gst:activity:right-offset";

export function useActivityCenter(currentGstin: string) {
  const queryClient = useQueryClient();
  const [dock, setDockState] = useState<ActivityDock>(() => localStorage.getItem(DOCK_KEY) === "bottom" ? "bottom" : "right");
  const [tab, setTabState] = useState<ActivityTab>(() => localStorage.getItem(TAB_KEY) === "notifications" ? "notifications" : "queue");
  const [collapsed, setCollapsedState] = useState(() => localStorage.getItem(COLLAPSED_KEY) !== "false");
  const [rightOffset, setRightOffsetState] = useState(() => Number(localStorage.getItem(RIGHT_OFFSET_KEY) || "72"));
  const [overlayRevision, setOverlayRevision] = useState(0);
  const query = useQuery({
    queryKey: ["activity", currentGstin],
    queryFn: () => fetchActivity(currentGstin),
  });

  const setDock = (value: ActivityDock) => {
    setDockState(value);
    localStorage.setItem(DOCK_KEY, value);
  };
  const setCollapsed = (value: boolean) => {
    setCollapsedState(value);
    localStorage.setItem(COLLAPSED_KEY, String(value));
  };
  const setRightOffset = (value: number) => {
    const next = Math.max(72, Math.min(value, Math.max(72, window.innerHeight - 160)));
    setRightOffsetState(next);
    localStorage.setItem(RIGHT_OFFSET_KEY, String(next));
  };
  const setTab = (value: ActivityTab) => {
    setTabState(value);
    localStorage.setItem(TAB_KEY, value);
    if (value === "notifications") {
      const maximum = Math.max(0, ...(query.data?.notifications.map((item) => item.notification_id) ?? [0]));
      if (maximum) {
        void markActivityRead(maximum).then(() => queryClient.invalidateQueries({ queryKey: ["activity"] }));
      }
    }
  };

  useEffect(() => {
    const openNotifications = () => {
      setCollapsed(false);
      setTab("notifications");
    };
    const openQueue = () => {
      setCollapsed(false);
      setTab("queue");
    };
    window.addEventListener("fulminate:activity-notifications", openNotifications);
    window.addEventListener("fulminate:activity-queue", openQueue);
    const refreshNotifications = () => void queryClient.invalidateQueries({ queryKey: ["activity"] });
    window.addEventListener("fulminate:activity-notifications-updated", refreshNotifications);
    return () => {
      window.removeEventListener("fulminate:activity-notifications", openNotifications);
      window.removeEventListener("fulminate:activity-queue", openQueue);
      window.removeEventListener("fulminate:activity-notifications-updated", refreshNotifications);
    };
  }, [query.data?.notifications, queryClient]);

  useEffect(() => {
    const changed = () => { void queryClient.invalidateQueries({ queryKey: ["activity"] }); window.dispatchEvent(new Event("fulminate:schedule-runtime-changed")); };
    return subscribeRuntimeChanges(changed);
  }, [queryClient]);

  useEffect(() => {
    if (!isTauri()) return;
    let unlisten: (() => void) | undefined;
    void import("@tauri-apps/api/event").then(({ listen }) => listen("mcp-approval-overlay-closed", () => {
      setOverlayRevision((value) => value + 1);
    })).then((cleanup) => {
      unlisten = cleanup;
    }).catch(() => {});
    return () => unlisten?.();
  }, []);

  useEffect(() => {
    if (!isTauri()) return;
    let cancelled = false;
    const pending = (query.data?.activities ?? [])
      .filter((item) => (item.can_approve && item.approval_review?.source === "mcp") || (
        item.source_type === "task" && item.status === "action_required"
        && item.latest_message === "Select the purchase register in Fulminate."
      ))
      .sort((left, right) => (
        left.started_at.localeCompare(right.started_at)
        || left.source_job_id.localeCompare(right.source_job_id)
      ));
    void (async () => {
      for (const item of pending) {
        if (cancelled) return;
        const purpose = item.can_approve ? "approval" : "purchase_register";
        if (await showMcpApprovalOverlay(item.source_job_id, purpose)) return;
      }
    })();
    return () => {
      cancelled = true;
    };
  }, [overlayRevision, query.data?.revision]);

  return { query, dock, setDock, tab, setTab, collapsed, setCollapsed, rightOffset, setRightOffset };
}
