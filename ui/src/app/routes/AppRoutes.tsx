import { StorageSetupGate } from "../bootstrap/StorageSetupGate";
import { lazy, useEffect, useMemo, useRef, useState, type PointerEvent as ReactPointerEvent, type ReactNode } from "react";
import { Move } from "lucide-react";
import { useModalAccessibility } from "../../shared/hooks/useModalAccessibility";
import { getWorkspaceCommands } from "../commands/commandRegistry";
import { WorkspaceOverlays } from "./WorkspaceOverlays";
import { WorkspaceRouteScene } from "./WorkspaceRouteScene";
import { AppShell } from "../shell/AppShell";
import { WorkspaceTopbar } from "../shell/WorkspaceTopbar";
import { SwitchModeModal } from "../../features/browser/SwitchModeModal";
import { ClientSelectionPage } from "../../features/clients/components/ClientSelectionPage";
import type { ClientRecord } from "../../features/clients/records";
// OLD (banner Save-As modal) — disabled in favour of the auto-save toast stack
// below. Kept imported-but-unused so a one-line revert here + one line in
// Application/browser_core/session.py _on_download restores the old flow.
// import { ManualDownloadBanner } from "../../features/browser/ManualDownloadBanner";
// import { useManualDownloadPending } from "../../features/browser/useManualDownloadPending";
import { ManualDownloadToastStack } from "../../features/browser/ManualDownloadToastStack";
import { useIncomeTaxLogin } from "../../features/clients/useIncomeTaxLogin";
import { LazyFeatureBoundary } from "../../shared/components/LazyFeatureBoundary";
import { ClientEditOverlays } from "./ClientEditOverlays";
import { PortalWorkflowOverlays } from "./PortalWorkflowOverlays";
import { useClientWorkspace } from "./useClientWorkspace";
import { usePortalStatus } from "./usePortalStatus";
import { useWorkspaceNavigation } from "./useWorkspaceNavigation";
import { isDownloadsRoute, shouldIgnoreBackShortcut } from "./routeState";
import { DashboardOperations } from "./DashboardOperations";
import { isSystemTrayEnabled, minimizeCurrentWindow, minimizeToTray, updateTrayActivity } from "../../lib/native";
import { useWorkspaceDateRange } from "./useWorkspaceDateRange";
import { useWorkspaceRuntime } from "./useWorkspaceRuntime";
import { INCOME_TAX_TRANSITION_NAMES, type IncomeTaxModuleTransitionStyle } from "../../features/incomeTax/incomeTaxDashboardRecords";
import { useModuleRegistry } from "../modules/useModuleRegistry";
import { useTaskNotifications } from "../../features/automations/useTaskNotifications";
import { WelcomeScreen } from "../../features/welcome/WelcomeScreen";
import { ScheduleRuntimeOverlays } from "../../features/automations/ScheduleRuntimeOverlays";
import { ActivityCenter } from "../activity/ActivityCenter";
import { requestJson } from "../../api/client";
import { clearApplicationSession, removeApplicationSessionPersistence, restoreApplicationSession, subscribeApplicationSession, captureApplicationSession } from "../../api/appSession";
import { isApplicationSessionError } from "../../api/requestTransport";
import { readPersistedApplicationSession } from "../../lib/native";
const SearchTpModal = lazy(() => import("../../features/searchTp/SearchTpModal").then((module) => ({ default: module.SearchTpModal })));
const SHOW_TRANSITION_SELECTOR_MOVE_HANDLE = true;
const SHOW_ACTIVITY_CENTER = true;
const SHOW_MODULE_TRANSITIONS = false;

type SearchTpLoginRequest = {
  client: ClientRecord;
  status: "preparing" | "waiting_credentials" | "running" | "logging_in";
  resolve: (sessionId: string) => void;
  reject: (error: Error) => void;
};

