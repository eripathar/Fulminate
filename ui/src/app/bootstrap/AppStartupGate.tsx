import { useEffect, useState } from "react";
import { buildBackendUnavailableMessage, probeBackendHealth, resolveBaseUrl, waitForRuntimeBaseUrl } from "../../api/client";

const STARTUP_POLL_INTERVAL_MS = 450;
const STARTUP_HELP_DELAY_MS = 3500;
const PACKAGED_STARTUP_TIMEOUT_MS = 30000;
const DEV_STARTUP_TIMEOUT_MS = 12000;

const WAITING_MESSAGES = [
  "Warming up",
  "Checking the backend health endpoint",
  "Getting things ready.",
];

type AppStartupGateProps = {
  children: React.ReactNode;
};

export function AppStartupGate({ children }: AppStartupGateProps) {
  const packagedWindow = typeof window !== "undefined" && window.location.hostname === "tauri.localhost";
  const [runtime, setRuntime] = useState(() => (typeof window !== "undefined" ? window.__FULMINATE_NATIVE__ : undefined));
  const isPackaged = runtime?.packaged ?? packagedWindow;
  const startupError = runtime?.startupError ?? null;
  const [phase, setPhase] = useState<"waiting" | "ready" | "error">("waiting");
  const [attemptCount, setAttemptCount] = useState(0);
  const [showHelp, setShowHelp] = useState(false);
  const [retryToken, setRetryToken] = useState(0);
  const [activeBaseUrl, setActiveBaseUrl] = useState(() => resolveBaseUrl());
  const [reportedPhase, setReportedPhase] = useState<"ready" | "error" | null>(null);

  useEffect(() => {
    if (typeof window === "undefined") {
      return;
    }

    const handleRuntimeEvent = (event: Event) => {
      const nextRuntime = (event as CustomEvent<typeof window.__FULMINATE_NATIVE__>).detail;
      if (nextRuntime) {
        setRuntime(nextRuntime);
      }
    };

    window.addEventListener("fulminate:native-runtime", handleRuntimeEvent as EventListener);

    if (isPackaged) {
      return () => {
        window.removeEventListener("fulminate:native-runtime", handleRuntimeEvent as EventListener);
      };
    }

    const startedAt = Date.now();
    const interval = window.setInterval(() => {
      const nextRuntime = window.__FULMINATE_NATIVE__;
      if (nextRuntime) {
        setRuntime(nextRuntime);
        window.clearInterval(interval);
        return;
      }
      if (Date.now() - startedAt > PACKAGED_STARTUP_TIMEOUT_MS) {
        window.clearInterval(interval);
      }
    }, 150);

    return () => {
      window.clearInterval(interval);
      window.removeEventListener("fulminate:native-runtime", handleRuntimeEvent as EventListener);
    };
  }, [isPackaged]);

  useEffect(() => {
    let cancelled = false;
    let helpTimer = window.setTimeout(() => {
      if (!cancelled) {
        setShowHelp(true);
      }
    }, STARTUP_HELP_DELAY_MS);

    const timeoutMs = isPackaged ? PACKAGED_STARTUP_TIMEOUT_MS : DEV_STARTUP_TIMEOUT_MS;

    async function waitForBackend() {
      setPhase("waiting");
      setAttemptCount(0);
      setShowHelp(false);
      let baseUrl = resolveBaseUrl();

      try {
        baseUrl = await waitForRuntimeBaseUrl(timeoutMs);
        if (cancelled) {
          return;
        }
        setActiveBaseUrl(baseUrl);
      } catch (error) {
        if (!cancelled) {
          setActiveBaseUrl(baseUrl);
          setPhase("error");
          setShowHelp(true);
          if (error instanceof Error && !startupError) {
            setRuntime((current) =>
              current
                ? { ...current, startupError: error.message }
                : { sidecarUrl: baseUrl, sidecarToken: "", sidecarPort: 8765, packaged: isPackaged, ready: false, startupError: error.message },
            );
          }
        }
        return;
      }

      const deadline = Date.now() + timeoutMs;

      while (!cancelled) {
        setAttemptCount((count) => count + 1);
        const healthy = await probeBackendHealth(baseUrl);
        if (cancelled) {
          return;
        }
        if (healthy) {
          window.clearTimeout(helpTimer);
          setPhase("ready");
          return;
        }
        if (Date.now() >= deadline) {
          setPhase("error");
          return;
        }
        await new Promise((resolve) => window.setTimeout(resolve, STARTUP_POLL_INTERVAL_MS));
      }
    }

    void waitForBackend();

    return () => {
      cancelled = true;
      window.clearTimeout(helpTimer);
    };
  }, [isPackaged, retryToken, runtime?.startupError]);

  useEffect(() => {
    if (!isPackaged) {
      return;
    }

    if (phase === "waiting") {
      setReportedPhase(null);
      return;
    }

    if (reportedPhase === phase) {
      return;
    }

    let cancelled = false;

    void (async () => {
      try {
        const { invoke } = await import("@tauri-apps/api/core");
        await invoke(phase === "ready" ? "notify_startup_ready" : "notify_startup_failed");
        if (!cancelled) {
          setReportedPhase(phase);
        }
      } catch {
        if (!cancelled) {
          setReportedPhase(phase);
        }
      }
    })();

    return () => {
      cancelled = true;
    };
  }, [isPackaged, phase, reportedPhase]);

  if (phase === "ready") {
    return <>{children}</>;
  }

  const waitingMessage = WAITING_MESSAGES[Math.min(WAITING_MESSAGES.length - 1, Math.floor(attemptCount / 4))] ?? WAITING_MESSAGES[0];
  const guidance = isPackaged
    ? "The backend is starting. Fulminate will continue automatically when it is ready."
    : "Waiting for backend. Keep this screen open while it starts.";
  const errorMessage = startupError || buildBackendUnavailableMessage(activeBaseUrl);
  const startupSignal = startupError ? "The packaged sidecar did not finish starting." : null;

  return (
    <div className="startup-gate" role="status" aria-live="polite">
      <div className="startup-gate__atmosphere" aria-hidden="true" />
      <div className="startup-gate__pulse" aria-hidden="true" />
      <div className="startup-gate__panel">
        <div className="startup-gate__brand">Fulminate</div>
        <p className="startup-gate__eyebrow">{phase === "waiting" ? "Workspace boot" : "Workspace blocked"}</p>
        <h1 className="startup-gate__title">{phase === "waiting" ? waitingMessage : "Runtime not ready yet"}</h1>
        <p className="startup-gate__message">{phase === "waiting" ? guidance : errorMessage}</p>
        <div className="startup-gate__progress" aria-hidden="true">
          <div className="startup-gate__progress-bar" />
        </div>
        {showHelp || phase === "error" ? (
          <div className="startup-gate__details">
            <div className="startup-gate__detail-row">
              <span>Mode</span>
              <span>{isPackaged ? "Packaged desktop" : "Browser or dev shell"}</span>
            </div>
            {startupSignal ? (
              <div className="startup-gate__detail-row startup-gate__detail-row--stacked">
                <span>Startup status</span>
                <code>{startupSignal}</code>
              </div>
            ) : null}
          </div>
        ) : null}
        {phase === "error" ? (
          <div className="startup-gate__actions">
            <button
              className="startup-gate__button startup-gate__button--primary"
              type="button"
              onClick={() => setRetryToken((token) => token + 1)}
            >
              Retry startup check
            </button>
          </div>
        ) : null}
      </div>
    </div>
  );
}
