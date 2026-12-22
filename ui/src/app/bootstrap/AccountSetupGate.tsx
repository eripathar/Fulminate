import { useEffect, useState, type FormEvent } from "react";
import { requestJson } from "../../api/client";
import { isRemoteBrowser } from "../../api/runtimeMode";
import { isTauri } from "../../lib/native";
import "./account-setup.css";

type SetupStatus = {
  state: "fresh" | "existing" | "choice_required" | "recovery_required" | "blocked" | "starting" | "ready";
  message: string;
  can_setup: boolean;
  has_accounts: boolean;
};

const INITIAL_ADMIN_USERNAME = "63N";
type SetupChildren = (username: string | null, consumeUsername: () => void) => React.ReactNode;

export function AccountSetupGate({ children }: { children: SetupChildren }) {
  if (isRemoteBrowser()) return <>{children(null, () => {})}</>;
  return <HostAccountSetupGate>{children}</HostAccountSetupGate>;
}

function HostAccountSetupGate({ children }: { children: SetupChildren }) {
  const [setupUsername, setSetupUsername] = useState<string | null>(null);
  const [status, setStatus] = useState<SetupStatus | null>(null);
  const [stage, setStage] = useState<"intro" | "password">("intro");
  const [choiceStage, setChoiceStage] = useState<"choices" | "backup" | "cleanup">("choices");
  const [password, setPassword] = useState("");
  const [confirmation, setConfirmation] = useState("");
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const [retry, setRetry] = useState(0);
  const [windowReady, setWindowReady] = useState(false);
  const [windowRetry, setWindowRetry] = useState(0);
  const release = status?.state === "existing" || status?.state === "ready";

  useEffect(() => {
    let cancelled = false;
    let timer: number | undefined;
    const deadline = Date.now() + 30000;
    async function check() {
      try {
        const next = await requestJson<SetupStatus>("/api/app-auth/setup/status");
        if (cancelled) return;
        setStatus(next);
        setError("");
        if (next.state === "starting") {
          if (Date.now() >= deadline) setError("Startup is taking longer than expected. Retry the startup check.");
          else timer = window.setTimeout(() => void check(), 500);
        }
      } catch (err) {
        if (!cancelled) setError(err instanceof Error ? err.message : "Could not check account setup.");
      }
    }
    void check();
    return () => { cancelled = true; window.clearTimeout(timer); };
  }, [retry]);

  useEffect(() => {
    if (!release) return;
    let cancelled = false;
    setError("");
    void (async () => {
      try {
        if (isTauri()) {
          const { invoke } = await import("@tauri-apps/api/core");
          await invoke("notify_setup_complete");
        }
        if (!cancelled) setWindowReady(true);
      } catch {
        if (!cancelled) setError("Could not open the sign-in window. Please retry.");
      }
    })();
    return () => { cancelled = true; };
  }, [release, windowRetry]);

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (busy) return;
    if (password !== confirmation) { setError("Passwords do not match."); return; }
    setBusy(true);
    setError("");
    try {
      const next = await requestJson<SetupStatus>("/api/app-auth/setup", {
        method: "POST", body: JSON.stringify({ password, confirmation }),
      });
      setSetupUsername(INITIAL_ADMIN_USERNAME);
      setPassword(""); setConfirmation(""); setStatus(next);
      if (next.state === "starting") setRetry((value) => value + 1);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not set the administrator password.");
      try {
        const next = await requestJson<SetupStatus>("/api/app-auth/setup/status");
        setStatus(next);
        if (next.state !== "fresh") {
          setPassword(""); setConfirmation(""); setError("");
        }
        if (next.state === "starting") setRetry((value) => value + 1);
      } catch {
        setStatus(null);
        setError("Could not confirm account setup. Retry the startup check before continuing.");
      }
    } finally { setBusy(false); }
  }

  async function useExisting() {
    if (busy) return;
    setBusy(true); setError("");
    try {
      const next = await requestJson<SetupStatus>("/api/app-auth/setup/use-existing", { method: "POST" });
      setStatus(next);
      if (next.state === "starting") setRetry((value) => value + 1);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not open the existing installation.");
      // A lost response may hide a completed acceptance. Never replay it.
      setStatus(null);
      setRetry((value) => value + 1);
    } finally { setBusy(false); }
  }

  if (release && windowReady) return <>{children(setupUsername, () => setSetupUsername(null))}</>;

  const fresh = status?.state === "fresh" && status.can_setup;
  const waiting = (!status && !error) || status?.state === "starting" || (release && !error);
  return <main className="startup-gate account-setup">
    <div className="startup-gate__atmosphere" aria-hidden="true" />
    <div className="startup-gate__pulse" aria-hidden="true" />
    <section className="account-setup__content" aria-labelledby="account-setup-title">
      <h1 className="startup-gate__brand" id="account-setup-title">Fulminate</h1>
      {status?.state === "choice_required" ? <div className="account-setup__choices">
        {choiceStage === "choices" ? <>
          <h2>Existing Fulminate installation found</h2>
          <p>Previous accounts were found for this Windows user. How would you like to continue?</p>
          <button className="welcome-card__continue" type="button" disabled={busy} onClick={() => void useExisting()}>Use existing installation</button>
          <p>Keep existing accounts and saved credentials, then sign in. To reconnect previous storage, restore its original app settings.</p>
          <button className="purchase-button purchase-button--ghost" type="button" disabled={busy} onClick={() => setChoiceStage("backup")}>Start afresh</button>
        </> : <>
          <h2>Back up before deleting</h2>
          <p>Cleanup permanently removes Fulminate accounts, client records, and saved portal credentials.</p>
          {choiceStage === "backup" ? <>
            <p>To keep your client data, choose <strong>Use existing installation</strong>, sign in, then open <strong>Manage clients → Export / backup</strong>. Select every client you want to keep. Include downloaded files if needed. Portal passwords are included only if you select that option.</p>
            <p>Keeping downloaded files alone is not a complete backup. If you cannot sign in, this backup screen is unavailable; cancel cleanup if you still need a backup.</p>
            <button className="welcome-card__continue" type="button" onClick={() => setChoiceStage("cleanup")}>Show cleanup instructions</button>
          </> : <>
            <ol>
              <li>Save your backup somewhere safe.</li>
              <li>Close Fulminate completely. In WebServer mode, close its server console too; closing the browser tab is not enough.</li>
              <li>In the extracted Fulminate folder, run <code>Application\security\CleanupFulminate.bat</code>.</li>
              <li>After successful deep cleanup, reopen Fulminate and set up a new administrator and storage folder.</li>
              <li>Open <strong>Manage clients → Import / restore</strong> to restore your backup ZIP.</li>
            </ol>
            <p>Your app folder and selected storage are not deleted. Client backups do not restore administrator accounts or original storage settings. Old portal sessions in preserved app folders are outside cleanup and may still be reused by those copies.</p>
          </>}
          <button className="purchase-button purchase-button--ghost" type="button" onClick={() => setChoiceStage("choices")}>Back to choices</button>
        </>}
      </div> : null}
      {fresh && stage === "intro" ? <>
        <button className="welcome-card__continue" type="button" onClick={() => setStage("password")}>Let's begin</button>
        {/* Future: Restore from backup, after administrator and storage setup can reuse the backup restore flow. */}
        {/* <button type="button">Restore from backup</button> */}
      </> : null}
      {fresh && stage === "password" ? <form className="welcome-card__form" onSubmit={(event) => void submit(event)}>
        <label htmlFor="setup-username">Administrator username</label>
        <div className="welcome-card__input account-setup__locked"><input id="setup-username" type="text" value={INITIAL_ADMIN_USERNAME} readOnly autoComplete="username" /></div>
        <label htmlFor="setup-password">Password (at least 8 characters)</label>
        <div className="welcome-card__input"><input id="setup-password" type="password" autoComplete="new-password" minLength={8} required value={password} onChange={(event) => setPassword(event.target.value)} disabled={busy} /></div>
        <label htmlFor="setup-confirmation">Confirm password</label>
        <div className="welcome-card__input"><input id="setup-confirmation" type="password" autoComplete="new-password" minLength={8} required value={confirmation} onChange={(event) => setConfirmation(event.target.value)} disabled={busy} /></div>
        <button className="welcome-card__continue" type="submit" disabled={busy}>{busy ? "Setting password..." : "Continue to sign in"}</button>
      </form> : null}
      {waiting ? <p role="status">{status?.message || "Starting Fulminate..."}</p> : null}
      {status && (status.state === "blocked" || status.state === "recovery_required" || (status.state === "fresh" && !status.can_setup)) ? <p role="alert">{status.message}</p> : null}
      {error ? <p className="welcome-card__error" role="alert">{error}</p> : null}
      {error && !fresh ? <button className="welcome-card__continue" type="button" onClick={() => release ? setWindowRetry((value) => value + 1) : setRetry((value) => value + 1)}>Retry</button> : null}
    </section>
  </main>;
}
