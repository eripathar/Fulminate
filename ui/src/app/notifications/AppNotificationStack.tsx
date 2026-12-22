import { useCallback, useEffect, useRef, useState, useSyncExternalStore } from "react";
import {
  getLocalServiceConnectionSnapshot,
  isLocalServiceShuttingDown,
  retryLocalServiceConnection,
  setLocalServiceShuttingDown,
  subscribeLocalServiceConnection,
  type LocalServiceConnectionSnapshot,
} from "../../api/localServiceRecovery";
import { WorkspaceIcon } from "../shell/WorkspaceIcon";
import { isTauri } from "../../lib/native";
import { useAppStatus } from "../status/AppStatusContext";

const SUCCESS_DISMISS_MS = 5000;
const WARNING_DISMISS_MS = 8000;
const AFTER_HOVER_DISMISS_MS = 3000;
const EXIT_DURATION_MS = 140;
const CONNECTION_NOTICE_DELAY_MS = 1000;
const CONNECTION_SUCCESS_DISMISS_MS = 3000;

export function AppNotificationStack() {
  const { notifications } = useAppStatus();
  const connectionNotice = useConnectionNotice();
  const shuttingDown = useSyncExternalStore(subscribeLocalServiceConnection, isLocalServiceShuttingDown, isLocalServiceShuttingDown);

  useEffect(() => {
    if (!isTauri()) return;
    let disposed = false;
    const unlisten: Array<() => void> = [];
    void import("@tauri-apps/api/event").then(async ({ listen }) => {
      for (const [event, value] of [["desktop-shutdown-started", true], ["desktop-shutdown-cancelled", false]] as const) {
        const unsubscribe = await listen(event, () => {
          setLocalServiceShuttingDown(value);
        });
        if (disposed) unsubscribe();
        else unlisten.push(unsubscribe);
      }
    });
    return () => { disposed = true; unlisten.forEach((unsubscribe) => unsubscribe()); };
  }, []);

  if (!shuttingDown && !notifications.length && !connectionNotice) {
    return null;
  }

  return (
    <div className="app-notification-stack" aria-live="polite" aria-label="Application notifications">
      {shuttingDown ? (
        <article className="app-notification-toast app-notification-toast--connection app-notification-toast--connection-reconnecting" role="status">
          <div className="app-notification-toast__glow" aria-hidden="true" />
          <div className="app-notification-toast__shine" aria-hidden="true" />
          <div className="app-notification-toast__content">
            <p>Shutting down…</p>
            <div className="app-notification-toast__shutdown-detail">Until the next mission.</div>
          </div>
          <span className="app-notification-toast__spinner" aria-hidden="true" />
        </article>
      ) : <>
        {connectionNotice ? <LocalServiceConnectionToast snapshot={connectionNotice} /> : null}
        {notifications.map((item) => <AppNotificationToast item={item} key={item.id} />)}
      </>}
    </div>
  );
}

function useConnectionNotice(): LocalServiceConnectionSnapshot | null {
  const snapshot = useSyncExternalStore(
    subscribeLocalServiceConnection,
    getLocalServiceConnectionSnapshot,
    getLocalServiceConnectionSnapshot,
  );
  const [visible, setVisible] = useState<LocalServiceConnectionSnapshot | null>(null);
  const incidentWasVisible = useRef(false);

  useEffect(() => {
    let timer: number | undefined;
    if (snapshot.phase === "connected") {
      if (!incidentWasVisible.current) {
        setVisible(null);
        return undefined;
      }
      setVisible(snapshot);
      timer = window.setTimeout(() => {
        incidentWasVisible.current = false;
        setVisible(null);
      }, CONNECTION_SUCCESS_DISMISS_MS);
    } else {
      const elapsed = Date.now() - (snapshot.incidentStartedAt ?? Date.now());
      const show = () => {
        incidentWasVisible.current = true;
        setVisible(snapshot);
      };
      timer = window.setTimeout(show, Math.max(0, CONNECTION_NOTICE_DELAY_MS - elapsed));
    }
    return () => window.clearTimeout(timer);
  }, [snapshot]);

  return visible;
}

