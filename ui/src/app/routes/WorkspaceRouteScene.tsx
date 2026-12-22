import { lazy, Suspense, useEffect, useState } from "react";
import { ClientSelectionPage } from "../../features/clients/components/ClientSelectionPage";
import { Upcoming } from "../../features/clients/components/upcoming";
import { useUpcomingAccessChanges, useUpcomingNotices } from "../../features/clients/upcomingApi";
import { isScopedRemote } from "../../api/runtimeMode";
import { DashboardOverviewPage } from "../../features/overview/components/DashboardOverviewPage";
import { BOOKS_RECO_UI_CONFIG } from "../../features/reconciliation/booksRecoConfig";
import { getDownloadsPage, getDownloadsRoute, isDownloadsRoute, type MotionDirection, type RouteKey } from "./routeState";
import { OptionalModuleBoundary } from "../modules/OptionalModuleBoundary";
import { useModuleRegistry } from "../modules/useModuleRegistry";
import { LazyFeatureBoundary } from "../../shared/components/LazyFeatureBoundary";
import type { useIncomeTaxLogin } from "../../features/clients/useIncomeTaxLogin";
import type { DashboardOperations } from "./DashboardOperations";
import type { useClientWorkspace } from "./useClientWorkspace";
import type { usePortalStatus } from "./usePortalStatus";
import { createWorkspaceDownloadStates } from "../../features/downloads/downloadsExecutionState";

const DownloadsPage = lazy(() => import("../../features/downloads/DownloadsModule"));
const LedgerDashboardModule = lazy(() => import("../../features/overview/ledger/LedgerDashboardModule"));
const NoticesModule = lazy(() => import("../../features/notices/NoticesModule"));
const AppealsPage = lazy(() => import("../../features/appeals/AppealsModule"));
const RefundStatusPage = lazy(() => import("../../features/refund-status/RefundStatusModule"));
const BooksRecoPage = lazy(() => import("../../features/reconciliation/components/BooksRecoPage").then((module) => ({ default: module.BooksRecoPage })));
const OutwardRecoPage = lazy(() => import("../../features/reconciliation/components/OutwardRecoPage").then((module) => ({ default: module.OutwardRecoPage })));
const RandomRecoPage = lazy(() => import("../../features/reconciliation/components/RandomRecoPage").then((module) => ({ default: module.RandomRecoPage })));
const ReconciliationPage = lazy(() => import("../../features/reconciliation/components/ReconciliationPage").then((module) => ({ default: module.ReconciliationPage })));
const ConsoPage = lazy(() => import("../../features/overview/components/ConsoPage").then((module) => ({ default: module.ConsoPage })));
const AutomationsPage = lazy(() => import("../../features/automations/AutomationsPage").then((module) => ({ default: module.AutomationsPage })));
const IncomeTaxDashboardPage = lazy(() => import("../../features/incomeTax/components/IncomeTaxDashboardPage").then((module) => ({ default: module.IncomeTaxDashboardPage })));
const AnnualPackagePage = lazy(() => import("../../features/overview/components/AnnualPackagePage").then((module) => ({ default: module.AnnualPackagePage })));
const ClientDataModal = lazy(() => import("../../features/clients/components/ClientDataModal").then((module) => ({ default: module.ClientDataModal })));

type WorkspaceRouteSceneProps = {
  navigation: {
    route: RouteKey;
    navigateToRoute: (route: RouteKey, motion?: MotionDirection) => void;
    navigateBackFromFilingStatus: () => void;
  };
  workspace: ReturnType<typeof useClientWorkspace>;
  portal: ReturnType<typeof usePortalStatus>;
  postStatus: (category: "LOGIN_STATUS" | "CONSO_PROGRESS" | "DOWNLOAD_PROGRESS" | "FOLDER_OPEN" | "BROWSER_MODE" | "GENERAL_ERROR", message: string) => void;
  dashboardConso: ReturnType<typeof DashboardOperations>["dashboardConso"];
  dashboardPdfMerge: ReturnType<typeof DashboardOperations>["dashboardPdfMerge"];
  dashboardLedgers: ReturnType<typeof DashboardOperations>["dashboardLedgers"];
  dashboardGstr1Vs3bReco: ReturnType<typeof DashboardOperations>["dashboardGstr1Vs3bReco"];
  dashboardRefund: ReturnType<typeof DashboardOperations>["dashboardRefund"];
  selectedPeriods: string[];
  currentMaxMonth: string;
  onPeriodRangeChange: (fromMonth: string, toMonth: string) => void;
  onHeadedManualActive?: () => void;
  incomeTaxLoginId: string;
  assessmentYear: string;
  incomeTaxLogin: ReturnType<typeof useIncomeTaxLogin>;
  downloadPwAvailable: boolean;
  ledgersAvailable: boolean;
  upcomingEnabled: boolean;
};

