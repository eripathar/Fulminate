import { useCallback, useEffect, useRef, useState, type ReactNode } from "react";
import { FulminateReveal, Gstr9WorkbookScreen } from "../../features/welcome/Gstr9WorkbookScreen";
import { requestJson } from "../../api/client";
import { isRemoteBrowser } from "../../api/runtimeMode";

const INTRO_PREFERENCE_TIMEOUT_MS = 1500;

// Opening-screen selection has one owner. Calendar scheduling is deferred.
export function OpeningScreenGate({ children }: { children: ReactNode }) {
  const [skipIntro, setSkipIntro] = useState<boolean | null>(() => isRemoteBrowser() ? false : null);
  const [starting, setStarting] = useState(false);
  const [explored, setExplored] = useState(false);
  const workspaceRef = useRef<HTMLDivElement>(null);
  const startApp = useCallback(() => setStarting(true), []);
  const openApp = useCallback(() => setExplored(true), []);
  useEffect(() => {
    if (isRemoteBrowser()) return;
    const controller = new AbortController();
    const timeout = window.setTimeout(() => {
      controller.abort();
      setSkipIntro(false);
    }, INTRO_PREFERENCE_TIMEOUT_MS);
    void requestJson<{ skip_intro_screen?: boolean }>("/api/app-auth/setup/status", {
      signal: controller.signal,
    }).then(
      (status) => { if (!controller.signal.aborted) setSkipIntro(status.skip_intro_screen === true); },
      () => { if (!controller.signal.aborted) setSkipIntro(false); },
    ).finally(() => window.clearTimeout(timeout));
    return () => {
      controller.abort();
      window.clearTimeout(timeout);
    };
  }, []);
  useEffect(() => {
    if (!explored) return;
    const workspace = workspaceRef.current;
    const clientSearch = workspace?.querySelector<HTMLInputElement>('.client-selection-page input[aria-label="Search clients"]');
    if (clientSearch) { clientSearch.focus(); return; }
    // The login form mounted while hidden, so its own autoFocus did nothing; focus it now that it is visible.
    const username = workspace?.querySelector<HTMLInputElement>("#welcome-identifier");
    const password = workspace?.querySelector<HTMLInputElement>("#welcome-password");
    (username?.value.trim() ? password : username)?.focus();
  }, [explored]);
  if (skipIntro === null) return <div className="startup-gate" role="status">Starting Fulminate…</div>;
  return <>
    {(skipIntro || starting) && <div ref={workspaceRef} hidden={!explored} style={explored ? { display: "contents" } : undefined}>{children}</div>}
    {!explored && (skipIntro
      ? <FulminateReveal onOpenApp={openApp} />
      : <Gstr9WorkbookScreen onStartApp={startApp} onOpenApp={openApp} />)}
  </>;
}
