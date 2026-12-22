import { SOURCE_FILE_WARNING_EVENT } from "../../api/sourceFileWarnings";
import { createContext, useContext, useEffect, useMemo, useRef, useState, type PropsWithChildren } from "react";
import { getDownloadsJob } from "../../features/downloads/api";

export type AppStatusCategory =
  | "LOGIN_STATUS"
  | "CONSO_PROGRESS"
  | "DOWNLOAD_PROGRESS"
  | "FOLDER_OPEN"
  | "BROWSER_MODE"
  | "GENERAL_ERROR";

export type AppStatusEvent = {
  category: AppStatusCategory;
  message: string;
  timestamp: number;
};

export type AppNotification = {
  id: string;
  message: string;
  createdAt: number;
  severity?: "success" | "warning" | "error";
  destination?: "activity_notifications";
  dismissAfterMs?: number | null;
  dedupeKey?: string;
  action?: { label?: string; onClick?: () => void; loading?: boolean };
  showEyebrow?: boolean;
  /** Runs only when the user dismisses the notification, not when it times out. */
  onDismiss?: () => void;
};

export type AppNotificationOptions = Pick<AppNotification, "severity" | "destination" | "dismissAfterMs" | "dedupeKey" | "action" | "showEyebrow" | "onDismiss">;

type AppStatusContextValue = {
  latestEvent: AppStatusEvent | null;
  backgroundDownloadCount: number;
  notifications: AppNotification[];
  pushStatus: (event: Omit<AppStatusEvent, "timestamp">) => void;
  pushNotification: (message: string, options?: AppNotificationOptions) => void;
  dismissNotification: (id: string) => void;
  registerBackgroundDownload: (jobId: string, message: string) => void;
  clearStatus: () => void;
};

const AppStatusContext = createContext<AppStatusContextValue | null>(null);
const MAX_NOTIFICATIONS = 3;

function retainNotifications(items: AppNotification[]): AppNotification[] {
  const persistent = items.filter((item) => item.dismissAfterMs === null);
  const transient = items.filter((item) => item.dismissAfterMs !== null);
  return [...persistent, ...transient.slice(-Math.max(0, MAX_NOTIFICATIONS - persistent.length))];
}

export function AppStatusProvider({ children }: PropsWithChildren) {
  const [latestEvent, setLatestEvent] = useState<AppStatusEvent | null>(null);
  const [backgroundDownloads, setBackgroundDownloads] = useState<Record<string, string>>({});
  const [notifications, setNotifications] = useState<AppNotification[]>([]);
  const completedBackgroundJobs = useRef(new Set<string>());
  const sourceWarningJobs = useRef(new Set<string>());
  const dismissedNotificationKeys = useRef(new Set<string>());
  useEffect(() => {
    const receive = (event: Event) => {
      const { jobId, message } = (event as CustomEvent<{ jobId: string; message: string }>).detail;
      if (sourceWarningJobs.current.has(jobId)) return;
      sourceWarningJobs.current.add(jobId);
      setNotifications((current) => retainNotifications([...current, {
        id: `source-index-${jobId}`, message, createdAt: Date.now(), severity: "warning" as const, dismissAfterMs: null,
      }]));
    };
    window.addEventListener(SOURCE_FILE_WARNING_EVENT, receive);
    return () => window.removeEventListener(SOURCE_FILE_WARNING_EVENT, receive);
  }, []);


  useEffect(() => {
    const jobIds = Object.keys(backgroundDownloads);
    if (!jobIds.length) {
      return;
    }

    let cancelled = false;
    const intervalId = window.setInterval(() => {
      void Promise.all(jobIds.map(async (jobId) => ({ jobId, status: await getDownloadsJob(jobId) })))
        .then((results) => {
          if (cancelled) {
            return;
          }
          const completed: string[] = [];
          for (const { jobId, status } of results) {
            if (status.status === "background" || status.status === "running") {
              continue;
            }
            completed.push(jobId);
            if (completedBackgroundJobs.current.has(jobId)) continue;
            completedBackgroundJobs.current.add(jobId);
            const message = (status.indexError ? status.errors[0] : "") || status.message || (status.status === "done" ? "Background download complete." : "Background download failed.");
            if (status.indexError) {
              setNotifications((current) => retainNotifications([...current, {
                id: `index-failure-${jobId}`, message, createdAt: Date.now(), severity: "error" as const, dismissAfterMs: null,
              }]));
            }
            setLatestEvent({
              category: status.status === "done" ? "DOWNLOAD_PROGRESS" : "GENERAL_ERROR",
              message,
              timestamp: Date.now(),
            });
          }
          if (completed.length) {
            setBackgroundDownloads((current) => {
              const next = { ...current };
              for (const jobId of completed) {
                delete next[jobId];
              }
              return next;
            });
          }
        })
        .catch(() => undefined);
    }, 5000);

    return () => {
      cancelled = true;
      window.clearInterval(intervalId);
    };
  }, [backgroundDownloads]);

  const value = useMemo<AppStatusContextValue>(() => ({
    latestEvent,
    backgroundDownloadCount: Object.keys(backgroundDownloads).length,
    notifications,
    pushStatus: (event) => {
      const message = String(event.message || "").trim();
      if (!message) {
        return;
      }
      if (event.category === "GENERAL_ERROR") {
        setNotifications((current) => {
          const next = [
            ...current,
              { id: `${Date.now()}-${Math.random().toString(36).slice(2, 8)}`, message, createdAt: Date.now(), severity: "error" as const },
          ];
          return retainNotifications(next);
        });
      }
      setLatestEvent({
        category: event.category,
        message,
        timestamp: Date.now(),
      });
    },
    pushNotification: (message, options = {}) => {
      const normalizedMessage = String(message || "").trim();
      if (!normalizedMessage) {
        return;
      }
      setNotifications((current) => {
        if (options.dedupeKey && dismissedNotificationKeys.current.has(options.dedupeKey)) {
          return current;
        }
        if (options.dedupeKey && current.some((item) => item.dedupeKey === options.dedupeKey)) {
          return current.map((item) => item.dedupeKey === options.dedupeKey
            ? { ...item, message: normalizedMessage, ...options }
            : item);
        }
        const next = [
          ...current,
          { id: `${Date.now()}-${Math.random().toString(36).slice(2, 8)}`, message: normalizedMessage, createdAt: Date.now(), ...options },
        ];
        return retainNotifications(next);
      });
    },
    dismissNotification: (id) => {
      setNotifications((current) => {
        const dismissed = current.find((item) => item.id === id);
        if (dismissed?.dedupeKey) dismissedNotificationKeys.current.add(dismissed.dedupeKey);
        return current.filter((item) => item.id !== id);
      });
    },
    registerBackgroundDownload: (jobId, message) => {
      const normalizedJobId = String(jobId || "").trim();
      if (!normalizedJobId) {
        return;
      }
      setBackgroundDownloads((current) => ({ ...current, [normalizedJobId]: String(message || "").trim() }));
    },
    clearStatus: () => setLatestEvent(null),
  }), [backgroundDownloads, latestEvent, notifications]);

  return <AppStatusContext.Provider value={value}>{children}</AppStatusContext.Provider>;
}

export function useAppStatus() {
  const context = useContext(AppStatusContext);
  if (!context) {
    throw new Error("useAppStatus must be used within AppStatusProvider.");
  }
  return context;
}
