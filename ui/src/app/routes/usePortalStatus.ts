import { useCallback, useEffect, useRef, useState } from "react";
import { focusAppWindow } from "../../lib/native";
import { useAppStatus } from "../status/AppStatusContext";
import {
  closeCdpPortalLogin,
  continueManualPortalLogin,
  destroySession,
  focusSession,
  getPortalProfileRequirement,
  getPortalStatus,
  importCdpPortalLogin,
  retryAutoPortalLogin,
  startCdpPortalLogin,
  startPortalProfileSync,
  updatePasswordAndRetry,
} from "../../features/clients/api";
import type { PortalStatus } from "../../features/clients/records";
import { createPortalLoginWait, runPortalLoginStart } from "./portalLoginStart";
import { pollPortalProfileSync } from "./portalProfileSync";
import { createRecoverablePortalSession } from "./portalSessionFactory";
import { usePortalCdpAdoption } from "./usePortalCdpAdoption";
import {
  PORTAL_STATUS_POLL_MS,
  PORTAL_STATUS_POLL_WINDOW_MS,
  buildFallbackStatus,
  isBrowserClosedStatus,
  sleep,
  toConnectionLabel,
  type PortalWorkflowModalState,
  type UsePortalStatusArgs,
} from "./portalStatusState";

export function usePortalStatus({ selectedClient, defaultDownloadDir, onSessionUpdate: updateSession }: UsePortalStatusArgs) {
  const onSessionUpdate = useCallback((payload: Parameters<UsePortalStatusArgs["onSessionUpdate"]>[0]) =>
    updateSession(payload, selectedClient?.clientId), [selectedClient?.clientId, updateSession]);
  const [portalStatus, setPortalStatus] = useState<PortalStatus | null>(null);
  const [isPortalActionPending, setIsPortalActionPending] = useState(false);
  const [workflowModal, setWorkflowModal] = useState<PortalWorkflowModalState>({ kind: "none" });
  const { pushNotification } = useAppStatus();
  const dismissedSessionIdsRef = useRef<Set<string>>(new Set());
  const minimizedSessionIdRef = useRef<string | null>(null);
  const verifyingSessionIdRef = useRef<string | null>(null);
  const restoreWindowTitleRef = useRef<(() => void) | null>(null);
  const loginWaitRef = useRef<ReturnType<typeof createPortalLoginWait> | null>(null);

  const completeLoginWait = useCallback((sessionId: string, status: PortalStatus) => {
    const pending = loginWaitRef.current;
    if (pending?.sessionId === sessionId) pending.complete(status);
  }, []);

  const applyPortalStatus = useCallback((next: PortalStatus) => {
    const browserClosed = isBrowserClosedStatus(next);
    setPortalStatus(next);
    onSessionUpdate({
      sessionId: browserClosed ? null : next.sessionId,
      connectionLabel: toConnectionLabel(next),
    });
    if (browserClosed && next.sessionId) {
      void destroySession(next.sessionId).catch(() => undefined);
    }
    return browserClosed;
  }, [onSessionUpdate]);

  const ensureRecoverableSession = useCallback(async () => {
    return createRecoverablePortalSession({
      selectedClient,
      defaultDownloadDir,
      onSessionUpdate,
      dismissedSessionIds: dismissedSessionIdsRef.current,
    });
  }, [defaultDownloadDir, onSessionUpdate, selectedClient]);

  const checkProfileRequirementAfterLogin = useCallback(async (sessionId: string, verifiedStatus?: PortalStatus) => {
    const requirement = await getPortalProfileRequirement(sessionId);
    if (requirement.requirement === "ready") {
      setWorkflowModal({ kind: "none" });
      if (verifiedStatus) completeLoginWait(sessionId, verifiedStatus);
      return;
    }
    const pending = loginWaitRef.current;
    if (pending?.sessionId === sessionId && verifiedStatus) pending.profileStatus = verifiedStatus;
    void focusAppWindow("⚠ Client Profile — Fulminate").then((restore) => {
      restoreWindowTitleRef.current = restore;
    });
    setWorkflowModal({
      kind: "profile_confirm",
      sessionId,
      title: requirement.requirement === "incomplete" ? "Client Profile Incomplete" : "Client Profile Missing",
      message: requirement.message,
      requirement: requirement.requirement,
    });
  }, [completeLoginWait]);

  const pollPortalLogin = useCallback(async (sessionId: string) => {
    for (let index = 0; index < 240; index += 1) {
      if (dismissedSessionIdsRef.current.has(sessionId)) {
        const cancelled = buildFallbackStatus("Portal login cancelled.");
        setPortalStatus(cancelled);
        return cancelled;
      }
      const next = await getPortalStatus(sessionId, false);
      if (dismissedSessionIdsRef.current.has(sessionId)) {
        const cancelled = buildFallbackStatus("Portal login cancelled.");
        setPortalStatus(cancelled);
        return cancelled;
      }
      const browserClosed = applyPortalStatus(next);

      if (browserClosed) {
        setWorkflowModal({ kind: "none" });
        return next;
      }

      if (next.loggedIn || next.state === "logged_in") {
        setWorkflowModal({ kind: "none" });
        minimizedSessionIdRef.current = null;
        verifyingSessionIdRef.current = null;
        pushNotification("Logged in", { severity: "success", dismissAfterMs: 2000 });
        await focusSession(next.sessionId).catch(() => undefined);
        await checkProfileRequirementAfterLogin(next.sessionId, next);
        return next;
      }

      if (next.workflowState === "manual_required") {
        if (verifyingSessionIdRef.current === sessionId) {
          verifyingSessionIdRef.current = null;
          minimizedSessionIdRef.current = null;
          setWorkflowModal({ kind: "none" });
          pushNotification("Login was not detected. Complete it in the portal, then try again.", { severity: "error" });
          return next;
        }
        minimizedSessionIdRef.current = null;
        setWorkflowModal({
          kind: "login_waiting",
          sessionId,
          verification: "manual",
        });
        return next;
      }

      if (next.workflowState === "password_expired") {
        minimizedSessionIdRef.current = null;
        setWorkflowModal({
          kind: "password_expired", sessionId,
          clientId: next.clientId ?? "",
          title: "GST Password Expired",
          message: next.workflowMessage || next.message,
        });
        return next;
      }

      if (next.workflowState === "automation_rejected") {
        setWorkflowModal({
          kind: "automation_rejected",
          sessionId,
          title: "System Browser Login Required",
          message: next.workflowMessage || next.message || "GST rejected automated login. Use system browser login to continue.",
        });
        return next;
      }

      if (next.workflowState === "cdp_login_waiting") {
        minimizedSessionIdRef.current = null;
        setWorkflowModal({
          kind: "login_waiting",
          sessionId,
          verification: "cdp",
        });
        return next;
      }

      if (next.workflowState === "cdp_import_failed") {
        setWorkflowModal({
          kind: "automation_rejected",
          sessionId,
          title: "System Browser Login Failed",
          message: next.workflowMessage || next.message || "Could not import GST login from the system browser.",
        });
        return next;
      }

      if (next.workflowState === "error") {
        setWorkflowModal({ kind: "none" });
        return next;
      }

      if (next.workflowState === "wrong_password") {
        void focusAppWindow("⚠ Password Update Required — Fulminate").then((restore) => {
          restoreWindowTitleRef.current = restore;
        });
        setWorkflowModal({
          kind: "wrong_password",
          sessionId,
          clientId: next.clientId ?? "",
          title: "Invalid / Expired Password",
          message: "The saved password is incorrect. Please enter the updated password to continue.",
        });
        return next;
      }

      if (minimizedSessionIdRef.current !== sessionId) {
        setWorkflowModal({ kind: "login_connecting", sessionId });
      }
      await sleep(1000);
    }

    const timeout = buildFallbackStatus("Portal login timed out.");
    setPortalStatus(timeout);
    setWorkflowModal({ kind: "none" });
    return timeout;
  }, [applyPortalStatus, checkProfileRequirementAfterLogin]);

  const { startCdpAdoptionFlow, submitAdoptionCredentials } = usePortalCdpAdoption({
    workflowModal,
    setWorkflowModal,
    pollPortalLogin,
  });

  const refreshPortalStatus = useCallback(async (recover = false) => {
    if (!selectedClient || !defaultDownloadDir) {
      const next = buildFallbackStatus("Portal session is not ready.");
      setPortalStatus(next);
      return next;
    }

    let sessionId = selectedClient.sessionId;
    if (!sessionId && recover) {
      sessionId = await ensureRecoverableSession();
    }

    if (!sessionId) {
      const next = buildFallbackStatus("Portal session is not connected.");
      setPortalStatus(next);
      onSessionUpdate({
        sessionId: null,
        connectionLabel: "Not connected",
      });
      return next;
    }

    try {
      const next = await getPortalStatus(sessionId, false);
      applyPortalStatus(next);
      return next;
    } catch (error) {
      const message = error instanceof Error ? error.message : "Portal status refresh failed.";
      if (!recover && /session not found/i.test(message)) {
        const next = buildFallbackStatus("Portal session is not connected.");
        setPortalStatus(next);
        onSessionUpdate({
          sessionId: null,
          connectionLabel: "Not connected",
        });
        return next;
      }
      if (recover && error instanceof Error && /session not found/i.test(error.message)) {
        try {
          sessionId = await ensureRecoverableSession();
          const next = await getPortalStatus(sessionId, false);
          applyPortalStatus(next);
          return next;
        } catch (retryError) {
          const next = buildFallbackStatus(retryError instanceof Error ? retryError.message : "Portal status refresh failed.");
          setPortalStatus(next);
          onSessionUpdate({
            sessionId: null,
            connectionLabel: "Connection failed",
          });
          return next;
        }
      }
      const next = buildFallbackStatus(message);
      setPortalStatus(next);
      onSessionUpdate({
        sessionId: /session not found/i.test(error instanceof Error ? error.message : "") ? null : sessionId,
        connectionLabel: "Connection failed",
      });
      return next;
    }
  }, [applyPortalStatus, defaultDownloadDir, ensureRecoverableSession, onSessionUpdate, selectedClient]);

  const runPortalLoginWorkflow = useCallback(async (sessionId: string) => {
    return runPortalLoginStart({
      sessionId,
      setWorkflowModal,
      setPortalStatus,
      onSessionUpdate,
      pollPortalLogin,
    });
  }, [onSessionUpdate, pollPortalLogin]);

  useEffect(() => {
    if (!selectedClient?.sessionId) {
      setPortalStatus(selectedClient ? buildFallbackStatus("Portal session is not connected.") : null);
      return;
    }
    void refreshPortalStatus(false);
  }, [refreshPortalStatus, selectedClient]);

  useEffect(() => {
    if (!selectedClient?.sessionId) {
      return;
    }

    const startedAt = Date.now();
    const intervalId = window.setInterval(() => {
      if (Date.now() - startedAt >= PORTAL_STATUS_POLL_WINDOW_MS) {
        window.clearInterval(intervalId);
        return;
      }
      void refreshPortalStatus(false);
    }, PORTAL_STATUS_POLL_MS);
    return () => {
      window.clearInterval(intervalId);
    };
  }, [refreshPortalStatus, selectedClient?.sessionId]);

  const activatePortal = useCallback(async () => {
    if (!selectedClient || !defaultDownloadDir) {
      const next = buildFallbackStatus("Portal session is not ready.");
      setPortalStatus(next);
      return next;
    }

    setIsPortalActionPending(true);
    try {
      const existingSessionId = selectedClient.sessionId;
      let sessionIdForLogin = portalStatus?.state === "browser_closed" ? null : existingSessionId;
      const canFocusExistingSession =
        Boolean(existingSessionId)
        && (portalStatus?.state === "logged_in" || selectedClient.connectionLabel === "Connected");

      if (existingSessionId && canFocusExistingSession) {
        let focusFailed = false;
        try {
          await focusSession(existingSessionId);
        } catch {
          focusFailed = true;
        }
        const next = await refreshPortalStatus(false);
        if (next.loggedIn && next.sessionId) {
          await checkProfileRequirementAfterLogin(next.sessionId);
          return next;
        }
        if (isBrowserClosedStatus(next)) {
          sessionIdForLogin = null;
        } else if (!focusFailed) {
          return next;
        }
      }

      onSessionUpdate({ connectionLabel: "Connecting..." });
      const sessionId = sessionIdForLogin || await ensureRecoverableSession();
      return await runPortalLoginWorkflow(sessionId);
    } finally {
      setIsPortalActionPending(false);
    }
  }, [
    checkProfileRequirementAfterLogin,
    defaultDownloadDir,
    ensureRecoverableSession,
    onSessionUpdate,
    portalStatus?.state,
    refreshPortalStatus,
    runPortalLoginWorkflow,
    selectedClient,
  ]);

  const ensurePortalReady = useCallback(async (signal?: AbortSignal) => {
    if (!selectedClient || !defaultDownloadDir) {
      const next = buildFallbackStatus("Portal session is not ready.");
      setPortalStatus(next);
      return next;
    }

    setIsPortalActionPending(true);
    try {
      let sessionId = selectedClient.sessionId;
      if (!sessionId) {
        sessionId = await ensureRecoverableSession();
      }

      let current: PortalStatus;
      try {
        current = await getPortalStatus(sessionId, false);
      } catch (error) {
        const message = error instanceof Error ? error.message : "Portal status refresh failed.";
        if (!/session not found/i.test(message)) {
          throw error;
        }
        onSessionUpdate({ sessionId: null, connectionLabel: "Not connected" });
        sessionId = await ensureRecoverableSession();
        current = await getPortalStatus(sessionId, false);
      }
      const browserClosed = applyPortalStatus(current);
      if (current.loggedIn || current.state === "logged_in") {
        await focusSession(current.sessionId).catch(() => undefined);
        return current;
      }

      if (browserClosed) {
        sessionId = await ensureRecoverableSession();
      }

      if (signal?.aborted) return buildFallbackStatus("Portal login cancelled.");
      onSessionUpdate({ connectionLabel: "Connecting..." });
      if (!signal) return await runPortalLoginWorkflow(sessionId);

      const pending = createPortalLoginWait(sessionId);
      const cancel = () => pending.complete(buildFallbackStatus("Portal login cancelled."));
      loginWaitRef.current = pending;
      signal.addEventListener("abort", cancel, { once: true });
      try {
        const status = await runPortalLoginWorkflow(sessionId);
        if (
          pending.profileStatus
          || status.workflowState === "manual_required"
          || status.workflowState === "cdp_login_waiting"
        ) {
          return await pending.result;
        }
        return status;
      } finally {
        signal.removeEventListener("abort", cancel);
        if (loginWaitRef.current === pending) loginWaitRef.current = null;
      }
    } catch (error) {
      const next = buildFallbackStatus(error instanceof Error ? error.message : "Portal login failed.");
      setPortalStatus(next);
      onSessionUpdate({
        sessionId: null,
        connectionLabel: "Connection failed",
      });
      return next;
    } finally {
      setIsPortalActionPending(false);
    }
  }, [
    applyPortalStatus,
    defaultDownloadDir,
    ensureRecoverableSession,
    onSessionUpdate,
    runPortalLoginWorkflow,
    selectedClient,
  ]);

  const finishProfilePrompt = useCallback((sessionId: string) => {
    restoreWindowTitleRef.current?.();
    restoreWindowTitleRef.current = null;
    setWorkflowModal({ kind: "none" });
    const pending = loginWaitRef.current;
    if (pending?.sessionId === sessionId && pending.profileStatus) {
      pending.complete(pending.profileStatus);
    }
  }, []);

  const declineProfileSync = useCallback(() => {
    if (workflowModal.kind === "profile_confirm") finishProfilePrompt(workflowModal.sessionId);
  }, [finishProfilePrompt, workflowModal]);

  const dismissWorkflowModal = useCallback(() => {
    if ("sessionId" in workflowModal) {
      completeLoginWait(workflowModal.sessionId, buildFallbackStatus("Portal login cancelled."));
    }
    if (
      workflowModal.kind === "login_connecting"
      || workflowModal.kind === "login_waiting"
      || workflowModal.kind === "login_verifying"
      || workflowModal.kind === "manual_login"
      || workflowModal.kind === "automation_rejected"
      || workflowModal.kind === "cdp_adopt_credentials"
      || workflowModal.kind === "cdp_login"
    ) {
      dismissedSessionIdsRef.current.add(workflowModal.sessionId);
      void destroySession(workflowModal.sessionId).catch(() => undefined);
      onSessionUpdate({
        sessionId: null,
        connectionLabel: "Not connected",
      });
      setPortalStatus(buildFallbackStatus("Portal session is not connected."));
    }
    restoreWindowTitleRef.current?.();
    restoreWindowTitleRef.current = null;
    setWorkflowModal({ kind: "none" });
  }, [completeLoginWait, onSessionUpdate, workflowModal]);

  const confirmProfileSync = useCallback(async () => {
    if (workflowModal.kind !== "profile_confirm") {
      return;
    }
    const sessionId = workflowModal.sessionId;
    setWorkflowModal({
      kind: "profile_sync",
      sessionId,
      title: "Downloading Client Profile",
      message: "Preparing client profile sync...",
      warning: "",
    });
    try {
      await startPortalProfileSync(sessionId);
      await pollPortalProfileSync(sessionId, setWorkflowModal);
    } catch {
      pushNotification("Client profile sync failed. Continuing without profile sync.", { severity: "error" });
    } finally {
      finishProfilePrompt(sessionId);
    }
  }, [finishProfilePrompt, pushNotification, workflowModal]);

  const verifyPortalLogin = useCallback(async (sessionId: string, confirm: () => Promise<boolean>) => {
    try {
      if (await confirm()) {
        const status = await pollPortalLogin(sessionId);
        if (!status.loggedIn && status.state !== "logged_in") completeLoginWait(sessionId, status);
        return;
      }
      pushNotification("Login was not detected. Complete it in the portal, then try again.", { severity: "error" });
    } catch {
      pushNotification("Could not verify GST login. Try again.", { severity: "error" });
    }
    verifyingSessionIdRef.current = null;
    setWorkflowModal({ kind: "none" });
    completeLoginWait(sessionId, buildFallbackStatus("Could not verify GST login."));
  }, [completeLoginWait, pollPortalLogin, pushNotification]);

  const continueManualLoginFlow = useCallback(async () => {
    if (workflowModal.kind !== "login_waiting" || workflowModal.verification !== "manual") {
      return;
    }
    const sessionId = workflowModal.sessionId;
    if (verifyingSessionIdRef.current === sessionId) {
      return;
    }
    verifyingSessionIdRef.current = sessionId;
    setWorkflowModal({ kind: "login_verifying", sessionId });
    await verifyPortalLogin(sessionId, async () => {
      await continueManualPortalLogin(sessionId);
      return true;
    });
  }, [verifyPortalLogin, workflowModal]);

  const retryAutoLoginFlow = useCallback(async () => {
    if (workflowModal.kind !== "manual_login") {
      return;
    }
    const sessionId = workflowModal.sessionId;
    setWorkflowModal({
      kind: "login_connecting",
      sessionId,
    });
    await retryAutoPortalLogin(sessionId);
    await pollPortalLogin(sessionId);
  }, [pollPortalLogin, workflowModal]);

  const startCdpLoginFlow = useCallback(async () => {
    if (workflowModal.kind !== "automation_rejected") {
      return;
    }
    const sessionId = workflowModal.sessionId;
    setWorkflowModal({
      kind: "cdp_login",
      sessionId,
      title: "Opening System Browser",
      message: "Opening system Edge or Chrome for GST login...",
      canImport: false,
    });
    const result = await startCdpPortalLogin(sessionId);
    if (result.workflowState === "cdp_import_failed") {
      setWorkflowModal({
        kind: "automation_rejected",
        sessionId,
        title: "System Browser Login Failed",
        message: result.message || "Could not open system browser login.",
      });
      return;
    }
    setWorkflowModal({
      kind: "login_waiting",
      sessionId,
      verification: "cdp",
    });
  }, [workflowModal]);

  const importCdpLoginFlow = useCallback(async () => {
    if (workflowModal.kind !== "login_waiting" || workflowModal.verification !== "cdp") {
      return;
    }
    const sessionId = workflowModal.sessionId;
    if (verifyingSessionIdRef.current === sessionId) {
      return;
    }
    verifyingSessionIdRef.current = sessionId;
    setWorkflowModal({ kind: "login_verifying", sessionId });
    await verifyPortalLogin(sessionId, async () => {
      const result = await importCdpPortalLogin(sessionId, false);
      return result.workflowState === "cdp_session_imported";
    });
  }, [verifyPortalLogin, workflowModal]);

  const closeCdpBrowserFlow = useCallback(async () => {
    if (workflowModal.kind !== "cdp_close_choice") {
      return;
    }
    await closeCdpPortalLogin(workflowModal.sessionId);
    setWorkflowModal({ kind: "none" });
  }, [workflowModal]);

  const keepCdpBrowserFlow = useCallback(() => {
    setWorkflowModal({ kind: "none" });
  }, []);

  const cancelManualLoginFlow = useCallback(() => {
    if ("sessionId" in workflowModal) {
      completeLoginWait(workflowModal.sessionId, buildFallbackStatus("Portal login cancelled."));
    }
    setWorkflowModal({ kind: "none" });
  }, [completeLoginWait, workflowModal]);

  const minimizePortalLogin = useCallback(() => {
    if (workflowModal.kind !== "login_connecting") {
      return;
    }
    minimizedSessionIdRef.current = workflowModal.sessionId;
    setWorkflowModal({ kind: "none" });
  }, [workflowModal]);

  const submitWrongPasswordRetry = useCallback(async (newPassword: string) => {
    if (workflowModal.kind !== "wrong_password") {
      return;
    }
    const { sessionId, clientId } = workflowModal;
    restoreWindowTitleRef.current?.();
    restoreWindowTitleRef.current = null;
    await updatePasswordAndRetry(sessionId, clientId, newPassword);
    setWorkflowModal({ kind: "login_connecting", sessionId });
    await pollPortalLogin(sessionId);
  }, [pollPortalLogin, workflowModal]);

  const openPasswordExpiredEditor = useCallback(() => {
    if (workflowModal.kind !== "password_expired") return;
    if (workflowModal.clientId && workflowModal.clientId === selectedClient?.clientId
        && workflowModal.sessionId === selectedClient.sessionId) {
      setWorkflowModal({ ...workflowModal, kind: "password_expired_edit" });
      return;
    }
    if (workflowModal.sessionId === selectedClient?.sessionId) onSessionUpdate({ sessionId: null, connectionLabel: "Not connected" });
    setWorkflowModal({ kind: "none" });
    pushNotification("Reconnect from the saved client to update the GST password.", { severity: "error" });
  }, [onSessionUpdate, pushNotification, selectedClient, workflowModal]);

  return {
    activatePortal,
    cancelManualLoginFlow,
    closeCdpBrowserFlow,
    confirmProfileSync,
    continueManualLoginFlow,
    dismissWorkflowModal,
    declineProfileSync,
    importCdpLoginFlow,
    isPortalActionPending,
    minimizePortalLogin,
    openPasswordExpiredEditor,
    ensurePortalReady,
    keepCdpBrowserFlow,
    portalStatus,
    refreshPortalStatus,
    retryAutoLoginFlow,
    startCdpLoginFlow,
    startCdpAdoptionFlow,
    submitAdoptionCredentials,
    submitWrongPasswordRetry,
    workflowModal,
  };
}
