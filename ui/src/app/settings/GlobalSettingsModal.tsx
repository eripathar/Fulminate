import { useEffect, useRef, useState } from "react";
import { ChevronDown, GitBranch, Share2, Star, Tag } from "lucide-react";
import { driver } from "driver.js";
import "driver.js/dist/driver.css";
import { openExternalUrl } from "../../lib/native";
import { useAppStatus } from "../status/AppStatusContext";
import { destroySession } from "../../features/clients/api";
import { useModalAccessibility } from "../../shared/hooks/useModalAccessibility";
import { cueTarget, prefersReducedMotion } from "../../shared/utils/spotlightCue";
import { WorkspaceIcon } from "../shell/WorkspaceIcon";
import {
  cancelPlaywrightChromiumInstall,
  fetchBrowserRuntimeStatus,
  getPlaywrightChromiumInstall,
  installPlaywrightChromium,
  updateGlobalSettings,
} from "./api";
import { PlaywrightRuntimePromptModal } from "./PlaywrightRuntimePromptModal";
import { OptionalNoticeAiSettingsEntry } from "./OptionalNoticeAiSettingsEntry";
import { OptionalChatLlmSettingsEntry } from "./OptionalChatLlmSettingsEntry";
import { useModuleRegistry } from "../modules/useModuleRegistry";
import type { PlaywrightChromiumInstallJob } from "./api";
import type { BrowserChoice, BrowserRuntimeStatus, GlobalSettings } from "./records";
import { NotificationsSettingsPanel } from "./NotificationsSettingsPanel";
import { isSystemTrayEnabled, setSystemTrayEnabled } from "../../lib/native";
import { McpGlobalAccessSettingsPanel } from "./McpGlobalAccessSettingsPanel";
import { GeneralSettingsPanel } from "./GeneralSettingsPanel";
// TODO(release-user-access): User Access is deferred; retain ./UserAccessSettingsPanel.tsx. Restore these entry points only after human/client authorization is completed and verified.
// import { UserAccessSettingsPanel } from "./UserAccessSettingsPanel";
// import { isApplicationAdmin } from "../../api/appSession";
import type { SelectedClient } from "../../features/clients/records";
type GlobalSettingsModalProps = {
  settings: GlobalSettings | null;
  isLoading: boolean;
  loadError: string;
  onClose: () => void;
  onSettingsChange: (next: GlobalSettings) => void;
  initialPage?: "general" | "notifications" | "llm" | "chat-llm" | "mcp-access";
  currentClient?: SelectedClient | null;
};
const BROWSER_OPTIONS: Array<{
  label: string;
  value: BrowserChoice;
  tooltip: string;
}> = [
  { label: "PW", value: "pw", tooltip: "Playwright Chromium - recommended for best stability when installed" },
  { label: "Chrome", value: "chrome", tooltip: "System-installed Google Chrome" },
  { label: "Edge", value: "edge", tooltip: "System-installed Microsoft Edge - packaged build default" },
];
const SEARCH_RESULTS: Array<{ page: "general" | "notifications" | "llm" | "chat-llm" | "mcp-access"; label: string; terms: string }> = [
  { page: "general", label: "Browser", terms: "browser playwright chrome edge warning banner warmed up" },
  { page: "general", label: "Appearance", terms: "theme system light dark accent teal cobalt graphite transitions" },
  { page: "notifications", label: "Schedule notifications", terms: "notifications reminders lead time native test startup tray" },
  { page: "chat-llm", label: "Local LLM - Chat", terms: "local llm chat assistant ollama model tuning" },
  { page: "mcp-access", label: "MCP Access", terms: "mcp access tools permissions scopes segments clients policy configuration claude antigravity codex chatgpt copy config" },
  // Deferred: see TODO(release-user-access).
  // { page: "user-access", label: "User access", terms: "users accounts roles clients segments permissions" },
  { page: "llm", label: "Local LLM — Notice AI", terms: "local llm notice ai ollama model hardware tuning" },
];
const PAGE_META = {
  general: { title: "General", description: "" },
  notifications: { title: "Notifications", description: "" },
  llm: { title: "Local LLM", description: "" },
  "chat-llm": { title: "Local LLM", description: "" },
  "mcp-access": { title: "MCP Access", description: "" },
} as const;

