import { useEffect } from "react";
import { requestJson } from "../../api/client";
import { publishActivityNotification } from "../activity/activityApi";
import type { WorkspaceCommand } from "../commands/commandTypes";
import { formatMonthDisplay } from "../../shared/hooks/useDateFilter";
import { fetchBrowserMode, fetchGlobalSettings, switchBrowserMode } from "../settings/api";
import { useTheme } from "../theme/ThemeProvider";

async function notifyPortalLoginFailure(
  message: string,
  pushNotification: (message: string, options: { severity: "error"; destination?: "activity_notifications" }) => void,
) {
  const safeMessage = message.trim() || "GST portal login could not be completed. Please try again later.";
  try {
    const notification = await publishActivityNotification({
      title: "GST portal login",
      message: safeMessage,
      severity: "error",
      eventType: "gst_portal_login_failed",
    });
    pushNotification(notification.message, { severity: "error", destination: "activity_notifications" });
  } catch {
    pushNotification(safeMessage, { severity: "error" });
  }
}

export function useWorkspaceRuntime({ workspace, portal, operations }: {
  workspace: any;
  portal: any;
  operations: any;
}) {
  const { applyAccent, applyPreference } = useTheme();
  const {
    fromMonth, toMonth,
    pendingPortalActivationKeyRef, postStatus, pushNotification, setBrowserMode, setGlobalSettings,
    setIsLoadingSettings, setSettingsLoadError, setSettingsOpen, setIsCommandPaletteOpen,
    switchModeTarget, setIsSwitchingMode, setSwitchModeModalOpen, dashboardConso,
    dashboardLedgers, dashboardGstr1Vs3bReco, dashboardRefund,
  } = operations;

  useEffect(() => {
    if (!workspace.activeLoginClientKey || !workspace.selectedClient) return;
    const clientKey = `${workspace.selectedClient.username}-${workspace.selectedClient.gstin}`;
    if (clientKey !== workspace.activeLoginClientKey || pendingPortalActivationKeyRef.current === clientKey) return;
    pendingPortalActivationKeyRef.current = clientKey;
    let cancelled = false;
    void portal.activatePortal()
      .then(async (status: any) => {
        if (cancelled) return;
        if (status.workflowState === "error") {
          await notifyPortalLoginFailure(
            String(status.workflowMessage || ""),
            pushNotification,
          );
          return;
        }
        postStatus("LOGIN_STATUS", status.message);
      })
      .catch(() => {
        if (!cancelled) {
          void notifyPortalLoginFailure(
            "GST portal login could not be completed. Please try again later.",
            pushNotification,
          );
        }
      })
      .finally(() => {
        if (!cancelled) {
          pendingPortalActivationKeyRef.current = null;
          workspace.clearActiveLoginClientKey(clientKey);
        }
      });
    return () => {
      cancelled = true;
    };
  }, [
    pendingPortalActivationKeyRef, portal.activatePortal, postStatus, workspace.activeLoginClientKey,
    workspace.clearActiveLoginClientKey, workspace.selectedClient,
  ]);

  const loadGlobalSettings = async () => {
    setIsLoadingSettings(true);
    setSettingsLoadError("");
    try {
      const nextSettings = await fetchGlobalSettings();
      applyPreference(nextSettings.themeMode);
      applyAccent(nextSettings.themeAccent);
      document.documentElement.dataset.smootherTransitions = String(nextSettings.smootherTransitions);
      document.documentElement.dataset.respectSystemMotion = String(nextSettings.respectSystemMotion);
      setGlobalSettings(nextSettings);
    } catch (error) {
      setSettingsLoadError(error instanceof Error ? error.message : "Failed to load settings.");
    } finally {
      setIsLoadingSettings(false);
    }
  };

  useEffect(() => {
    void loadGlobalSettings();
  }, []);

  useEffect(() => {
    let cancelled = false;
    const poll = async () => {
      try {
        const { mode } = await fetchBrowserMode();
        if (!cancelled) {
          setBrowserMode((previous: string) => {
            if (previous !== mode) {
              postStatus("BROWSER_MODE", mode === "headed_automated" ? "Switched to Automated Browser." : "Switched to Manual Browser.");
            }
            return mode;
          });
        }
      } catch {
        // Sidecar startup/restart is transient.
      }
    };
    void poll();
    const id = window.setInterval(() => void poll(), 5000);
    return () => {
      cancelled = true;
      window.clearInterval(id);
    };
  }, [postStatus, setBrowserMode]);

  const handleSwitchModeConfirm = async () => {
    setIsSwitchingMode(true);
    try {
      const newMode = await switchBrowserMode(switchModeTarget);
      setBrowserMode(newMode);
      postStatus("BROWSER_MODE", newMode === "headed_automated" ? "Switched to Automated Browser." : "Switched to Manual Browser.");
      setSwitchModeModalOpen(false);
    } catch (error) {
      postStatus("GENERAL_ERROR", error instanceof Error ? error.message : "Browser mode switch failed.");
    } finally {
      setIsSwitchingMode(false);
    }
  };

  const openSettings = () => {
    setSettingsOpen(true);
    void loadGlobalSettings();
  };

  const showFiledReturnStatus = async (returnName: "GSTR-1" | "GSTR-3B") => {
    const title = `${returnName} for ${formatMonthDisplay(fromMonth)} is already filed.`;
    const detail = "Dont kid.";
    const message = `${title}\n${detail}`;
    postStatus("LOGIN_STATUS", message);
    try {
      const notification = await publishActivityNotification({
        title,
        message: detail,
        severity: "success",
        eventType: `${returnName.toLowerCase().replace(/[^a-z0-9]/g, "")}_filed`,
      });
      pushNotification(message, { severity: notification.severity, destination: "activity_notifications" });
    } catch {
      pushNotification(message, { severity: "success" });
    }
  };

  const executeCommand = async (command: WorkspaceCommand) => {
    setIsCommandPaletteOpen(false);
    try {
      if (command.mode === "navigate") {
        const portalStatus = await portal.ensurePortalReady();
        if (portalStatus.state !== "logged_in" || !portalStatus.sessionId) {
          throw new Error(portalStatus.message || "Portal login is required before navigation.");
        }
        postStatus("LOGIN_STATUS", `Navigating to ${command.label}...`);
        const response = await requestJson<{ success: boolean; message: string; page_id: string }>("/api/navigate", {
          method: "POST",
          body: JSON.stringify({ session_id: portalStatus.sessionId, page_id: command.pageId }),
        });
        postStatus(response.success ? "LOGIN_STATUS" : "GENERAL_ERROR", response.message || `Navigation finished for ${command.label}.`);
      } else if (command.action === "file_gstr1_nil") {
        if (fromMonth !== toMonth) {
          throw new Error("Select exactly one return period before filing nil GSTR-1.");
        }
        if (!window.confirm(`Prepare NIL GSTR 1 for ${formatMonthDisplay(fromMonth)}, until before EVC?`)) {
          postStatus("LOGIN_STATUS", "Nil GSTR-1 preparation cancelled.");
          return;
        }
        const portalStatus = await portal.ensurePortalReady();
        if (portalStatus.state !== "logged_in" || !portalStatus.sessionId) {
          throw new Error(portalStatus.message || "Portal login is required before filing nil GSTR-1.");
        }
        const [year, month] = String(fromMonth).split("-");
        if (!year || !month) throw new Error("The selected return period is invalid.");
        postStatus("LOGIN_STATUS", "Preparing nil GSTR-1 and checking portal records...");
        const result = await requestJson<{ state: string; message: string; evc_ready: boolean }>("/gstr1-nil/prepare", {
          method: "POST",
          body: JSON.stringify({
            session_id: portalStatus.sessionId,
            period_token: `${month}${year}`,
            confirm_declaration: true,
            resume_prepared_nil: true,
          }),
        });
        if (result.state === "ready_for_manual_evc" && result.evc_ready) {
          postStatus("LOGIN_STATUS", "Nil GSTR-1 is ready. Click File With EVC manually in the portal.");
        } else if (result.state === "filed") {
          await showFiledReturnStatus("GSTR-1");
        } else if (result.state === "signatory_selection_required") {
          postStatus("GENERAL_ERROR", "Select the authorised signatory manually. File With EVC was not clicked.");
        } else {
          throw new Error(result.message || "Nil GSTR-1 could not be prepared safely.");
        }
      } else if (command.action === "file_gstr3b_nil") {
        if (fromMonth !== toMonth) {
          throw new Error("Select exactly one return period before filing nil GSTR-3B.");
        }
        if (!window.confirm(`Prepare NIL GSTR 3B for ${formatMonthDisplay(fromMonth)}, until before EVC?`)) {
          postStatus("LOGIN_STATUS", "Nil GSTR-3B preparation cancelled.");
          return;
        }
        const portalStatus = await portal.ensurePortalReady();
        if (portalStatus.state !== "logged_in" || !portalStatus.sessionId) {
          throw new Error(portalStatus.message || "Portal login is required before filing nil GSTR-3B.");
        }
        const [year, month] = String(fromMonth).split("-");
        if (!year || !month) throw new Error("The selected return period is invalid.");
        postStatus("LOGIN_STATUS", "Preparing nil GSTR-3B and checking the portal...");
        const result = await requestJson<{ state: string; message: string; evc_ready: boolean }>("/gstr3b-nil/prepare", {
          method: "POST",
          body: JSON.stringify({
            session_id: portalStatus.sessionId,
            period_token: `${month}${year}`,
            confirm_declaration: true,
            resume_prepared_nil: true,
          }),
        });
        if (result.state === "ready_for_manual_evc" && result.evc_ready) {
          postStatus("LOGIN_STATUS", "Nil GSTR-3B is ready. Click File GSTR-3B with EVC manually in the portal.");
        } else if (result.state === "filed") {
          await showFiledReturnStatus("GSTR-3B");
        } else if (result.state === "signatory_selection_required") {
          postStatus("GENERAL_ERROR", "Select the authorised signatory manually. File GSTR-3B with EVC was not clicked.");
        } else {
          throw new Error(result.message || "Nil GSTR-3B could not be prepared safely.");
        }
      } else if (command.action === "conso") {
        await dashboardConso.launchConso(command.consoKey, true);
      } else if (command.action === "reco") {
        workspace.navigateToReco(command.recoKind);
      } else if (command.action === "ledger") {
        await dashboardLedgers.launchLedgerExport(command.ledgerKind);
      } else if (command.action === "refund") {
        dashboardRefund.openLaunchDialog();
      } else {
        postStatus("GENERAL_ERROR", command.message);
      }
    } catch (error) {
      postStatus("GENERAL_ERROR", error instanceof Error ? error.message : "Command failed.");
    }
  };

  return { loadGlobalSettings, openSettings, executeCommand, handleSwitchModeConfirm };
}
