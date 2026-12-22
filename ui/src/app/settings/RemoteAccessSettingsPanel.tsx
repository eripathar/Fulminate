import { useEffect, useRef, useState } from "react";
import type { ReactNode } from "react";
import { CheckCircle2, ChevronDown } from "lucide-react";
import { ApiError, requestJson } from "../../api/client";
import { isTauri } from "../../lib/native";
import { isRemoteBrowser } from "../../api/runtimeMode";
import "../../styles/remote-access-settings.css";

type Mode = "scoped-remote" | "full-development";
type RemoteAccessStatus = {
  state: "OFF" | "STARTING" | "READY" | "ERROR";
  mode: Mode;
  status: string;
  detected_origin: string;
  allowed_identity: string;
  development_available: boolean;
};
type Diagnosis = RemoteAccessStatus & { diagnostic: string };

const endpoint = "/api/remote-access";
const normal: Mode = "scoped-remote";
const stateLabel = { OFF: "Off", STARTING: "Starting", READY: "Ready", ERROR: "Error" };

export function RemoteAccessSettingsPanel({ children }: { children?: ReactNode }) {
  const local = !isRemoteBrowser() && (isTauri() || (
    window.location.protocol === "http:" && ["127.0.0.1", "localhost", "[::1]"].includes(window.location.hostname)
  ));
  const [status, setStatus] = useState<RemoteAccessStatus | null>(null);
  const [mode, setMode] = useState<Mode>(normal);
  const [identity, setIdentity] = useState("");
  const [busy, setBusy] = useState<"enable" | "disable" | "diagnose" | "">("");
  const [error, setError] = useState("");
  const [details, setDetails] = useState<Diagnosis | null>(null);
  const [copied, setCopied] = useState(false);
  const [expanded, setExpanded] = useState(false);
  const [reload, setReload] = useState(0);
  const initialized = useRef(false);
  const inFlight = useRef(false);

  useEffect(() => {
    if (!local || busy) return;
    let cancelled = false;
    let timer: ReturnType<typeof setTimeout> | undefined;
    let controller: AbortController | undefined;
    async function read() {
      controller = new AbortController();
      const initial = !initialized.current;
      const deadline = setTimeout(() => {
        controller?.abort();
        if (!cancelled && !inFlight.current) {
          setStatus(null);
          setError("Remote Access status is unavailable. Use Diagnose to try again.");
        }
      }, initial ? 12000 : 5000);
      try {
        const next = await requestJson<RemoteAccessStatus>(
          initial ? `${endpoint}/diagnose?mode=${normal}` : endpoint,
          { signal: controller.signal, cache: "no-store" },
        );
        if (cancelled || controller.signal.aborted || inFlight.current) return;
        setStatus(next);
        if (next.state !== "OFF") setMode(next.mode);
        if (initial) {
          initialized.current = true;
          setIdentity(next.allowed_identity);
          setMode(next.mode);
        }
        if (next.state === "READY" || next.state === "STARTING") timer = setTimeout(() => void read(), 3000);
      } catch {
        if (!cancelled && !inFlight.current) {
          setStatus(null);
          setError("Remote Access status is unavailable. Use Diagnose to try again.");
        }
      } finally {
        clearTimeout(deadline);
      }
    }
    void read();
    return () => { cancelled = true; controller?.abort(); clearTimeout(timer); };
  }, [local, busy, reload]);

  useEffect(() => {
    if (!local) return;
    const refresh = () => {
      if (!inFlight.current && document.visibilityState === "visible") {
        setStatus(null);
        setReload((value) => value + 1);
      }
    };
    window.addEventListener("focus", refresh);
    document.addEventListener("visibilitychange", refresh);
    return () => {
      window.removeEventListener("focus", refresh);
      document.removeEventListener("visibilitychange", refresh);
    };
  }, [local]);

  if (!local) return null;
  const ready = status?.state === "READY";
  const locked = Boolean(busy) || status?.state === "STARTING";
  async function operate(action: "enable" | "disable" | "diagnose", selectedMode = mode) {
    if (inFlight.current) return;
    inFlight.current = true;
    setBusy(action);
    setError("");
    setCopied(false);
    try {
      if (action !== "disable") {
        const next = await requestJson<Diagnosis>(`${endpoint}/diagnose?mode=${selectedMode}`, { cache: "no-store" });
        setStatus(next);
        if (action === "diagnose") {
          setDetails(next);
          if (!initialized.current) {
            initialized.current = true;
            setIdentity(next.allowed_identity);
            setMode(next.mode);
          }
          return;
        }
        if (!ready && identity.trim() !== next.allowed_identity) {
          await requestJson(`${endpoint}/config`, {
            method: "PUT", body: JSON.stringify({ allowed_identity: identity.trim() }),
          });
        }
      }
      const next = await requestJson<RemoteAccessStatus>(`${endpoint}/${action}`, {
        method: "POST",
        ...(action === "enable" ? { body: JSON.stringify({ mode: selectedMode }) } : {}),
      });
      setStatus(next);
      setMode(next.mode);
      setDetails(null);
    } catch (cause) {
      setError(cause instanceof ApiError && cause.status === 400 ? cause.message : "Remote Access could not finish the request. Use Diagnose to check its status.");
      setReload((value) => value + 1);
    } finally {
      inFlight.current = false;
      setBusy("");
    }
  }

  async function copyAddress() {
    if (!status?.detected_origin) return;
    try {
      await navigator.clipboard.writeText(status.detected_origin);
      setCopied(true);
    } catch {
      setError("Copy failed. Select and copy the address from the field.");
    }
  }

  return <section className="unified-settings-group remote-access-settings" aria-labelledby="remote-access-label" aria-busy={locked}>
    <div className="remote-access-settings__header">
      <strong id="remote-access-label">Remote Access</strong>
      <div className="remote-access-settings__header-actions">
        <span className="remote-access-settings__header-status" role="status">{ready && !busy ? <CheckCircle2 size={15} aria-hidden="true" /> : null}{busy === "enable" ? ready ? "Switching…" : "Starting" : status ? stateLabel[status.state] : "Checking…"}</span>
        {!ready ? <button className="unified-settings-action" type="button" disabled={locked || !identity.trim() || !status}
          onClick={() => void operate("enable")}>Enable</button> : null}
        {(ready || status?.state === "ERROR") ? <button className="unified-settings-action remote-access-settings__disable" type="button" disabled={locked} onClick={() => void operate("disable")}>Disable</button> : null}
        <button type="button" className="remote-access-settings__expand" aria-label={expanded ? "Collapse Remote Access settings" : "Expand Remote Access settings"}
          aria-expanded={expanded} aria-controls="remote-access-controls" onClick={() => setExpanded((value) => !value)}>
          <ChevronDown size={18} aria-hidden="true" className={expanded ? "remote-access-settings__chevron--open" : ""} />
        </button>
      </div>
    </div>
    {!ready && !identity.trim() ? <small id="tailscale-id-hint" className="remote-access-settings__hint">Enter a Tailscale ID below to enable remote access.</small> : null}
    <div id="remote-access-controls" hidden={!expanded}>
    <div className="remote-access-settings__choices">
    <label className="remote-access-settings__provider">
      <strong>Provider</strong>
      <select defaultValue="tailscale" disabled={locked} aria-label="Provider">
        <option value="tailscale">Tailscale Serve</option>
        <option value="tailscale-funnel" disabled>Tailscale Funnel (Coming soon)</option>
        <option value="cloudflare" disabled>Cloudflare Access (Coming soon)</option>
        <option value="netbird" disabled>NetBird (Coming soon)</option>
        <option value="ngrok" disabled>ngrok (Coming soon)</option>
      </select>
    </label>
    <label className="remote-access-settings__provider">
      <strong>Mode</strong>
      <select value={mode} disabled={locked || !status} onChange={(event) => {
        const selectedMode = event.target.value as Mode;
        setMode(selectedMode);
        setDetails(null);
        if (ready && selectedMode !== status.mode) void operate("enable", selectedMode);
      }}>
        <option value={normal}>Normal</option>
        {status?.development_available ? <option value="full-development">Development</option> : null}
      </select>
    </label>
    </div>
    <div className="remote-access-settings__address">
      <div className="remote-access-settings__field"><strong>URL</strong>
        {status?.detected_origin
          ? <a className="remote-access-settings__link" href={status.detected_origin} target="_blank" rel="noopener noreferrer">{status.detected_origin} ↗</a>
          : <span className="remote-access-settings__status">Detected by Tailscale</span>}
      </div>
      <button className="unified-settings-action" type="button" disabled={!status?.detected_origin} onClick={() => void copyAddress()}>
        {copied ? "Copied" : "Copy"}
      </button>
    </div>
    <label className="remote-access-settings__field"><strong>Tailscale ID</strong>
      <input type="text" value={identity} onChange={(event) => setIdentity(event.target.value)} readOnly={ready || locked}
        autoComplete="off" spellCheck={false} placeholder="Tailscale login"
        aria-describedby={!identity.trim() ? "tailscale-id-hint" : undefined} />
    </label>
    <div className="remote-access-settings__footer">
    <p className="remote-access-settings__status" role="status">{busy === "enable" ? ready ? "Switching…" : "Starting" : status?.status || (error ? "Status unavailable" : "Checking…")}</p>
    <div className="remote-access-settings__actions">
      <button className="unified-settings-action" type="button" disabled={locked}
        onClick={() => void operate("diagnose")}>Diagnose</button>
    </div>
    </div>
    {error || status?.state === "ERROR" ? <p className="client-modal__error" role="alert">{error || status?.status}</p> : null}
    {details ? <details>
      <summary>Diagnostic details</summary>
      <p className="remote-access-settings__status">{details.diagnostic}</p>
    </details> : null}
    <div className="remote-access-settings__lan">
      <strong id="local-network-label">Local Network Access <small>(Coming soon)</small></strong>
      <label className="remote-access-settings__toggle"><span>OFF</span><input className="global-settings-modal__switch" type="checkbox" role="switch" aria-labelledby="local-network-label" checked={false} disabled /></label>
    </div>
    </div>
    {children}
  </section>;
}