export function GlobalSettingsModal({
  settings,
  isLoading,
  loadError,
  onClose,
  onSettingsChange,
  initialPage = "general",
}: GlobalSettingsModalProps) {
  const { hasModule } = useModuleRegistry();
  const { pushNotification } = useAppStatus();
  const [systemTrayEnabled, setSystemTrayEnabledState] = useState(isSystemTrayEnabled);
  const modalRef = useModalAccessibility<HTMLElement>({ onClose, closeOnEscape: true, closeOnHistoryBack: true });
  const [isSaving, setIsSaving] = useState(false);
  const [pendingChoice, setPendingChoice] = useState<BrowserChoice | null>(null);
  const [conflictMessage, setConflictMessage] = useState("");
  const [actionError, setActionError] = useState("");
  const [runtimePrompt, setRuntimePrompt] = useState<BrowserRuntimeStatus | null>(null);
  const cancelRequested = useRef(false);
  const installCompleting = useRef(false);
  const [isCancelling, setIsCancelling] = useState(false);
  const [runtimeInstall, setRuntimeInstall] = useState<Pick<PlaywrightChromiumInstallJob, "jobId"> & { suppressPrompt: boolean } | null>(null);
  const [requestedPage, setActivePage] = useState<"general" | "notifications" | "llm" | "chat-llm" | "mcp-access">(initialPage);
  const activePage = requestedPage === "llm" && !hasModule("notices-ai") ? "general" : requestedPage;
  const [search, setSearch] = useState("");
  const [starGuideOpen, setStarGuideOpen] = useState(false);
  async function copyShare() {
    try {
      await navigator.clipboard.writeText("https://github.com/eripathar/Fulminate");
      pushNotification("Link copied! Share Fulminate and help automate compliance.", { severity: "success", showEyebrow: false });
    } catch {
      pushNotification("Could not copy the repository link.", { severity: "error" });
    }
  }
  const searchResults = search.trim() ? SEARCH_RESULTS.filter((item) => (
    (item.page !== "llm" || hasModule("notices-ai")) && (item.page !== "chat-llm" || hasModule("local-ai"))
    && (item.page !== "mcp-access" || hasModule("mcp-server"))
    && `${item.label} ${item.terms}`.toLowerCase().includes(search.trim().toLowerCase())
  )) : [];
  useEffect(() => setActivePage(initialPage), [initialPage]);

  useEffect(() => {
    if (!settings) {
      return;
    }
    if (!pendingChoice || pendingChoice === settings.browserChoice) {
      setPendingChoice(null);
      setConflictMessage("");
    }
  }, [pendingChoice, settings]);

  useEffect(() => {
    if (!runtimeInstall) {
      return undefined;
    }
    const install = runtimeInstall;

    let active = true;
    let completing = false;
    async function pollInstall() {
      if (completing) {
        return;
      }
      try {
        const job = await getPlaywrightChromiumInstall(install.jobId);
        if (!active || cancelRequested.current || job.status === "running" || job.status === "cancelling") {
          return;
        }
        completing = true;
        installCompleting.current = true;
        if (job.status === "done") {
          const next = await updateGlobalSettings({
            browserChoice: "pw",
            playwrightMissingPromptSuppressed: install.suppressPrompt,
          });
          if (!active) {
            return;
          }
          onSettingsChange(next);
          setRuntimePrompt(null);
        } else {
          setActionError(job.message || "Failed to prepare Playwright Chromium.");
        }
      } catch (error) {
        if (active) {
          setActionError(error instanceof Error ? error.message : "Failed to check Playwright Chromium download.");
          completing = true;
        }
      } finally {
        if (active && completing) {
          setRuntimeInstall(null);
          setIsSaving(false);
          installCompleting.current = false;
        }
      }
    }

    void pollInstall();
    const timer = window.setInterval(() => void pollInstall(), 1000);
    return () => {
      active = false;
      window.clearInterval(timer);
    };
  }, [onSettingsChange, runtimeInstall]);

  async function persistSettings(nextBrowserChoice: BrowserChoice) {
    const next = await updateGlobalSettings({
      browserChoice: nextBrowserChoice,
    });
    onSettingsChange(next);
  }

  async function applyBrowserChoice(nextChoice: BrowserChoice) {
    if (!settings || isSaving || nextChoice === settings.browserChoice) {
      return;
    }

    if (nextChoice === "pw") {
      const runtimeStatus = await fetchBrowserRuntimeStatus();
      if (!runtimeStatus.playwrightChromiumAvailable) {
        setRuntimePrompt(runtimeStatus);
        setActionError("");
        return;
      }
    }

    const activeSession = settings.activeSession;
    if (activeSession && activeSession.browserChoice !== nextChoice) {
      setPendingChoice(nextChoice);
      setConflictMessage(
        `Active session is using ${activeSession.browserChoice.toUpperCase()}. Close it before switching to ${nextChoice.toUpperCase()}.`,
      );
      setActionError("");
      return;
    }

    setIsSaving(true);
    setActionError("");
    setConflictMessage("");
    try {
      await persistSettings(nextChoice);
    } catch (error) {
      setActionError(error instanceof Error ? error.message : "Failed to update browser setting.");
    } finally {
      setIsSaving(false);
    }
  }

  async function applyDownloadBanner(showDownloadBanner: boolean) {
    if (!settings || isSaving || showDownloadBanner === settings.showDownloadBanner) {
      return;
    }
    setIsSaving(true);
    setActionError("");
    try {
      const next = await updateGlobalSettings({
        browserChoice: settings.browserChoice,
        showDownloadBanner,
      });
      onSettingsChange(next);
    } catch (error) {
      setActionError(error instanceof Error ? error.message : "Failed to update download banner setting.");
    } finally {
      setIsSaving(false);
    }
  }

  async function applyKeepBrowserReady(keepBrowserReady: boolean) {
    if (!settings || isSaving || keepBrowserReady === settings.keepBrowserReady) {
      return;
    }
    setIsSaving(true);
    setActionError("");
    try {
      const next = await updateGlobalSettings({
        browserChoice: settings.browserChoice,
        keepBrowserReady,
      });
      onSettingsChange(next);
    } catch (error) {
      setActionError(error instanceof Error ? error.message : "Failed to update browser warmup setting.");
    } finally {
      setIsSaving(false);
    }
  }

  async function applyDisplayPreference(preference: "smootherTransitions" | "skipIntroScreen", enabled: boolean) {
    if (!settings || isSaving || enabled === settings[preference]) {
      return;
    }
    setIsSaving(true);
    setActionError("");
    try {
      const next = await updateGlobalSettings(preference === "skipIntroScreen"
        ? { skipIntroScreen: enabled }
        : { browserChoice: settings.browserChoice, smootherTransitions: enabled });
      document.documentElement.dataset.smootherTransitions = String(next.smootherTransitions);
      document.documentElement.dataset.respectSystemMotion = String(next.respectSystemMotion);
      onSettingsChange(next);
    } catch (error) {
      setActionError(error instanceof Error ? error.message : "Could not save the setting.");
    } finally {
      setIsSaving(false);
    }
  }

  async function handleCloseActiveSession() {
    if (!settings?.activeSession || !pendingChoice || isSaving) {
      return;
    }
    setIsSaving(true);
    setActionError("");
    try {
      await destroySession(settings.activeSession.sessionId);
      await persistSettings(pendingChoice);
      setPendingChoice(null);
      setConflictMessage("");
    } catch (error) {
      setActionError(error instanceof Error ? error.message : "Failed to close the active session.");
    } finally {
      setIsSaving(false);
    }
  }

  async function handleRuntimeDownload(suppressPrompt: boolean) {
    if (isSaving) {
      return;
    }
    setIsSaving(true);
    cancelRequested.current = false;
    installCompleting.current = false;
    setActionError("");
    try {
      const job = await installPlaywrightChromium();
      setRuntimeInstall({ jobId: job.jobId, suppressPrompt });
    } catch (error) {
      setActionError(error instanceof Error ? error.message : "Failed to prepare Playwright Chromium.");
      setIsSaving(false);
    }
  }

  async function handleCancelRuntimeDownload() {
    if (!runtimeInstall || isCancelling || installCompleting.current) return;
    cancelRequested.current = true;
    setIsCancelling(true);
    try {
      const job = await cancelPlaywrightChromiumInstall(runtimeInstall.jobId);
      if (job.status === "running" || job.status === "cancelling") {
        cancelRequested.current = false;
        setActionError(job.message || "Could not cancel the download. Try again.");
        return;
      }
      setRuntimeInstall(null);
      setIsSaving(false);
      setActionError(job.status === "cancelled" ? "Download cancelled." : job.status === "done" ? "Download completed before it could be cancelled. Choose a browser to continue." : job.message);
    } catch (error) {
      cancelRequested.current = false;
      setActionError(error instanceof Error ? error.message : "Could not cancel the download. Try again.");
    } finally {
      setIsCancelling(false);
    }
  }

  async function handleProceedWithSystemBrowser(nextChoice: Extract<BrowserChoice, "edge" | "chrome">, suppressPrompt: boolean) {
    if (isSaving) {
      return;
    }
    setIsSaving(true);
    setActionError("");
    try {
      const next = await updateGlobalSettings({
        browserChoice: nextChoice,
        playwrightMissingPromptSuppressed: suppressPrompt,
      });
      onSettingsChange(next);
      setRuntimePrompt(null);
    } catch (error) {
      setActionError(error instanceof Error ? error.message : "Failed to switch browser setting.");
    } finally {
      setIsSaving(false);
    }
  }

  return (
    <div
      className="global-settings-modal__backdrop"
      role="presentation"
      onClick={(event) => {
        if (event.target === event.currentTarget) {
          onClose();
        }
      }}
    >
      <section
        ref={modalRef}
        aria-label="Settings"
        aria-modal="true"
        className="global-settings-modal glass-panel"
        role="dialog"
        tabIndex={-1}
      >
        <div className="glass-panel__shine" />
        <header className="global-settings-modal__header unified-settings-shell__header">
          <label className="unified-settings-search"><span className="sr-only">Search settings</span><input value={search} onChange={(event) => setSearch(event.target.value)} placeholder="Search settings" /></label>
          {search ? <div className="unified-settings-search-results" role="listbox" aria-label="Search results">{searchResults.map((result) => <button key={result.label} type="button" role="option" onClick={() => { setActivePage(result.page); setSearch(""); }}>{result.label}</button>)}{searchResults.length === 0 ? <p>No settings found.</p> : null}</div> : null}
          <div className="unified-settings-shell__page-title"><h2>{PAGE_META[activePage].title}</h2><p title={PAGE_META[activePage].description}>{PAGE_META[activePage].description}</p></div>
          <div className="global-settings-modal__header-actions">
            <button className="icon-button" type="button" aria-label="Close settings" onClick={onClose}>
              <WorkspaceIcon name="close" />
            </button>
          </div>
        </header>

        <div className="unified-settings-shell">
          <aside className="unified-settings-nav" aria-label="Settings sections">
            <div className="unified-settings-nav__entries">
            {([ ["general", "General"], ["notifications", "Notifications"], ["llm", "Local LLM — Notice AI"] ] as const).filter(([page]) => page !== "llm" || hasModule("notices-ai")).map(([page, label]) => <button key={page} type="button" className={activePage === page ? "is-active" : ""} aria-current={activePage === page ? "page" : undefined} onClick={() => { setActivePage(page); setSearch(""); }}>{label}</button>)}
            {hasModule("local-ai") ? <button type="button" className={activePage === "chat-llm" ? "is-active" : ""} aria-current={activePage === "chat-llm" ? "page" : undefined} onClick={() => { setActivePage("chat-llm"); setSearch(""); }}>Local LLM - Chat</button> : null}
            {hasModule("mcp-server") ? <button type="button" className={activePage === "mcp-access" ? "is-active" : ""} aria-current={activePage === "mcp-access" ? "page" : undefined} onClick={() => { setActivePage("mcp-access"); setSearch(""); }}>MCP Access</button> : null}
            {/* Deferred: see TODO(release-user-access). {isApplicationAdmin() ? <button type="button" className={activePage === "user-access" ? "is-active" : ""} onClick={() => { setActivePage("user-access"); setSearch(""); }}>User Access</button> : null} */}
            </div>
            <div className="unified-settings-nav__footer">
              <span>Fulminate {import.meta.env.VITE_APP_VERSION}</span>
              <div className="settings-share">
                <button className="icon-button unified-settings-nav__share" type="button" aria-label="How to star Fulminate" title="Star Fulminate" onClick={() => setStarGuideOpen(true)}><Star size={16} aria-hidden="true" /></button>
                <button className="icon-button unified-settings-nav__share" type="button" aria-label="Copy repository link" title="Copy repository link" onClick={() => void copyShare()}><Share2 size={16} aria-hidden="true" /></button>
              </div>
            </div>
          </aside>
          <div className="global-settings-modal__body unified-settings-content">
          {isLoading ? <p className="global-settings-modal__message">Loading settings...</p> : null}
          {!isLoading && loadError ? <div className="client-modal__error">{loadError}</div> : null}
          {!isLoading && !loadError && settings && activePage === "general" ? <GeneralSettingsPanel settings={settings} options={BROWSER_OPTIONS} isSaving={isSaving} systemTrayEnabled={systemTrayEnabled} conflictMessage={conflictMessage} actionError={runtimePrompt ? "" : actionError} onBrowserChoice={(value) => void applyBrowserChoice(value)} onDownloadBanner={(value) => void applyDownloadBanner(value)} onKeepBrowserReady={(value) => void applyKeepBrowserReady(value)} onSystemTrayEnabled={(value) => { setSystemTrayEnabledState(value); setSystemTrayEnabled(value); }} onDisplayPreference={(preference, value) => void applyDisplayPreference(preference, value)} onCloseActiveSession={() => void handleCloseActiveSession()} onSettingsChange={onSettingsChange} /> : null}
          {!isLoading && !loadError && activePage === "notifications" ? <NotificationsSettingsPanel /> : null}
          {!isLoading && !loadError && activePage === "llm" ? <OptionalNoticeAiSettingsEntry active /> : null}
          {!isLoading && !loadError && activePage === "chat-llm" && hasModule("local-ai") ? <OptionalChatLlmSettingsEntry /> : null}
          {activePage === "mcp-access" && hasModule("mcp-server") ? <McpGlobalAccessSettingsPanel /> : null}
          {/* Deferred: see TODO(release-user-access). {!isLoading && !loadError && activePage === "user-access" && isApplicationAdmin() ? <UserAccessSettingsPanel /> : null} */}
          </div>
        </div>
      </section>
      {starGuideOpen ? <StarGuide onClose={() => setStarGuideOpen(false)} /> : null}
      {runtimePrompt ? (
        <PlaywrightRuntimePromptModal
          runtimeStatus={runtimePrompt}
          isBusy={isSaving}
          actionError={actionError}
          onClose={() => {
            if (!isSaving) {
              setRuntimePrompt(null);
              setActionError("");
            }
          }}
          onDownload={handleRuntimeDownload}
          onCancelDownload={handleCancelRuntimeDownload}
          canCancel={!!runtimeInstall}
          isCancelling={isCancelling}
          onProceedWithSystemBrowser={handleProceedWithSystemBrowser}
        />
      ) : null}
    </div>
  );
}

