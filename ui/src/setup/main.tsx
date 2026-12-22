import { useEffect, useLayoutEffect, useMemo, useRef, useState } from "react";
import { createRoot } from "react-dom/client";
import { invoke } from "@tauri-apps/api/core";
import { listen } from "@tauri-apps/api/event";
import { ArrowRight, ChevronDown } from "lucide-react";
import { WorkflowActivity } from "../shared/components/WorkflowActivity";
import { formatSetupDuration, setupProgress, type SetupState, type StageObservation } from "./setupProgress";
import "../styles/tokens.css";
import "../styles/theme-tokens.css";
import "./setup.css";

type SetupEvent = { type: string; message: string; stage?: string };
type SetupView = {
  state: SetupState;
  stages: StageObservation[];
  message: string;
  log: string[];
  startedAt: number | null;
  endedAt: number | null;
};

const emptyView: SetupView = { state: "idle", stages: [], message: "", log: [], startedAt: null, endedAt: null };
const headings: Record<SetupState, string> = {
  idle: "Ready to begin",
  running: "Starting setup",
  stopping: "Cancelling setup",
  failed: "Setup couldn’t finish",
  cancelled: "Setup cancelled",
  complete: "Fulminate is ready",
};
const EMPTY_LOG: string[] = [];
const LOG_BOTTOM_TOLERANCE = 2;

