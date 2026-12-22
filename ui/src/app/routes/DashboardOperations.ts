import { useRef, useState } from "react";
import type { BrowserMode, GlobalSettings } from "../settings/records";
import { useAppStatus } from "../status/AppStatusContext";
import { useDashboardConso } from "../../features/overview/useDashboardConso";
import { useDashboardGstr1Vs3bReco } from "../../features/overview/useDashboardGstr1Vs3bReco";
import { useDashboardLedgerExport } from "../../features/overview/useDashboardLedgerExport";
import { useDashboardPdfMerge } from "../../features/overview/useDashboardPdfMerge";
import { useDashboardRefund } from "../../features/overview/useDashboardRefund";

type DashboardOperationsArgs = {
  workspace: any;
  portal: any;
  fromMonth: string;
  toMonth: string;
  ledgersAvailable: boolean;
};

function disabledLedgerOperations() {
  const unavailable = async () => { throw new Error("Ledgers module is not installed."); };
  return {
    missingState: null,
    modalState: { isBusy: false, results: [], currentLabel: "", currentMessage: "", completedJobs: 0, totalJobs: 0, stoppedEarly: false },
    launchLedgerExport: unavailable,
    handleMissingAction: unavailable,
    handleImportedReturns: unavailable,
    closeSummary: () => undefined,
  };
}

export function DashboardOperations({
  workspace,
  portal,
  fromMonth,
  toMonth,
  ledgersAvailable,
}: DashboardOperationsArgs) {
  const { latestEvent, pushNotification, pushStatus, backgroundDownloadCount } = useAppStatus();
  const [settingsOpen, setSettingsOpen] = useState(false);
  const [globalSettings, setGlobalSettings] = useState<GlobalSettings | null>(null);
  const [isLoadingSettings, setIsLoadingSettings] = useState(false);
  const [settingsLoadError, setSettingsLoadError] = useState("");
  const [isCommandPaletteOpen, setIsCommandPaletteOpen] = useState(false);
  const pendingPortalActivationKeyRef = useRef<string | null>(null);
  const [browserMode, setBrowserMode] = useState<BrowserMode>("headed_automated");
  const [switchModeModalOpen, setSwitchModeModalOpen] = useState(false);
  const [switchModeTarget, setSwitchModeTarget] = useState<BrowserMode>("headed_automated");
  const [isSwitchingMode, setIsSwitchingMode] = useState(false);
  const [searchTpOpen, setSearchTpOpen] = useState(false);
  const postStatus = (
    category: "LOGIN_STATUS" | "CONSO_PROGRESS" | "DOWNLOAD_PROGRESS" | "FOLDER_OPEN" | "BROWSER_MODE" | "GENERAL_ERROR",
    message: string,
  ) => pushStatus({ category, message });
  const commonArgs = {
    selectedClient: workspace.selectedClient,
    defaultDownloadDir: workspace.clientsResponse?.defaultDownloadDir ?? "",
    fromMonth,
    toMonth,
    pushStatus: postStatus,
  };
  const dashboardConso = useDashboardConso({
    ...commonArgs,
    ensurePortalReady: portal.ensurePortalReady,
  });
  const dashboardLedgers = ledgersAvailable ? useDashboardLedgerExport(commonArgs) : disabledLedgerOperations();
  const dashboardPdfMerge = useDashboardPdfMerge({
    ...commonArgs,
    ensurePortalReady: portal.ensurePortalReady,
  });
  const dashboardGstr1Vs3bReco = useDashboardGstr1Vs3bReco({
    ...commonArgs,
    ensurePortalReady: async () => {
      const status = await portal.ensurePortalReady();
      postStatus("LOGIN_STATUS", status.message);
      return status;
    },
  });
  const dashboardRefund = useDashboardRefund(commonArgs);

  return {
    fromMonth,
    toMonth,
    latestEvent,
    backgroundDownloadCount,
    settingsOpen,
    setSettingsOpen,
    globalSettings,
    setGlobalSettings,
    isLoadingSettings,
    setIsLoadingSettings,
    settingsLoadError,
    setSettingsLoadError,
    isCommandPaletteOpen,
    setIsCommandPaletteOpen,
    pendingPortalActivationKeyRef,
    browserMode,
    setBrowserMode,
    switchModeModalOpen,
    setSwitchModeModalOpen,
    switchModeTarget,
    setSwitchModeTarget,
    isSwitchingMode,
    setIsSwitchingMode,
    searchTpOpen,
    setSearchTpOpen,
    postStatus,
    pushNotification,
    dashboardConso,
    dashboardLedgers,
    dashboardPdfMerge,
    dashboardGstr1Vs3bReco,
    dashboardRefund,
  };
}
