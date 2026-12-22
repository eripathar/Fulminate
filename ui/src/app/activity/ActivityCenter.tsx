import { useRef, type PointerEvent as ReactPointerEvent } from "react";
import { Activity, Bell, Dock, PanelBottomClose, PanelRightClose, X } from "lucide-react";
import { clearActivityNotifications, clearCompletedActivities } from "./activityApi";
import { ActivityNotificationsTab } from "./ActivityNotificationsTab";
import { ActivityQueueTab } from "./ActivityQueueTab";
import { useActivityCenter } from "./useActivityCenter";
import { BrowserMcpApproval } from "./BrowserMcpApproval";
import { isTauri } from "../../lib/native";
import { isScopedRemote } from "../../api/runtimeMode";

export function ActivityCenter({ currentGstin = "" }: { currentGstin?: string }) {
  const state = useActivityCenter(currentGstin);
  const snapshot = state.query.data;
  const refresh = () => void state.query.refetch();
  const compactRightDock = state.dock === "right";
  const browserApproval = !isTauri() ? (
    <BrowserMcpApproval items={snapshot?.activities ?? []} refresh={refresh} />
  ) : null;
  const dragStateRef = useRef({ dragging: false, moved: false, suppressClick: false });
  const handleRightDockPointerDown = (event: ReactPointerEvent<HTMLElement>) => {
    if (!compactRightDock) return;
    if (event.currentTarget.tagName === "HEADER" && (event.target as HTMLElement | null)?.closest("button")) {
      return;
    }
    const startY = event.clientY;
    const startTop = state.rightOffset;
    const dragTarget = event.currentTarget;
    dragStateRef.current.dragging = true;
    dragStateRef.current.moved = false;
    event.preventDefault();
    dragTarget.setPointerCapture?.(event.pointerId);

    const onPointerMove = (moveEvent: PointerEvent) => {
      if (Math.abs(moveEvent.clientY - startY) > 2) {
        dragStateRef.current.moved = true;
      }
      state.setRightOffset(startTop + (moveEvent.clientY - startY));
    };
    const onPointerUp = () => {
      if (dragStateRef.current.moved) {
        dragStateRef.current.suppressClick = true;
        window.setTimeout(() => {
          dragStateRef.current.suppressClick = false;
        }, 0);
      }
      dragStateRef.current.dragging = false;
      window.removeEventListener("pointermove", onPointerMove);
      window.removeEventListener("pointerup", onPointerUp);
      window.removeEventListener("pointercancel", onPointerUp);
      window.removeEventListener("blur", onPointerUp);
      dragTarget.removeEventListener("lostpointercapture", onPointerUp);
    };

    window.addEventListener("pointermove", onPointerMove);
    window.addEventListener("pointerup", onPointerUp);
    window.addEventListener("pointercancel", onPointerUp);
    window.addEventListener("blur", onPointerUp);
    dragTarget.addEventListener("lostpointercapture", onPointerUp);
  };

  if (state.collapsed) {
    return (
      <>
        <button
          type="button"
          className={`activity-collapsed activity-collapsed--${state.dock}`}
          style={state.dock === "right" ? { top: `${state.rightOffset}px` } : undefined}
          onClick={() => {
            if (dragStateRef.current.suppressClick) return;
            state.setCollapsed(false);
          }}
          onPointerDown={state.dock === "right" ? handleRightDockPointerDown : undefined}
          aria-label="Open Activity and Notifications"
        >
          {state.dock === "right" ? (
            <>
              <span title="Activity"><Activity size={14} aria-hidden="true" /><strong>{snapshot?.active_count ?? 0}</strong></span>
              <span title="Notifications"><Bell size={14} aria-hidden="true" /><strong>{snapshot?.unread_count ?? 0}</strong></span>
            </>
          ) : (
            <>
              <span><Activity size={13} aria-hidden="true" /> Activity <strong>{snapshot?.active_count ?? 0}</strong></span>
              <span><Bell size={13} aria-hidden="true" /> Notifications <strong>{snapshot?.unread_count ?? 0}</strong></span>
              <em title={snapshot?.activities.find((item) => ["queued", "running", "stopping", "action_required"].includes(item.status))?.latest_message || undefined}>{snapshot?.activities.find((item) => ["queued", "running", "stopping", "action_required"].includes(item.status))?.latest_message ?? ""}</em>
            </>
          )}
        </button>
        {browserApproval}
      </>
    );
  }

  return (
    <>
    <aside className={`activity-center activity-center--${state.dock}`} aria-label="Activity and Notifications">
      <header
        className={`activity-center__header${compactRightDock ? " activity-center__header--drag" : ""}`}
        onPointerDown={compactRightDock ? handleRightDockPointerDown : undefined}
      >
        <nav>
          <button className={state.tab === "queue" ? "active" : ""} type="button" title="Activity" aria-label="Activity" onClick={() => state.setTab("queue")}><Activity size={14} aria-hidden="true" /> Activity <span>{snapshot?.active_count ?? 0}</span></button>
          <button className={state.tab === "notifications" ? "active" : ""} type="button" title="Notifications" aria-label="Notifications" onClick={() => state.setTab("notifications")}><Bell size={14} aria-hidden="true" /> Notifications <span>{snapshot?.unread_count ?? 0}</span></button>
        </nav>
        <div>
          <button
            type="button"
            title={state.dock === "bottom" ? "Dock right" : "Dock bottom"}
            aria-label={state.dock === "bottom" ? "Dock activity center to right" : "Dock activity center to bottom"}
            onClick={() => state.setDock(state.dock === "bottom" ? "right" : "bottom")}
          >
            {state.dock === "bottom" ? <PanelRightClose size={16} aria-hidden="true" /> : <PanelBottomClose size={16} aria-hidden="true" />}
          </button>
          <button type="button" title="Collapse" aria-label="Collapse activity center" onClick={() => state.setCollapsed(true)}><X size={16} aria-hidden="true" /></button>
        </div>
      </header>
      <div className="activity-center__body">
        {state.query.error ? <p className="activity-empty">Activity service is temporarily unavailable.</p> : null}
        {state.tab === "queue" ? <ActivityQueueTab compact={compactRightDock} items={snapshot?.activities ?? []} refresh={refresh} /> : <ActivityNotificationsTab compact={compactRightDock} items={snapshot?.notifications ?? []} />}
      </div>
      {!isScopedRemote() ? <footer className="activity-center__footer">
        <button type="button" onClick={() => void (state.tab === "queue" ? clearCompletedActivities() : clearActivityNotifications()).then(refresh)}>
          {state.tab === "queue" ? "Clear completed" : "Clear notifications"}
        </button>
      </footer> : null}
    </aside>
    {browserApproval}
    </>
  );
}
