import { isRemoteBrowser } from "../../api/runtimeMode";
import { useEffect, useState, type PropsWithChildren } from "react";
import { requestJson } from "../../api/client";
import { isTauri, pickFolder } from "../../lib/native";
import "../../styles/storage-setup.css";

type Status = { state: "unconfigured" | "unavailable" | "ready" | "initializing"; suggested_path: string; path: string; message: string; can_configure: boolean };
type Props = PropsWithChildren<{ onLogout: () => Promise<void> }>;

export function StorageSetupGate({ children, onLogout }: Props) {
  const [status, setStatus] = useState<Status>();
  const [path, setPath] = useState("");
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const [warning, setWarning] = useState(false);
  const [attempt, setAttempt] = useState(0);
  useEffect(() => {
    let active = true;
    void requestJson<Status>(isRemoteBrowser() ? "/api/remote/storage/status" : "/api/storage/status").then((value) => {
      if (!active) return;
      setStatus(value); setPath((current) => current || value.path || value.suggested_path); setError("");
    }).catch((reason: unknown) => { if (active) setError(reason instanceof Error ? reason.message : "Storage status is unavailable."); });
    return () => { active = false; };
  }, [attempt]);
  useEffect(() => {
    if (status?.state !== "initializing") return;
    const timer = window.setTimeout(() => setAttempt((value) => value + 1), 500);
    return () => window.clearTimeout(timer);
  }, [status]);

  async function select(acknowledge = false) {
    if (busy) return;
    setBusy(true); setError("");
    try {
      const result = await requestJson<Status & { onedrive_warning: boolean }>("/api/storage/select", {
        method: "POST", body: JSON.stringify({ path, acknowledge_onedrive: acknowledge }),
      });
      setWarning(result.onedrive_warning);
      setStatus(result);
    } catch (reason) { setError(reason instanceof Error ? reason.message : "Storage could not be selected."); }
    finally { setBusy(false); }
  }

  if (status?.state === "ready") return <>{children}</>;
  const choosing = status?.state === "unconfigured" && status.can_configure;
  return <main className="storage-setup">
    <section className="storage-setup__panel" aria-busy={busy} aria-labelledby="storage-title">
      <h1 id="storage-title">{status?.state === "unavailable" ? "Storage needs attention" : status?.state === "initializing" ? "Preparing storage" : "Choose storage location"}</h1>
      {choosing && <form onSubmit={(event) => { event.preventDefault(); void select(); }}>
        <label htmlFor="storage-path">Folder</label>
        <input id="storage-path" value={path} disabled={busy || warning} onChange={(event) => setPath(event.target.value)} />
        {isTauri() && <button className="pill-button" type="button" disabled={busy} onClick={() => { void pickFolder("Choose storage location").then((selected) => { if (selected) { setPath(selected); setWarning(false); } }); }}>Browse</button>}
        {!warning && <button className="pill-button" type="submit" disabled={busy || !path.trim()}>Continue</button>}
        {warning && <div role="alert">
          <p>OneDrive may cause database conflicts. Use this storage on one computer at a time.</p>
          <button className="pill-button" type="button" disabled={busy} onClick={() => setWarning(false)}>Choose another</button>
          <button className="pill-button" type="button" disabled={busy} onClick={() => void select(true)}>Use anyway</button>
        </div>}
      </form>}
      {status?.state === "initializing" && <p role="status">Preparing storage… Fulminate will open when it is ready.</p>}
      {status?.state === "unavailable" && <p>{status.message}</p>}
      {status?.state === "unconfigured" && !status.can_configure && <p>A local administrator must choose storage on this computer.</p>}
      {!status && !error && <p>Checking storage...</p>}
      {error && <p role="alert">{error}</p>}
      {(error || status?.state === "unavailable") && <button className="pill-button" type="button" onClick={() => setAttempt((value) => value + 1)}>Retry</button>}
      <button className="pill-button" type="button" disabled={busy} onClick={() => void onLogout()}>Sign out</button>
    </section>
  </main>;
}