function StarGuide({ onClose }: { onClose: () => void }) {
  const modalRef = useModalAccessibility<HTMLElement>({ onClose });
  const starRef = useRef<HTMLButtonElement>(null);
  const { pushNotification } = useAppStatus();
  const openRepository = () => void openExternalUrl("https://github.com/eripathar/Fulminate").catch(() => pushNotification("Could not open GitHub.", { severity: "error" }));
  useEffect(() => {
    const tour = driver({ allowKeyboardControl: false, allowPageInteraction: true, overlayClickBehavior: "none", overlayOpacity: 0, stagePadding: 5, stageRadius: 7, animate: !prefersReducedMotion() });
    let stopCue: (() => void) | undefined;
    const cueTimers: number[] = [];
    const timer = window.setTimeout(() => {
      if (starRef.current) {
        tour.highlight({ element: starRef.current });
        stopCue = cueTarget(starRef.current);
        for (let index = 1; index < 4; index += 1) {
          cueTimers.push(window.setTimeout(() => {
            if (starRef.current) stopCue = cueTarget(starRef.current);
          }, index * 650));
        }
      }
    }, 1000);
    return () => { window.clearTimeout(timer); cueTimers.forEach(window.clearTimeout); stopCue?.(); tour.destroy(); };
  }, []);
  return <div className="settings-star-guide__backdrop" role="presentation">
    <section ref={modalRef} className="settings-star-guide" role="dialog" aria-modal="true" aria-labelledby="settings-star-guide-title" tabIndex={-1}>
      <header><h2 id="settings-star-guide-title">Discover and contribute</h2><button type="button" className="icon-button" aria-label="Close guide" onClick={onClose}>×</button></header>
      <p>Star the repository on GitHub to show your support. You can also contribute to or sponsor the project.</p>
      <div className="settings-star-guide__example" aria-label="Illustration of the GitHub repository header">
        <div className="settings-star-guide__address"><span aria-hidden="true">↻</span><span>https://github.com/eripathar/Fulminate</span></div>
        <div className="settings-star-guide__github-top"><span>eripathar <span className="settings-star-guide__muted"> / </span> <b>Fulminate</b></span><span className="settings-star-guide__search">⌕ &nbsp; Type / to search</span></div>
        <div className="settings-star-guide__tabs"><span>Code</span><span>Issues</span><span>Pull requests</span><span>Actions</span><span>Projects</span><span>Security</span><span>Insights</span></div>
        <div className="settings-star-guide__repo"><div><strong>Fulminate</strong> <small>Private</small></div><div className="settings-star-guide__actions"><span className="settings-star-guide__mock-action">Watch</span><span className="settings-star-guide__mock-action">Fork</span><button ref={starRef} type="button" className="settings-star-guide__star" aria-label="Open Fulminate on GitHub to star it" onClick={openRepository}><Star size={18} aria-hidden="true" /> Star <span className="settings-star-guide__count">63</span><span className="settings-star-guide__arrow"><ChevronDown size={14} aria-hidden="true" /></span></button></div></div>
        <div className="settings-star-guide__toolbar"><span className="settings-star-guide__mock-action"><GitBranch size={16} aria-hidden="true" /> main</span><span><GitBranch size={16} aria-hidden="true" /> 1 Branch</span><span><Tag size={16} aria-hidden="true" /> 0 Tags</span></div>
      </div>
      <button type="button" className="pill-button settings-star-guide__open" onClick={openRepository}>Open GitHub</button>
    </section>
  </div>;
}