export function AppRoutes({ initialSetupUsername = null, consumeSetupUsername = () => {} }: { initialSetupUsername?: string | null; consumeSetupUsername?: () => void } = {}) {
  const [authenticationState, setAuthenticationState] = useState<"checking" | "anonymous" | "authenticated" | "password-change">("checking");
  const [authenticationNotice, setAuthenticationNotice] = useState("");
  const [hashChangeCount, setHashChangeCount] = useState(0);
  useEffect(() => subscribeApplicationSession(() => setAuthenticationState((current) => current === "checking" ? current : "anonymous")), []);
  useEffect(() => {
    const onHashChange = () => setHashChangeCount((count) => count + 1);
    window.addEventListener("hashchange", onHashChange);
    return () => window.removeEventListener("hashchange", onHashChange);
  }, []);
  useEffect(() => {
    let cancelled = false;
    void (async () => {
      try {
        const token = await readPersistedApplicationSession();
        if (cancelled) return;
        if (!token) { setAuthenticationState("anonymous"); return; }
        restoreApplicationSession(token);
        const result = await requestJson<{ role: string; expires_in_seconds: number; must_change_password: boolean }>("/api/app-auth/me");
        if (cancelled) return;
        if (!restoreApplicationSession(token, result.role, result.expires_in_seconds ?? 0)) {
          setAuthenticationNotice("Your sign-in has expired. Please sign in again.");
          setAuthenticationState("anonymous"); return;
        }
        setAuthenticationState(result.must_change_password ? "password-change" : "authenticated");
      } catch (error) {
        if (cancelled) return;
        clearApplicationSession(isApplicationSessionError(error));
        setAuthenticationNotice(isApplicationSessionError(error) ? "Your sign-in is no longer valid. Please sign in again." : "Could not check your saved sign-in. Reload to try again, or sign in.");
        setAuthenticationState("anonymous");
      }
    })();
    return () => { cancelled = true; };
  }, []);
  useEffect(() => {
    if (authenticationState === "checking") return;
    const isWelcomeRoute = window.location.hash.replace(/^#\/?/, "").trim() === "welcome";
    if (authenticationState === "anonymous" && !isWelcomeRoute) {
      window.history.replaceState(null, "", "#/welcome");
    }
    if (authenticationState === "authenticated" && isWelcomeRoute) {
      window.history.replaceState(null, "", "#/select-client");
    }
  }, [authenticationState, hashChangeCount]);
  useEffect(() => {
    if (authenticationState === "authenticated" || authenticationState === "password-change") consumeSetupUsername();
  }, [authenticationState, consumeSetupUsername]);
  const { loaded, hasModule } = useModuleRegistry();
  if (!loaded) return <div className="startup-gate">Starting core workspace...</div>;
  const handleLogout = async () => {
    const account = captureApplicationSession();
    let remoteLogoutFailed = false, persistenceRemovalFailed = false;
    try {
      await requestJson("/api/app-auth/logout", { method: "POST", body: "{}" });
    } catch { remoteLogoutFailed = true; }
    try {
      await removeApplicationSessionPersistence(account);
    } catch { persistenceRemovalFailed = true; }
    if (captureApplicationSession() !== account) return;
    clearApplicationSession(false);
    setAuthenticationNotice(persistenceRemovalFailed
      ? remoteLogoutFailed ? "The workspace was cleared, but sign-out could not be confirmed and the saved sign-in could not be removed. Reloading may sign you in again." : "Signed out on the server. The saved sign-in could not be removed, but it is no longer valid."
      : remoteLogoutFailed ? "Signed out on this device. The server could not confirm sign-out." : "");
    setAuthenticationState("anonymous");
  };
  if (authenticationState === "checking") return <div className="startup-gate">Checking sign-in...</div>;
  if (authenticationState !== "authenticated") {
    return <WelcomeScreen initialSetupUsername={authenticationState === "anonymous" ? initialSetupUsername : null} consumeSetupUsername={consumeSetupUsername} initialPasswordChange={authenticationState === "password-change"} notice={authenticationNotice} onContinue={() => { setAuthenticationNotice(""); window.history.replaceState(null, "", "#/select-client"); setAuthenticationState("authenticated"); }} />;
  }
  return (
    <StorageSetupGate onLogout={handleLogout}><ResolvedAppRoutes
      downloadPwAvailable={hasModule("download-pw")}
      ledgersAvailable={hasModule("ledgers")}
      noticesAvailable={hasModule("notices-basic")}
      onLogout={handleLogout}
    /></StorageSetupGate>
  );
}

function ResolvedAppRoutes({ downloadPwAvailable, ledgersAvailable, noticesAvailable, onLogout }: {
  downloadPwAvailable: boolean;
  ledgersAvailable: boolean;
  noticesAvailable: boolean;
  onLogout: () => Promise<void>;
}) {
  useTaskNotifications();
  const [mobileDrawerOpen, setMobileDrawerOpen] = useState(false);
  const modulesLoaded = true;
  const navigation = useWorkspaceNavigation();
  const { fromMonth, toMonth, setRange, maxMonth, fyOptions, periods } = useWorkspaceDateRange(navigation.route === "reco-8a-2b");
  const [assessmentYear, setAssessmentYear] = useState("2026-27");
  const [searchTpClientSelect, setSearchTpClientSelect] = useState(false);
  const [searchTpLoginClient, setSearchTpLoginClient] = useState<ClientRecord | null>(null);
  const [searchTpLoginRequest, setSearchTpLoginRequest] = useState<SearchTpLoginRequest | null>(null);
  const searchTpLoginInFlightRef = useRef(false);
  const searchTpLoginRequestRef = useRef<SearchTpLoginRequest | null>(null);
  const [transitionStyle, setTransitionStyle] = useState<IncomeTaxModuleTransitionStyle>(1);
  const [moduleTransitioning, setModuleTransitioning] = useState(false);
  const [transitionSelectorPosition, setTransitionSelectorPosition] = useState({ right: 16, bottom: 52 });
  const workspace = useClientWorkspace({ navigateToRoute: navigation.navigateToRoute });
  const { clearUpcomingNotice } = workspace;
  useEffect(() => {
    if (navigation.route !== "notices") clearUpcomingNotice();
  }, [clearUpcomingNotice, navigation.route]);
  const handleLogout = () => {
    workspace.clearSelectedClient();
    navigation.navigateToRoute("select-client", "back");
    void onLogout();
  };
  const portal = usePortalStatus({
    selectedClient: workspace.selectedClient,
    defaultDownloadDir: workspace.clientsResponse?.defaultDownloadDir ?? "",
    onSessionUpdate: workspace.updateSelectedClientSession,
  });
  const operations = DashboardOperations({
    workspace,
    portal,
    fromMonth,
    toMonth,
    ledgersAvailable,
  });
  const {
    latestEvent, backgroundDownloadCount, settingsOpen, setSettingsOpen,
    globalSettings, setGlobalSettings, isLoadingSettings,
    settingsLoadError, isCommandPaletteOpen, setIsCommandPaletteOpen,
    browserMode, switchModeModalOpen,
    setSwitchModeModalOpen, switchModeTarget, setSwitchModeTarget, isSwitchingMode,
    searchTpOpen, setSearchTpOpen, postStatus, dashboardConso,
    dashboardLedgers, dashboardPdfMerge, dashboardGstr1Vs3bReco, dashboardRefund,
  } = operations;
  const incomeTaxLogin = useIncomeTaxLogin(postStatus, workspace.selectedClient, workspace.updateSelectedClientConnectionLabel);
  const runtime = useWorkspaceRuntime({ workspace, portal, operations });
  const workspaceCommands = useMemo(
    () => getWorkspaceCommands().filter((command) => {
      if (ledgersAvailable) return true;
      if (command.group === "Ledgers") return false;
      return command.mode !== "navigate" || !["ecl", "credit_ledger", "credit_reversal_reclaim"].includes(command.pageId);
    }),
    [ledgersAvailable],
  );
  // OLD: const { pending: pendingManualDownload, refresh: refreshPendingManualDownload } = useManualDownloadPending();

  useEffect(() => {
    if ((navigation.route === "annual-package" || navigation.route === "dashboard" || navigation.route.startsWith("conso-") || navigation.route === "income-tax" || isDownloadsRoute(navigation.route) || navigation.route === "notices" || navigation.route === "appeals" || navigation.route === "drc03" || navigation.route === "refund-status" || navigation.route === "reco-1-3b" || navigation.route === "reco-3b-2b" || navigation.route === "reco-2b-books" || navigation.route === "reco-ewb-einv" || navigation.route === "reco-8a-2b") && !workspace.selectedClient) {
      navigation.navigateToRoute("select-client", "back");
    }
  }, [navigation, workspace.selectedClient]);

  useEffect(() => {
    if (workspace.selectedClient) {
      return;
    }
    setIsCommandPaletteOpen(false);
  }, [workspace.selectedClient]);

  useEffect(() => {
    const onKeyDown = (event: KeyboardEvent) => {
      if (shouldIgnoreBackShortcut(event.target)) {
        return;
      }
      if ((event.ctrlKey || event.metaKey) && event.key === ",") {
        event.preventDefault();
        runtime.openSettings();
        return;
      }
      if (!workspace.selectedClient) {
        return;
      }
      if (event.key === "/" || ((event.ctrlKey || event.metaKey) && event.key.toLowerCase() === "k")) {
        event.preventDefault();
        setIsCommandPaletteOpen(true);
      }
    };

    window.addEventListener("keydown", onKeyDown);
    return () => window.removeEventListener("keydown", onKeyDown);
  }, [runtime, workspace.selectedClient]);

  useEffect(() => {
    if (!workspace.selectedClient?.connectionLabel) {
      return;
    }
    postStatus("LOGIN_STATUS", workspace.selectedClient.connectionLabel);
  }, [workspace.selectedClient?.connectionLabel]);

  useEffect(() => {
    searchTpLoginRequestRef.current = searchTpLoginRequest;
  }, [searchTpLoginRequest]);

  useEffect(() => {
    if (!searchTpLoginRequest) {
      return;
    }
    const requestKey = `${searchTpLoginRequest.client.username}-${searchTpLoginRequest.client.gstin}`;

    if (searchTpLoginRequest.status === "waiting_credentials") {
      const refreshedClient = workspace.clientsResponse?.clients.find(
        (client: ClientRecord) => `${client.username}-${client.gstin}` === requestKey && client.hasPassword,
      );
      if (refreshedClient) {
        setSearchTpLoginClient(refreshedClient);
        setSearchTpLoginRequest({ ...searchTpLoginRequest, client: refreshedClient, status: "preparing" });
      }
      return;
    }

    if (searchTpLoginRequest.status === "preparing") {
      if (!workspace.prepareClientForPortal(searchTpLoginRequest.client)) {
        setSearchTpLoginRequest({ ...searchTpLoginRequest, status: "waiting_credentials" });
        return;
      }
      setSearchTpLoginRequest({ ...searchTpLoginRequest, status: "running" });
      return;
    }

    if (searchTpLoginRequest.status === "running") {
      const selectedKey = workspace.selectedClient ? `${workspace.selectedClient.username}-${workspace.selectedClient.gstin}` : "";
      if (selectedKey === requestKey) {
        setSearchTpLoginRequest({ ...searchTpLoginRequest, status: "logging_in" });
      }
      return;
    }

    if (searchTpLoginRequest.status !== "logging_in" || searchTpLoginInFlightRef.current) {
      return;
    }
    const selectedKey = workspace.selectedClient ? `${workspace.selectedClient.username}-${workspace.selectedClient.gstin}` : "";
    if (selectedKey !== requestKey) {
      return;
    }

    searchTpLoginInFlightRef.current = true;
    void portal.ensurePortalReady()
      .then((status: any) => {
        if (searchTpLoginRequestRef.current !== searchTpLoginRequest) {
          return;
        }
        if (status?.state === "logged_in" && status.sessionId) {
          searchTpLoginRequest.resolve(status.sessionId);
          setSearchTpLoginRequest(null);
          return;
        }
        const message = status?.message || "GST login is required before Search TP can continue.";
        searchTpLoginRequest.reject(new Error(message));
        setSearchTpLoginRequest(null);
      })
      .catch((error: unknown) => {
        if (searchTpLoginRequestRef.current !== searchTpLoginRequest) {
          return;
        }
        searchTpLoginRequest.reject(error instanceof Error ? error : new Error("GST login failed."));
        setSearchTpLoginRequest(null);
      })
      .finally(() => {
        searchTpLoginInFlightRef.current = false;
      });
  }, [portal, searchTpLoginRequest, workspace]);

  const processingActivityCount = [
    dashboardConso.isBusy,
    dashboardPdfMerge.job?.status === "running",
    dashboardLedgers.modalState.isBusy,
    dashboardGstr1Vs3bReco.modalState.isBusy,
    dashboardRefund.job?.status === "running",
  ].filter(Boolean).length;
  const portalActivityCount = portal.isPortalActionPending ? 1 : 0;
  const activeActivityCount = backgroundDownloadCount + processingActivityCount + portalActivityCount;
  const portalSessionActive = portal.portalStatus?.state === "logged_in";
  const searchTpSessionId = portalSessionActive ? portal.portalStatus?.sessionId ?? "" : "";
  const searchTpConnectingClientKey = workspace.selectedClient
    && workspace.selectedClient.sessionId
    && workspace.selectedClient.connectionLabel === "Connecting..."
    ? `${workspace.selectedClient.username}-${workspace.selectedClient.gstin}`
    : null;
  const trayActivityStatus = backgroundDownloadCount > 0
    ? "Downloading"
    : processingActivityCount > 0
      ? "Processing"
      : portalActivityCount > 0
        ? "Portal active"
        : latestEvent?.category === "GENERAL_ERROR"
          ? "Error"
          : portalSessionActive
            ? "Portal active"
            : "Idle";

  useEffect(() => {
    void updateTrayActivity(trayActivityStatus, activeActivityCount);
  }, [activeActivityCount, trayActivityStatus]);

  useEffect(() => {
    if (!modulesLoaded || navigation.route !== "downloads" || downloadPwAvailable) return;
    postStatus("GENERAL_ERROR", "Portal Downloads module is not installed.");
    navigation.navigateToRoute(workspace.selectedClient ? "dashboard" : "select-client", "back");
  }, [downloadPwAvailable, modulesLoaded, navigation, postStatus, workspace.selectedClient]);

  const activeModule = navigation.route === "income-tax" ? "income-tax" : "gst";
  const sharedTopbar = workspace.selectedClient ? (
    <WorkspaceTopbar
      selectedClient={workspace.selectedClient}
      portalBusy={activeModule === "income-tax" ? incomeTaxLogin.activeKey !== null : portal.isPortalActionPending}
      portalStatus={activeModule === "income-tax" ? null : portal.portalStatus}
      browserMode={browserMode}
      fromMonth={fromMonth}
      toMonth={toMonth}
      maxMonth={maxMonth}
      fyOptions={fyOptions}
      onRangeChange={setRange}
      onPortalClick={() => {
        if (activeModule === "income-tax") {
          if (!workspace.selectedClient) {
            return;
          }
          if (incomeTaxLogin.activeKey) {
            return;
          }
          workspace.updateSelectedClientConnectionLabel("Connecting...");
          void incomeTaxLogin.login(workspace.selectedClient, "income_tax").then((result) => {
            workspace.updateSelectedClientConnectionLabel(
              result?.state === "logged_in" ? "Connected" : "Not connected",
            );
          });
          return;
        }
        void portal.activatePortal().then((status) => {
          postStatus("LOGIN_STATUS", status.message);
        }).catch((error) => {
          postStatus("GENERAL_ERROR", error instanceof Error ? error.message : "Portal refresh failed.");
        });
      }}
      onCommandPaletteClick={() => setIsCommandPaletteOpen(true)}
      onMinimizeToTray={() => {
        const minimize = isSystemTrayEnabled() ? minimizeToTray : minimizeCurrentWindow;
        void minimize().catch((error) => {
          postStatus("GENERAL_ERROR", error instanceof Error ? error.message : "Could not minimize Fulminate to the system tray.");
        });
      }}
      onSettingsClick={runtime.openSettings}
      onNoticesDashboardClick={noticesAvailable && navigation.route === "notices" ? () => navigation.navigateToRoute("notices") : undefined}
      onClientNameClick={navigation.navigateBackToClientSelection}
      onEditClientClick={() => {
        if (workspace.selectedClient) {
          workspace.handleEditClient(workspace.selectedClient);
        }
      }}
      module={activeModule}
      assessmentYear={assessmentYear}
      onAssessmentYearChange={setAssessmentYear}
    />
  ) : undefined;

  const handleModuleToggle = () => {
    if (!workspace.selectedClient || moduleTransitioning) {
      return;
    }
    if (navigation.route !== "income-tax" && !workspace.selectedClient.hasIncomeTaxCredentials) {
      postStatus("GENERAL_ERROR", "Income Tax credentials are not available for this client.");
      return;
    }
    setModuleTransitioning(true);
    window.setTimeout(() => {
      navigation.navigateToRoute(
        navigation.route === "income-tax" ? "dashboard" : "income-tax",
        navigation.route === "income-tax" ? "back" : "forward",
      );
    }, 200);
    window.setTimeout(() => setModuleTransitioning(false), 520);
  };

  const handleClosePortalWorkflow = () => {
    workspace.clearActiveLoginClientKey();
    portal.dismissWorkflowModal();
  };

  const handleSearchTpClientSelected = (client: ClientRecord) => {
    setSearchTpLoginClient(client);
    setSearchTpClientSelect(false);
  };

  const ensureSearchTpLogin = (client: ClientRecord) => {
    if (searchTpSessionId) {
      return Promise.resolve(searchTpSessionId);
    }
    return new Promise<string>((resolve, reject) => {
      setSearchTpLoginRequest({ client, status: "preparing", resolve, reject });
    });
  };

  const cancelSearchTpLoginRequest = () => {
    setSearchTpLoginRequest((current) => {
      current?.reject(new Error("Search TP login cancelled."));
      return null;
    });
  };

  const handleTransitionSelectorPointerDown = (event: ReactPointerEvent<HTMLButtonElement>) => {
    const startX = event.clientX;
    const startY = event.clientY;
    const startRight = transitionSelectorPosition.right;
    const startBottom = transitionSelectorPosition.bottom;
    const handleNode = event.currentTarget;

    event.preventDefault();
    handleNode.setPointerCapture?.(event.pointerId);

    const onPointerMove = (moveEvent: PointerEvent) => {
      const nextRight = Math.max(8, startRight - (moveEvent.clientX - startX));
      const nextBottom = Math.max(8, startBottom - (moveEvent.clientY - startY));
      setTransitionSelectorPosition({ right: nextRight, bottom: nextBottom });
    };

    const onPointerUp = () => {
      window.removeEventListener("pointermove", onPointerMove);
      window.removeEventListener("pointerup", onPointerUp);
      window.removeEventListener("pointercancel", onPointerUp);
      window.removeEventListener("blur", onPointerUp);
      handleNode.removeEventListener("lostpointercapture", onPointerUp);
    };

    window.addEventListener("pointermove", onPointerMove);
    window.addEventListener("pointerup", onPointerUp);
    window.addEventListener("pointercancel", onPointerUp);
    window.addEventListener("blur", onPointerUp);
    handleNode.addEventListener("lostpointercapture", onPointerUp);
  };

  let shellVariant: "landing" | "workspace" = "landing";
  let shellMainClassName: string | undefined;
  let routeContent = (
    <WorkspaceRouteScene
      navigation={navigation} upcomingEnabled={globalSettings?.upcomingEnabled === true}
      workspace={workspace}
      portal={portal}
      postStatus={postStatus}
      dashboardConso={dashboardConso}
      dashboardPdfMerge={dashboardPdfMerge}
      dashboardLedgers={dashboardLedgers}
      dashboardGstr1Vs3bReco={dashboardGstr1Vs3bReco}
      dashboardRefund={dashboardRefund}
      selectedPeriods={periods}
      currentMaxMonth={maxMonth}
      onPeriodRangeChange={setRange}
      incomeTaxLoginId=""
      assessmentYear={assessmentYear}
      incomeTaxLogin={incomeTaxLogin}
      downloadPwAvailable={downloadPwAvailable}
      ledgersAvailable={ledgersAvailable}
      onHeadedManualActive={() => {
        setSwitchModeTarget("headed_automated");
        setSwitchModeModalOpen(true);
      }}
    />
  );

  if (navigation.route === "filing-status") {
    shellMainClassName = "landing-main--filing-status";
  } else if (isDownloadsRoute(navigation.route) && workspace.selectedClient) {
    shellVariant = "workspace";
    shellMainClassName = "workspace-main--downloads";
  } else if (
    (navigation.route === "annual-package" || navigation.route === "dashboard" || navigation.route.startsWith("conso-") || navigation.route === "income-tax" || navigation.route === "notices" || navigation.route === "appeals" || navigation.route === "drc03" || navigation.route === "refund-status" || navigation.route === "automations" || navigation.route === "reco-1-3b" || navigation.route === "reco-3b-2b" || navigation.route === "reco-2b-books" || navigation.route === "reco-ewb-einv" || navigation.route === "reco-8a-2b")
    && workspace.selectedClient
  ) {
    shellVariant = "workspace";
  }

  return (
    <>
      <div className={`module-transition-stage module-transition-stage--${transitionStyle}${moduleTransitioning ? " module-transition-stage--active" : ""}`}>
        <div className={`module-transition-overlay module-transition-overlay--${transitionStyle}${moduleTransitioning ? " module-transition-overlay--active" : ""}`} />
        <AppShell
          variant={shellVariant}
          topbar={shellVariant === "workspace" ? sharedTopbar : undefined}
          activeSidebarRoute={navigation.activeSidebarRoute}
          dashboardHelpAvailable={navigation.route === "dashboard"}
          onSidebarNavigate={navigation.navigateFromSidebar}
          disabledSidebarRoutes={activeModule === "income-tax" ? ["dashboard", "reconciliation", "notices", "inventory", "automations"] : undefined}
          hiddenSidebarRoutes={!downloadPwAvailable ? ["downloads"] : undefined}
          moduleLabel={activeModule === "income-tax" ? "IT" : "G"}
          onModuleToggle={handleModuleToggle}
          onLogout={handleLogout}
          onSettingsClick={runtime.openSettings}
          onMinimizeToTray={() => {
            const minimize = isSystemTrayEnabled() ? minimizeToTray : minimizeCurrentWindow;
            void minimize().catch((error) => {
              postStatus("GENERAL_ERROR", error instanceof Error ? error.message : "Could not minimize Fulminate to the system tray.");
            });
          }}
          onSearchTpClick={(event?: any) => {
            event?.preventDefault?.();
            setSearchTpOpen(true);
            setSearchTpClientSelect(false);
            setSearchTpLoginClient(workspace.selectedClient ?? null);
            cancelSearchTpLoginRequest();
          }}
          onFilingStatusClick={(event) => {
            event.preventDefault();
            navigation.navigateToFilingStatus();
          }}
          mainClassName={shellMainClassName}
          statusEvent={latestEvent}
          backgroundDownloadCount={backgroundDownloadCount}
          mobileDrawerOpen={mobileDrawerOpen}
          onMobileDrawerChange={setMobileDrawerOpen}
        >
          <div className={`route-scene route-scene--${navigation.motionDirection}`}>
            {routeContent}
          </div>
        </AppShell>
        {shellVariant === "workspace" && SHOW_MODULE_TRANSITIONS ? (
          <div
            className="income-tax-transition-selector"
            style={{
              right: `${transitionSelectorPosition.right}px`,
              bottom: `${transitionSelectorPosition.bottom}px`,
            }}
          >
            <div className="income-tax-transition-selector__header">
              <div className="income-tax-transition-selector__title">Module Transitions</div>
              {SHOW_TRANSITION_SELECTOR_MOVE_HANDLE ? (
                <button
                  className="income-tax-transition-selector__move-handle"
                  type="button"
                  aria-label="Move module transitions panel"
                  title="Drag to move"
                  onPointerDown={handleTransitionSelectorPointerDown}
                >
                  <Move aria-hidden="true" />
                </button>
              ) : null}
            </div>
            <div className="income-tax-transition-selector__buttons">
              {([1, 2, 3, 4, 5, 6, 7, 8, 9, 10] as IncomeTaxModuleTransitionStyle[]).map((style) => (
                <button
                  key={style}
                  className={style === transitionStyle ? "income-tax-transition-selector__button income-tax-transition-selector__button--active" : "income-tax-transition-selector__button"}
                  type="button"
                  onClick={() => setTransitionStyle(style)}
                >
                  {style}
                </button>
              ))}
            </div>
            <div className="income-tax-transition-selector__desc">{INCOME_TAX_TRANSITION_NAMES[transitionStyle]}</div>
          </div>
        ) : null}
      </div>
      {/* OLD (banner Save-As modal) — replaced by ManualDownloadToastStack below.
          To restore: uncomment the imports/hook above, this block, and the
          dispatch line in Application/browser_core/session.py _on_download.
      <ManualDownloadBanner
        pending={pendingManualDownload}
        onResolved={refreshPendingManualDownload}
        onError={(message) => postStatus("GENERAL_ERROR", message)}
      />
      */}
      <ManualDownloadToastStack />
      {searchTpOpen ? (
        <LazyFeatureBoundary label="Search TP" onClose={() => { setSearchTpOpen(false); setSearchTpClientSelect(false); setSearchTpLoginClient(null); cancelSearchTpLoginRequest(); }}><SearchTpModal
          sessionId={searchTpSessionId}
          loginClient={searchTpLoginClient}
          onRequireLogin={() => {
            if (searchTpSessionId || searchTpLoginClient) {
              return;
            }
            setSearchTpClientSelect(true);
          }}
          onChangeLoginClient={() => {
            setSearchTpClientSelect(true);
          }}
          onEnsureLogin={ensureSearchTpLogin}
          onLoginClientCleared={() => {
            setSearchTpLoginClient(null);
          }}
          onClose={() => {
            setSearchTpOpen(false);
            setSearchTpClientSelect(false);
            setSearchTpLoginClient(null);
            cancelSearchTpLoginRequest();
          }}
        /></LazyFeatureBoundary>
      ) : null}
      {searchTpOpen && searchTpClientSelect ? (
        <SearchTpClientPickerModal onClose={() => setSearchTpClientSelect(false)}>
          <ClientSelectionPage
            clients={workspace.clientsResponse?.clients ?? []}
            isLoading={workspace.isLoadingClients}
            loadError={workspace.clientLoadError}
            connectingClientKey={searchTpConnectingClientKey}
            incomeTaxLoginKey={incomeTaxLogin.activeKey}
            incomeTaxMessage={incomeTaxLogin.message}
            pendingCredentialClient={workspace.pendingCredentialClient}
            onContinuePendingClient={workspace.handleContinuePendingClient}
            onOpenAddClient={() => workspace.setClientModalState({ mode: "create" })}
            onEditClient={workspace.handleEditClient}
            onLoginClient={handleSearchTpClientSelected}
            onIncomeTaxLogin={() => undefined}
            onOpenIncomeTaxClient={() => undefined}
            onRetryLoad={() => void workspace.loadClients()}
            onSelectClient={handleSearchTpClientSelected}
            requireGstCredentials
            variant="search_tp"
          />
        </SearchTpClientPickerModal>
      ) : null}
      <WorkspaceOverlays
        workspace={workspace}
        globalSettings={globalSettings}
        isLoadingSettings={isLoadingSettings}
        settingsLoadError={settingsLoadError}
        settingsOpen={settingsOpen}
        setSettingsOpen={setSettingsOpen}
        setGlobalSettings={setGlobalSettings}
        isCommandPaletteOpen={isCommandPaletteOpen}
        setIsCommandPaletteOpen={setIsCommandPaletteOpen}
        workspaceCommands={workspaceCommands}
        executeCommand={runtime.executeCommand}
        dashboardConso={dashboardConso}
        dashboardPdfMerge={dashboardPdfMerge}
        dashboardLedgers={dashboardLedgers}
        dashboardGstr1Vs3bReco={dashboardGstr1Vs3bReco}
        dashboardRefund={dashboardRefund}
        ledgersAvailable={ledgersAvailable}
        postStatus={postStatus}
      />
      <PortalWorkflowOverlays
        portal={portal}
        incomeTaxLogin={incomeTaxLogin}
        onClosePortalWorkflow={handleClosePortalWorkflow}
      />
      <ClientEditOverlays workspace={workspace} portal={portal} smootherTransitions={globalSettings?.smootherTransitions ?? true} />
      <ScheduleRuntimeOverlays
        currentClientId={workspace.selectedClient?.clientId ?? ""}
        onOpenSchedule={(scheduleId) => {
          navigation.navigateToRoute("automations", "forward");
          if (scheduleId) window.setTimeout(() => window.dispatchEvent(new CustomEvent("fulminate:focus-schedule", { detail: { scheduleId } })), 120);
        }}
        onOpenLogin={() => { void portal.ensurePortalReady(); }}
      />
      {switchModeModalOpen && (
        <SwitchModeModal
          targetMode={switchModeTarget}
          isBusy={isSwitchingMode}
          onConfirm={() => void runtime.handleSwitchModeConfirm()}
          onCancel={() => setSwitchModeModalOpen(false)}
        />
      )}
      {SHOW_ACTIVITY_CENTER ? <ActivityCenter currentGstin={workspace.selectedClient?.gstin ?? ""} /> : null}
    </>
  );
}

function SearchTpClientPickerModal({ onClose, children }: { onClose: () => void; children: ReactNode }) {
  const modalRef = useModalAccessibility<HTMLDivElement>({ onClose });
  return (
    <div
      className="client-modal-backdrop search-tp-client-picker-backdrop"
      role="presentation"
      onPointerDown={(event) => {
        if (event.target === event.currentTarget) {
          onClose();
        }
      }}
    >
      <div
        ref={modalRef}
        className="search-tp-client-picker-panel"
        role="dialog"
        aria-modal="true"
        aria-label="Select Search TP client"
        tabIndex={-1}
        onPointerDown={(event) => event.stopPropagation()}
      >
        {children}
      </div>
    </div>
  );
}