function UnavailableNoticesRedirect({
  navigation,
  workspace,
  postStatus,
}: Pick<WorkspaceRouteSceneProps, "navigation" | "workspace" | "postStatus">) {
  const { records } = useModuleRegistry();
  const record = records.get("notices-basic");
  const message = record?.message || "Notices Basic module is unavailable.";
  useEffect(() => {
    postStatus("GENERAL_ERROR", message);
    navigation.navigateToRoute(workspace.selectedClient ? "dashboard" : "select-client", "back");
  }, [message, navigation, postStatus, workspace.selectedClient]);

  return <p>{message}</p>;
}

export function WorkspaceRouteScene({
  navigation,
  workspace,
  portal,
  postStatus,
  dashboardConso,
  dashboardPdfMerge,
  dashboardLedgers,
  dashboardGstr1Vs3bReco,
  dashboardRefund,
  selectedPeriods,
  currentMaxMonth,
  onPeriodRangeChange,
  onHeadedManualActive,
  incomeTaxLoginId,
  assessmentYear,
  incomeTaxLogin,
  downloadPwAvailable,
  ledgersAvailable,
  upcomingEnabled,
}: WorkspaceRouteSceneProps) {
  const { hasModule, loaded: modulesLoaded } = useModuleRegistry();
  const [clientDataOpen, setClientDataOpen] = useState(false);
  const [downloadStateForClient] = useState(createWorkspaceDownloadStates);
  const noticesAvailable = hasModule("notices-basic");
  const showUpcoming = upcomingEnabled && navigation.route === "select-client";
  useUpcomingAccessChanges(upcomingEnabled && noticesAvailable);
  const upcomingNotices = useUpcomingNotices(showUpcoming && noticesAvailable);
  useEffect(() => {
    if (navigation.route === "notices" && !upcomingEnabled && isScopedRemote()) {
      navigation.navigateToRoute("select-client", "back");
    }
  }, [navigation, upcomingEnabled]);
  useEffect(() => {
    if (navigation.route === "automations" && !workspace.selectedClient) {
      navigation.navigateToRoute("select-client", "back");
    }
  }, [navigation, workspace.selectedClient]);
  const connectingClientKey = workspace.selectedClient
    && workspace.selectedClient.sessionId
    && workspace.selectedClient.connectionLabel === "Connecting..."
    ? `${workspace.selectedClient.username}-${workspace.selectedClient.gstin}`
    : null;

  if (navigation.route === "annual-package" && workspace.selectedClient) return <LazyFeatureBoundary label="Annual Package" resetKey={navigation.route}><AnnualPackagePage key={workspace.selectedClient.clientId} selectedClient={workspace.selectedClient} defaultDownloadDir={workspace.clientsResponse?.defaultDownloadDir ?? ""} onNavigateBack={() => navigation.navigateToRoute("dashboard", "back")} ensurePortalReady={portal.ensurePortalReady} /></LazyFeatureBoundary>;

  if ((navigation.route === "conso-gstr1" || navigation.route === "conso-gstr2b" || navigation.route === "conso-gstr3b") && workspace.selectedClient) {
    const consoKey = navigation.route === "conso-gstr1" ? "gstr1" : navigation.route === "conso-gstr2b" ? "gstr2b" : "gstr3b";
    const consoBusy = dashboardConso.isBusy
      || dashboardPdfMerge.job?.status === "running"
      || dashboardPdfMerge.job?.status === "awaiting_input";
    return (
      <LazyFeatureBoundary label="Consolidation" resetKey={navigation.route}><ConsoPage
        consoKey={consoKey}
        selectedClient={workspace.selectedClient}
        defaultDownloadDir={workspace.clientsResponse?.defaultDownloadDir ?? ""}
        selectedPeriods={selectedPeriods}
        busy={consoBusy}
        onNavigateBack={() => navigation.navigateToRoute("dashboard", "back")}
        onRun={(key, validate, sourceOverrides) => dashboardConso.launchConso(key, validate, undefined, sourceOverrides)}
        onMergePdfs={(key) => dashboardPdfMerge.launchPdfMerge(key)}
      /></LazyFeatureBoundary>
    );
  }

  if (navigation.route === "reco-ewb-einv" && workspace.selectedClient) {
    return (
      <LazyFeatureBoundary key={`${navigation.route}:${workspace.selectedClient.clientId}`} label="Outward reconciliation" resetKey={navigation.route}><OutwardRecoPage
        selectedClient={workspace.selectedClient}
        defaultDownloadDir={workspace.clientsResponse?.defaultDownloadDir ?? ""}
        onNavigateBack={() => navigation.navigateToRoute("dashboard", "back")}
        postStatus={postStatus}
        ensurePortalReady={portal.ensurePortalReady}
        selectedPeriods={selectedPeriods}
        currentMaxMonth={currentMaxMonth}
        onPeriodRangeChange={onPeriodRangeChange}
      /></LazyFeatureBoundary>
    );
  }
  if (navigation.route === "reco-8a-2b" && workspace.selectedClient) return <LazyFeatureBoundary key={`${navigation.route}:${workspace.selectedClient.clientId}`} label="Reconciliation" resetKey={navigation.route}><BooksRecoPage config={BOOKS_RECO_UI_CONFIG.gstr8a_vs_2b} selectedClient={workspace.selectedClient} defaultDownloadDir={workspace.clientsResponse?.defaultDownloadDir ?? ""} onNavigateBack={() => navigation.navigateToRoute("dashboard", "back")} postStatus={postStatus} selectedPeriods={selectedPeriods} currentMaxMonth={currentMaxMonth} onPeriodRangeChange={onPeriodRangeChange} ensurePortalReady={portal.ensurePortalReady} /></LazyFeatureBoundary>;

  if ((navigation.route === "reco-1-3b" || navigation.route === "reco-3b-2b" || navigation.route === "reco-2b-books") && workspace.selectedClient) {
    return <LazyFeatureBoundary label="Reconciliation" resetKey={navigation.route}>{navigation.route === "reco-2b-books" ? (
      workspace.activeBooksRecoKind === "random_reco" ? (
        <RandomRecoPage
          key={workspace.selectedClient.clientId}
          selectedClient={workspace.selectedClient}
          defaultDownloadDir={workspace.clientsResponse?.defaultDownloadDir ?? ""}
          onNavigateBack={() => navigation.navigateToRoute("dashboard", "back")}
          postStatus={postStatus}
        />
      ) : (
        <BooksRecoPage
          key={`${workspace.activeBooksRecoKind}:${workspace.selectedClient.clientId}`}
          config={BOOKS_RECO_UI_CONFIG[workspace.activeBooksRecoKind === "sales_vs_gstr1" ? "sales_vs_gstr1" : "purchase_vs_2b"]}
          selectedClient={workspace.selectedClient}
          defaultDownloadDir={workspace.clientsResponse?.defaultDownloadDir ?? ""}
          onNavigateBack={() => navigation.navigateToRoute("dashboard", "back")}
          postStatus={postStatus}
          selectedPeriods={selectedPeriods}
          currentMaxMonth={currentMaxMonth}
          onPeriodRangeChange={onPeriodRangeChange}
          ensurePortalReady={portal.ensurePortalReady}
        />
      )
    ) : (
      <ReconciliationPage
        key={`${navigation.route}:${workspace.selectedClient.clientId}`}
        initialKind={navigation.route === "reco-1-3b" ? "gstr1_vs_3b" : "gstr3b_vs_2b"}
        selectedClient={workspace.selectedClient}
        defaultDownloadDir={workspace.clientsResponse?.defaultDownloadDir ?? ""}
        selectedPeriods={selectedPeriods}
        onNavigateBack={() => navigation.navigateToRoute("dashboard", "back")}
        ensurePortalReady={portal.ensurePortalReady}
        postStatus={postStatus}
      />
    )}</LazyFeatureBoundary>;
  }

  if (isDownloadsRoute(navigation.route) && workspace.selectedClient && downloadPwAvailable) {
    return (
      <OptionalModuleBoundary moduleName="Downloads">
        <Suspense fallback={<p>Loading Downloads...</p>}>
          <DownloadsPage
            executionState={downloadStateForClient(workspace.selectedClient.clientId)}
            selectedClient={workspace.selectedClient}
            defaultDownloadDir={workspace.clientsResponse?.defaultDownloadDir ?? ""}
            ensurePortalReady={async (signal) => {
              const status = await portal.ensurePortalReady(signal);
              postStatus("LOGIN_STATUS", status.message);
              return status;
            }}
            onConnected={workspace.handleDownloadsConnected}
            onStatusEvent={(category: "LOGIN_STATUS" | "CONSO_PROGRESS" | "DOWNLOAD_PROGRESS" | "FOLDER_OPEN" | "BROWSER_MODE" | "GENERAL_ERROR", message: string) => postStatus(category, message)}
            onHeadedManualActive={onHeadedManualActive}
            page={getDownloadsPage(navigation.route)}
            noticesAvailable={noticesAvailable}
            onNavigatePage={() => navigation.navigateToRoute(getDownloadsRoute(getDownloadsPage(navigation.route) === 1 ? 2 : 1), "forward")}
          />
        </Suspense>
      </OptionalModuleBoundary>
    );
  }

  if ((navigation.route === "notices" || navigation.route === "appeals" || navigation.route === "drc03" || navigation.route === "refund-status") && !modulesLoaded) {
    return <p>Loading optional modules...</p>;
  }

  if ((navigation.route === "notices" || navigation.route === "appeals" || navigation.route === "drc03" || navigation.route === "refund-status") && !noticesAvailable) {
    return <UnavailableNoticesRedirect navigation={navigation} workspace={workspace} postStatus={postStatus} />;
  }

  if (navigation.route === "notices" && workspace.selectedClient) {
    if (!upcomingEnabled && isScopedRemote()) return null;
    const client = workspace.selectedClient;
    const target = upcomingEnabled && workspace.upcomingNotice?.client_id === client.clientId ? workspace.upcomingNotice : null;
    return (
      <OptionalModuleBoundary moduleName="Notices">
        <Suspense fallback={<p>Loading Notices...</p>}>
          <NoticesModule
            selectedClient={client}
            defaultDownloadDir={workspace.clientsResponse?.defaultDownloadDir ?? ""}
            postStatus={postStatus}
            target={target}
            onBack={() => navigation.navigateToRoute("select-client", "back")}
          />
        </Suspense>
      </OptionalModuleBoundary>
    );
  }

  if (navigation.route === "appeals" && workspace.selectedClient) {
    return <OptionalModuleBoundary moduleName="Notices"><Suspense fallback={<p>Loading Appeals...</p>}><AppealsPage key="appeal" selectedClient={workspace.selectedClient} postStatus={postStatus} /></Suspense></OptionalModuleBoundary>;
  }

  if (navigation.route === "drc03" && workspace.selectedClient) {
    return <OptionalModuleBoundary moduleName="Notices"><Suspense fallback={<p>Loading DRC-03...</p>}><AppealsPage key="drc03" selectedClient={workspace.selectedClient} postStatus={postStatus} defaultType="drc03" /></Suspense></OptionalModuleBoundary>;
  }

  if (navigation.route === "refund-status" && workspace.selectedClient) {
    return <OptionalModuleBoundary moduleName="Notices"><Suspense fallback={<p>Loading Refund Status...</p>}><RefundStatusPage selectedClient={workspace.selectedClient} postStatus={postStatus} /></Suspense></OptionalModuleBoundary>;
  }

  // TODO: Wire a standalone All client schedules entrance with its own navigation.
  // Deferred no-client rendering is preserved below; use Client/All inside Schedules for now.
  // if (navigation.route === "automations") {
  //   return <LazyFeatureBoundary label="Automations" resetKey={navigation.route}><AutomationsPage selectedClient={workspace.selectedClient ?? undefined} /></LazyFeatureBoundary>;
  // }
  if (navigation.route === "automations" && workspace.selectedClient) {
    return <LazyFeatureBoundary label="Automations" resetKey={navigation.route}><AutomationsPage selectedClient={workspace.selectedClient} /></LazyFeatureBoundary>;
  }

  if (navigation.route === "income-tax" && workspace.selectedClient) {
    const selectedClient = workspace.selectedClient;
    return (
      <LazyFeatureBoundary label="Income Tax" resetKey={navigation.route}><IncomeTaxDashboardPage
        loginId={incomeTaxLogin.loginId || incomeTaxLoginId}
        assessmentYear={assessmentYear}
        postStatus={postStatus}
        onEnsureLogin={async () => {
          if (incomeTaxLogin.loginId) {
            return incomeTaxLogin.loginId;
          }
          workspace.updateSelectedClientConnectionLabel("Connecting...");
          const result = await incomeTaxLogin.login(selectedClient, "income_tax");
          workspace.updateSelectedClientConnectionLabel(
            result?.state === "logged_in" ? "Connected" : "Not connected",
          );
          return result?.loginId ?? "";
        }}
      /></LazyFeatureBoundary>
    );
  }

  if (navigation.route === "dashboard" && workspace.selectedClient) {
    return (
      <DashboardOverviewPage
        onOpenReco={workspace.navigateToReco}
        pushStatus={postStatus}
        onOpenConso={(key) => navigation.navigateToRoute(`conso-${key}` as "conso-gstr1" | "conso-gstr2b" | "conso-gstr3b", "forward")}
        onLaunchConso={(key: "gstr1" | "gstr2b" | "gstr3b", validate: boolean) => {
          void dashboardConso.launchConso(key, validate);
        }}
        ledgerSlot={ledgersAvailable ? (
          <OptionalModuleBoundary moduleName="Ledgers">
            <Suspense fallback={<p>Loading Ledgers...</p>}>
              <LedgerDashboardModule
                busy={dashboardLedgers.modalState.isBusy}
                onLaunch={(kind) => void dashboardLedgers.launchLedgerExport(kind)}
                onError={(message) => postStatus("GENERAL_ERROR", message)}
                onOpenDrc03={() => navigation.navigateToRoute("drc03", "forward")}
              />
            </Suspense>
          </OptionalModuleBoundary>
        ) : null}
        onOpenRefundWorkbook={() => {
          void Promise.resolve(dashboardRefund.openLaunchDialog()).catch((error) => {
            postStatus("GENERAL_ERROR", error instanceof Error ? error.message : "Refund workbook is unavailable.");
          });
        }}
        onOpenAppeals={() => navigation.navigateToRoute("appeals", "forward")}
        onOpenRefundStatus={() => navigation.navigateToRoute("refund-status", "forward")}
        onOpenNotices={() => navigation.navigateToRoute("notices", "forward")}
        onLaunchGstr9={() => navigation.navigateToRoute("annual-package", "forward")}
        noticesAvailable={noticesAvailable}
        consoBusy={
          dashboardConso.isBusy
          || dashboardPdfMerge.job?.status === "running"
          || dashboardPdfMerge.job?.status === "awaiting_input"
        }
        gstr1Vs3bBusy={dashboardGstr1Vs3bReco.modalState.isBusy}
        refundBusy={dashboardRefund.job?.status === "running"}
      />
    );
  }

  return (
    <div className={showUpcoming ? "tu-workspace" : undefined} style={showUpcoming ? undefined : { display: "contents" }}>
    <ClientSelectionPage
      clients={workspace.clientsResponse?.clients ?? []}
      noticeUnreadByClient={upcomingNotices.data ? new Map(upcomingNotices.data.client_status.map(
        ({ client_id, unread_count }) => [client_id, unread_count],
      )) : undefined}
      isLoading={workspace.isLoadingClients}
      loadError={workspace.clientLoadError}
      connectingClientKey={connectingClientKey}
      incomeTaxLoginKey={incomeTaxLogin.activeKey}
      incomeTaxMessage={incomeTaxLogin.message}
      pendingCredentialClient={workspace.pendingCredentialClient}
      onContinuePendingClient={workspace.handleContinuePendingClient}
      onOpenAddClient={() => workspace.setClientModalState({ mode: "create" })}
      onOpenManage={() => setClientDataOpen(true)}
      onEditClient={workspace.handleEditClient}
      onLoginClient={workspace.handleLoginClient}
      onIncomeTaxLogin={(client, kind) => void incomeTaxLogin.login(client, kind)}
      onOpenIncomeTaxClient={(client, startLogin) => {
        workspace.handleOpenIncomeTaxClient(client);
        if (startLogin) {
          void incomeTaxLogin.login(client, "income_tax").then((result) => {
            workspace.updateSelectedClientConnectionLabel(
              result?.state === "logged_in" ? "Connected" : "Not connected",
            );
          });
        }
      }}
      onRetryLoad={() => void workspace.loadClients()}
      onSelectClient={workspace.handleSelectClient}
      onExitFilingStatus={navigation.navigateBackFromFilingStatus}
      variant={navigation.route === "filing-status" ? "filing_status" : "default"}
    />
    {showUpcoming && <Upcoming privateEvents={upcomingNotices.data?.events} privatePending={!modulesLoaded || upcomingNotices.pending}
      onOpenNotice={workspace.handleOpenUpcomingNotice} />}
    {clientDataOpen ? <LazyFeatureBoundary label="Client Data" onClose={() => setClientDataOpen(false)}><ClientDataModal onClose={() => setClientDataOpen(false)} onImported={workspace.loadClients} /></LazyFeatureBoundary> : null}
    </div>
  );
}
