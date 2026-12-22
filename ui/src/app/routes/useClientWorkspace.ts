import { useCallback, useEffect, useState } from "react";
import {
  fetchClients,
} from "../../features/clients/api";
import type {
  ClientRecord,
  ClientsResponse,
  SelectedClient,
} from "../../features/clients/records";
import type { RecoKind } from "../../features/reconciliation/records";
import type { ClientModalState, MotionDirection, RouteKey } from "./routeState";
import { rememberClientSession, withRememberedClientSession } from "./clientSessionMemory";
import { useClientCredentialActions } from "./useClientCredentialActions";
import { useRecoNavigation } from "./useRecoNavigation";
import { isScopedRemote } from "../../api/runtimeMode";
import type { UpcomingNoticeTarget } from "../../features/clients/upcomingApi";
import { appQueryClient } from "../query/queryClient";

type UseClientWorkspaceOptions = {
  navigateToRoute: (route: RouteKey, direction?: MotionDirection) => void;
};

export function useClientWorkspace({ navigateToRoute }: UseClientWorkspaceOptions) {
  const [clientsResponse, setClientsResponse] = useState<ClientsResponse | null>(null);
  const [isLoadingClients, setIsLoadingClients] = useState(true);
  const [clientLoadError, setClientLoadError] = useState("");
  const [selectedClient, setSelectedClient] = useState<SelectedClient | null>(null);
  const [upcomingNotice, setUpcomingNotice] = useState<UpcomingNoticeTarget | null>(null);
  const [pendingCredentialClient, setPendingCredentialClient] = useState<ClientRecord | null>(null);
  const [clientModalState, setClientModalState] = useState<ClientModalState>(null);
  const [activeLoginClientKey, setActiveLoginClientKey] = useState<string | null>(null);
  const [toastMessage, setToastMessage] = useState("");
  const [wrongPasswordPendingClient, setWrongPasswordPendingClient] = useState<ClientRecord | null>(null);
  const [wrongPasswordIsNewClient, setWrongPasswordIsNewClient] = useState(false);
  const { activeBooksRecoKind, navigateToReco } = useRecoNavigation(navigateToRoute);

  const loadClients = useCallback(async () => {
    setIsLoadingClients(true);
    setClientLoadError("");
    try {
      const response = await fetchClients();
      setClientsResponse(response);
    } catch (loadError) {
      const message = loadError instanceof Error ? loadError.message : "Failed to load clients.";
      setClientLoadError(message);
    } finally {
      setIsLoadingClients(false);
    }
  }, []);

  useEffect(() => {
    void loadClients();
  }, [loadClients]);

  useEffect(() => {
    if (!clientsResponse) {
      return;
    }
    setSelectedClient((current) => {
      if (!current) {
        return current;
      }
      const matchingClient = clientsResponse.clients.find((client) => client.clientId === current.clientId);
      if (!matchingClient) {
        return null;
      }
      return {
        ...matchingClient,
        sessionId: current.sessionId,
        connectionLabel: current.connectionLabel,
      };
    });
  }, [clientsResponse]);

  useEffect(() => {
    if (!toastMessage) {
      return;
    }
    const timeout = window.setTimeout(() => setToastMessage(""), 4000);
    return () => window.clearTimeout(timeout);
  }, [toastMessage]);

  const handleSelectClient = useCallback((client: ClientRecord) => {
    if (!client.hasPassword && !isScopedRemote()) {
      setPendingCredentialClient(client);
      return;
    }
    setPendingCredentialClient(null);
    setSelectedClient(withRememberedClientSession(client));
    navigateToRoute("dashboard", "forward");
  }, [navigateToRoute]);

  const handleAssistantSelectClient = useCallback((clientId: string) => {
    const client = clientsResponse?.clients.find((item) => item.clientId === clientId);
    if (!client) {
      return false;
    }
    setSelectedClient(withRememberedClientSession(client));
    navigateToRoute("dashboard", "forward");
    return true;
  }, [clientsResponse?.clients, navigateToRoute]);

  const handleOpenUpcomingNotice = useCallback((target: UpcomingNoticeTarget) => {
    const client = clientsResponse?.clients.find((item) => item.clientId === target.client_id);
    if (!client) {
      setToastMessage("This client is unavailable. Refresh the client list and try again.");
      return false;
    }
    appQueryClient.removeQueries({ queryKey: ["notices", "list", client.clientId] });
    setPendingCredentialClient(null);
    setSelectedClient(withRememberedClientSession(client));
    setUpcomingNotice(target);
    navigateToRoute("notices", "forward");
    return true;
  }, [clientsResponse?.clients, navigateToRoute]);

  const handleOpenIncomeTaxClient = useCallback((client: ClientRecord) => {
    setPendingCredentialClient(null);
    setSelectedClient({
      ...client,
      sessionId: null,
      connectionLabel: "Not connected",
    });
    navigateToRoute("income-tax", "forward");
  }, [navigateToRoute]);

  const handleContinuePendingClient = useCallback(() => {
    if (!pendingCredentialClient) {
      return;
    }
    setClientModalState({ mode: "edit", client: pendingCredentialClient });
    setPendingCredentialClient(null);
  }, [pendingCredentialClient]);

  const handleEditClient = useCallback((client: ClientRecord) => {
    setPendingCredentialClient(null);
    setClientModalState({ mode: "edit", client });
  }, []);

  const prepareClientForPortal = useCallback((client: ClientRecord) => {
    if (!client.hasPassword) {
      if (isScopedRemote()) setToastMessage("Manage saved GST credentials in the desktop app."); else handleEditClient(client);
      return false;
    }
    setPendingCredentialClient(null);
    setSelectedClient(withRememberedClientSession(client));
    return true;
  }, [handleEditClient]);

  const { handleAddClientLogin, handleSaveNewClient, handleSaveClientEdit, handlePasswordExpiredSave, handleLoginClientEdit } =
    useClientCredentialActions({
      clientsResponse, loadClients, navigateToRoute, setSelectedClient, setPendingCredentialClient,
      setClientModalState, setActiveLoginClientKey,
      setWrongPasswordPendingClient, setWrongPasswordIsNewClient,
    });

  const handleLoginClient = useCallback((client: ClientRecord) => {
    const downloadDir = clientsResponse?.defaultDownloadDir;
    if (!downloadDir) {
      setToastMessage("Client metadata is not ready yet. Please wait for the list to load and try again.");
      return;
    }
    if (!client.hasPassword) {
      if (isScopedRemote()) setToastMessage("Manage saved GST credentials in the desktop app."); else handleEditClient(client);
      return;
    }

    const clientKey = `${client.username}-${client.gstin}`;
    setActiveLoginClientKey(clientKey);
    setPendingCredentialClient(null);
    const remembered = withRememberedClientSession(client);
    setSelectedClient({
      ...client,
      sessionId: remembered.sessionId,
      connectionLabel: remembered.sessionId ? remembered.connectionLabel : "Connecting...",
    });
    navigateToRoute("dashboard", "forward");
  }, [clientsResponse?.defaultDownloadDir, handleEditClient, navigateToRoute]);

  const clearActiveLoginClientKey = useCallback((clientKey?: string | null) => {
    setActiveLoginClientKey((current) => {
      if (!clientKey || current === clientKey) {
        return null;
      }
      return current;
    });
  }, []);

  const handleDownloadsConnected = useCallback((payload: { clientId: string; sessionId: string; gstin: string; gstinFolder: string }) => {
    setSelectedClient((current) => {
      if (current?.clientId !== payload.clientId) {
        return current;
      }
      return { ...current, sessionId: payload.sessionId, gstin: payload.gstin || current.gstin, gstinFolder: payload.gstinFolder || current.gstinFolder, connectionLabel: "Connected" };
    });
    rememberClientSession(payload.clientId, payload.sessionId, "Connected");
    void loadClients().catch(() => undefined);
  }, [loadClients]);

  const updateSelectedClientSession = useCallback((payload: { sessionId?: string | null; connectionLabel?: string; gstin?: string; gstinFolder?: string }, expectedClientId?: string) => {
    setSelectedClient((current) => {
      if (!current || current.clientId !== expectedClientId) {
        return current;
      }
      const next = { ...current, sessionId: payload.sessionId !== undefined ? payload.sessionId : current.sessionId, connectionLabel: payload.connectionLabel ?? current.connectionLabel, gstin: payload.gstin || current.gstin, gstinFolder: payload.gstinFolder || current.gstinFolder };
      if (
        next.sessionId === current.sessionId
        && next.connectionLabel === current.connectionLabel
        && next.gstin === current.gstin
        && next.gstinFolder === current.gstinFolder
      ) {
        return current;
      }
      rememberClientSession(next.clientId, next.sessionId, next.connectionLabel);
      return next;
    });
  }, []);

  const updateSelectedClientConnectionLabel = useCallback((connectionLabel: string) => {
    setSelectedClient((current) => {
      if (!current || current.connectionLabel === connectionLabel) {
        return current;
      }
      return { ...current, connectionLabel };
    });
  }, []);

  const clearSelectedClient = useCallback(() => {
    setSelectedClient(null);
    setUpcomingNotice(null);
  }, []);
  const clearUpcomingNotice = useCallback(() => setUpcomingNotice(null), []);

  return {
    clientsResponse,
    isLoadingClients,
    clientLoadError,
    selectedClient,
    upcomingNotice,
    clearUpcomingNotice,
    pendingCredentialClient,
    clientModalState,
    activeLoginClientKey,
    activeBooksRecoKind,
    toastMessage,
    wrongPasswordPendingClient,
    wrongPasswordIsNewClient,
    clearActiveLoginClientKey,
    setClientModalState,
    setToastMessage,
    setWrongPasswordPendingClient,
    setWrongPasswordIsNewClient,
    loadClients,
    handleSelectClient,
    handleAssistantSelectClient,
    handleOpenUpcomingNotice,
    handleContinuePendingClient,
    handleEditClient,
    handleAddClientLogin,
    handleSaveNewClient,
    handleSaveClientEdit,
    handlePasswordExpiredSave,
    handleLoginClientEdit,
    handleLoginClient,
    prepareClientForPortal,
    handleOpenIncomeTaxClient,
    handleDownloadsConnected,
    updateSelectedClientSession,
    updateSelectedClientConnectionLabel,
    clearSelectedClient,
    navigateToReco,
  };
}