function Setup() {
  const [view, setView] = useState(emptyView);
  const [welcome, setWelcome] = useState(true);
  const [connected, setConnected] = useState(false);
  const [connectionAttempt, setConnectionAttempt] = useState(0);
  const [cancelError, setCancelError] = useState("");
  const [launching, setLaunching] = useState(false);
  const [clock, setClock] = useState(0);
  const [detailsOpen, setDetailsOpen] = useState(true);
  const [copyStatus, setCopyStatus] = useState("");
  const logRef = useRef<HTMLPreElement>(null);
  const followLatest = useRef(true);
  const logOffset = useRef(0);
  const busy = view.state === "running" || view.state === "stopping";
  const logText = useMemo(() => view.log.join("\n"), [view.log]);

  useEffect(() => {
    let active = true;
    const subscription = listen<SetupEvent>("setup", ({ payload }) => {
      if (!active || typeof payload?.message !== "string") return;
      const at = performance.now();
      setView(previous => {
        if (previous.state !== "running" && previous.state !== "stopping") return previous;
        const log = [...previous.log, payload.message];
        if (payload.type === "complete" || payload.type === "failed" || payload.type === "cancelled") {
          return { ...previous, log, state: payload.type, message: payload.message, endedAt: at };
        }
        const key = payload.stage;
        if (payload.type === "stage" && key && !previous.stages.some(stage => stage.key === key)) {
          return { ...previous, log, stages: [...previous.stages, { key, at }], message: payload.message };
        }
        return { ...previous, log };
      });
    });
    subscription.then(() => {
      if (active) setConnected(true);
    }, error => {
      if (active) {
        setWelcome(false);
        setView({ ...emptyView, state: "failed", message: String(error) });
      }
    });
    return () => {
      active = false;
      void subscription.then(unlisten => unlisten(), () => {});
    };
  }, [connectionAttempt]);

  useEffect(() => {
    if (!busy) return;
    const timer = window.setInterval(() => setClock(performance.now()), 250);
    return () => window.clearInterval(timer);
  }, [busy]);

  useLayoutEffect(() => {
    const log = logRef.current;
    if (!detailsOpen || !log) return;
    log.scrollTop = followLatest.current ? log.scrollHeight : logOffset.current;
    const observer = new ResizeObserver(() => {
      if (followLatest.current) log.scrollTop = log.scrollHeight;
    });
    observer.observe(log);
    return () => observer.disconnect();
  }, [detailsOpen, welcome]);

  useLayoutEffect(() => {
    const log = logRef.current;
    if (detailsOpen && log && followLatest.current) log.scrollTop = log.scrollHeight;
  }, [detailsOpen, logText]);

  async function start() {
    setWelcome(false);
    const startedAt = performance.now();
    setClock(startedAt);
    setCopyStatus("");
    setCancelError("");
    setView(previous => ({ ...emptyView, log: previous.log, state: "running", startedAt }));
    try {
      await invoke("start_setup");
    } catch (error) {
      const message = String(error);
      const endedAt = performance.now();
      setView(previous => ({ ...previous, state: "failed", message, endedAt, log: [...previous.log, message] }));
    }
  }

  async function cancel() {
    setCancelError("");
    setView(previous => ({ ...previous, state: "stopping" }));
    try {
      await invoke("cancel_setup");
    } catch (error) {
      const message = String(error);
      setCancelError(message);
      setView(previous => previous.state === "stopping"
        ? { ...previous, state: "running", log: [...previous.log, message] }
        : previous);
    }
  }

  async function open() {
    setLaunching(true);
    try {
      await invoke("open_fulminate");
    } catch (error) {
      setView(previous => ({ ...previous, message: String(error) }));
      setLaunching(false);
    }
  }

  async function close() {
    try {
      await invoke("close_setup");
    } catch (error) {
      setView(previous => ({ ...previous, message: String(error) }));
    }
  }

  async function copyLog() {
    try {
      await navigator.clipboard.writeText(logText);
      setCopyStatus("Copied");
    } catch {
      setCopyStatus("Copy failed");
    }
  }

  function rememberLogPosition(log: HTMLPreElement) {
    logOffset.current = log.scrollTop;
    followLatest.current = log.scrollHeight - log.scrollTop - log.clientHeight <= LOG_BOTTOM_TOLERANCE;
  }

  function toggleDetails() {
    if (detailsOpen && logRef.current) rememberLogPosition(logRef.current);
    setDetailsOpen(!detailsOpen);
  }

  const lastStage = view.stages[view.stages.length - 1];
  const now = view.endedAt ?? Math.max(clock, lastStage?.at ?? 0);
  const progress = setupProgress(view.stages, view.state, now);
  const durations: Record<string, string> = {};
  for (const row of progress.activities) {
    if (row.duration !== undefined) durations[row.key] = formatSetupDuration(row.duration);
  }
  const completed = progress.activities.filter(row => row.state === "completed").length;
  const elapsed = formatSetupDuration(view.startedAt === null ? 0 : now - view.startedAt);
  const message = view.state === "stopping" ? "Waiting for setup to stop." : view.message;

  return <main className={`setup${welcome ? " setup--welcome" : ""}`}>
    {!welcome && <div className="setup__content">
      <header className="setup__header" data-state={view.state} role="status">
        <h1>{busy ? "Setting up Fulminate" : headings[view.state]}</h1>
        <p title={view.state === "running" && cancelError ? cancelError : message}>
          {view.state === "running" ? cancelError || "Python and required files may be downloaded." : message}
        </p>
      </header>
      <div className="setup__progress">
        <span>{completed} of {progress.activities.length} steps complete</span>
        <span>{elapsed} elapsed</span>
      </div>
      <WorkflowActivity progress={progress} messages={EMPTY_LOG} statusLine="" timeline durations={durations} />
      <section className="setup__details" aria-label="Technical details">
        <div className="setup__details-bar">
          <button type="button" className="setup__details-toggle" aria-expanded={detailsOpen}
            aria-controls="setup-log" onClick={toggleDetails}>
            <ChevronDown aria-hidden="true" />Technical details
          </button>
          <span className="setup__copy-status" role="status">{copyStatus}</span>
          <button type="button" className="setup__copy" disabled={view.log.length === 0} onClick={copyLog}>Copy log</button>
        </div>
        <pre id="setup-log" ref={logRef} hidden={!detailsOpen} tabIndex={0} aria-label="Setup log" onScroll={({ currentTarget: log }) => {
          if (detailsOpen) rememberLogPosition(log);
        }}>{view.log.length ? logText : <span className="setup__log-empty">Setup output will appear here.</span>}</pre>
      </section>
    </div>}
    {welcome && <div className="setup__welcome">
      <h1>Welcome<span>.</span></h1>
      <button type="button" className="setup__welcome-button" disabled={!connected} onClick={start}>
        Let’s begin <ArrowRight aria-hidden="true" />
      </button>
    </div>}
    {!welcome && <footer className="setup__actions">
      {!welcome && busy && <button type="button" disabled={view.state === "stopping"} onClick={cancel}>
        {view.state === "stopping" ? "Cancelling…" : "Cancel setup"}
      </button>}
      {!welcome && !busy && view.state !== "complete" && <button type="button" className="setup__primary" onClick={connected ? start : () => {
        setView(emptyView);
        setWelcome(true);
        setConnectionAttempt(attempt => attempt + 1);
      }} autoFocus>
        Retry setup
      </button>}
      {view.state === "complete" && <>
        <button type="button" onClick={close}>Close</button>
        <button type="button" className="setup__primary" onClick={open} disabled={launching} autoFocus>
          {launching ? "Opening…" : "Open Fulminate"}
        </button>
      </>}
    </footer>}
  </main>;
}

createRoot(document.getElementById("root")!).render(<Setup />);