function LocalServiceConnectionToast({ snapshot }: { snapshot: LocalServiceConnectionSnapshot }) {
  const reconnecting = snapshot.phase === "reconnecting";
  const connected = snapshot.phase === "connected";
  const authenticationFailure = snapshot.reason === "authentication";
  const title = reconnecting
    ? "Reconnecting"
    : connected
      ? "Connected again"
      : authenticationFailure
        ? "Secure connection failed"
        : "Connection lost";
  const message = reconnecting
    ? "Connecting…"
    : connected
      ? "Connected."
      : authenticationFailure
        ? "Could not refresh secure access."
        : "Connection lost. Please try again.";

  return (
    <article className={`app-notification-toast app-notification-toast--connection app-notification-toast--connection-${snapshot.phase}`} role="status">
      <div className="app-notification-toast__glow" aria-hidden="true" />
      <div className="app-notification-toast__shine" aria-hidden="true" />
      <div className="app-notification-toast__content">
        <div className="app-notification-toast__eyebrow">{title}</div>
        <p>{message}</p>
      </div>
      {reconnecting ? (
        <span className="app-notification-toast__spinner" aria-hidden="true" />
      ) : connected ? (
        <span className="app-notification-toast__status-icon app-notification-toast__status-icon--success">
          <WorkspaceIcon name="check_circle" />
        </span>
      ) : (
        <button className="app-notification-toast__retry" type="button" onClick={() => void retryLocalServiceConnection()}>
          <WorkspaceIcon name="warning" />
          Retry
        </button>
      )}
    </article>
  );
}

function AppNotificationToast({ item }: { item: import("../status/AppStatusContext").AppNotification }) {
  const { dismissNotification } = useAppStatus();
  const [leaving, setLeaving] = useState(false);
  const timersRef = useRef<number[]>([]);
  const { id, message } = item;
  const warning = item.severity === "error" || item.severity === "warning" || /warning|failed|error|skipped|missing|cancel|limit|unavailable|not available/i.test(message);
  const persistent = item.dismissAfterMs === null;

  const clearTimers = useCallback(() => {
    timersRef.current.forEach((timer) => window.clearTimeout(timer));
    timersRef.current = [];
  }, []);

  const scheduleDismiss = useCallback((duration: number) => {
    clearTimers();
    timersRef.current = [
      window.setTimeout(() => setLeaving(true), Math.max(0, duration - EXIT_DURATION_MS)),
      window.setTimeout(() => dismissNotification(id), duration),
    ];
  }, [clearTimers, dismissNotification, id]);

  useEffect(() => {
    if (persistent) {
      return clearTimers;
    }
    scheduleDismiss(item.dismissAfterMs ?? (warning ? WARNING_DISMISS_MS : SUCCESS_DISMISS_MS));
    return clearTimers;
  }, [clearTimers, item.dismissAfterMs, persistent, scheduleDismiss, warning]);

  const handleDismiss = () => {
    item.onDismiss?.();
    setLeaving(true);
    clearTimers();
    window.setTimeout(() => dismissNotification(id), EXIT_DURATION_MS);
  };

  const openNotifications = () => {
    window.dispatchEvent(new Event("fulminate:activity-notifications"));
  };

  return (
    <article
      className={`app-notification-toast app-notification-toast--${item.severity ?? (warning ? "error" : "success")}${leaving ? " app-notification-toast--leaving" : ""}`}
      onMouseEnter={clearTimers}
      onMouseLeave={() => {
        if (!persistent) scheduleDismiss(AFTER_HOVER_DISMISS_MS);
      }}
    >
      <div className="app-notification-toast__glow" aria-hidden="true" />
      <div className="app-notification-toast__shine" aria-hidden="true" />
      <div className="app-notification-toast__content">
        {item.showEyebrow !== false ? <div className="app-notification-toast__eyebrow">{warning ? "Attention" : "Completed"}</div> : null}
        <p title={message}>{message}</p>
      </div>
      {item.action?.loading ? (
        <span className="app-notification-toast__spinner app-notification-toast__action" aria-label="Rescanning downloads" />
      ) : item.action ? (
        <button
          className="app-notification-toast__action app-notification-toast__action--label"
          type="button"
          onClick={item.action.onClick}
        >
          {item.action.label ?? "Action"}
        </button>
      ) : item.destination === "activity_notifications" ? (
        <button
          className="app-notification-toast__action"
          type="button"
          aria-label="Open notifications"
          title="Open notifications"
          onClick={openNotifications}
        >
          <WorkspaceIcon name="notifications" size={18} />
        </button>
      ) : null}
      <button
        className="app-notification-toast__close"
        type="button"
        aria-label="Dismiss notification"
        onClick={handleDismiss}
      >
        <WorkspaceIcon name="close" />
      </button>
    </article>
  );
}
