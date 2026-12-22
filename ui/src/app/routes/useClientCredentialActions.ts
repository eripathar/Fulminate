import { useCallback, type Dispatch, type SetStateAction } from "react";
import {
  createSession, createSessionFromClient, destroySession, loginSession, saveClient, updateClient,
} from "../../features/clients/api";
import type {
  ClientRecord, ClientsResponse, EditClientFormValues, NewClientFormValues, SelectedClient,
} from "../../features/clients/records";
import { forgetClientSession, rememberClientSession } from "./clientSessionMemory";
import type { ClientModalState, MotionDirection, RouteKey } from "./routeState";

type Options = {
  clientsResponse: ClientsResponse | null;
  loadClients: () => Promise<void>;
  navigateToRoute: (route: RouteKey, direction?: MotionDirection) => void;
  setSelectedClient: Dispatch<SetStateAction<SelectedClient | null>>;
  setPendingCredentialClient: Dispatch<SetStateAction<ClientRecord | null>>;
  setClientModalState: Dispatch<SetStateAction<ClientModalState>>;
  setActiveLoginClientKey: Dispatch<SetStateAction<string | null>>;
  setWrongPasswordPendingClient: Dispatch<SetStateAction<ClientRecord | null>>;
  setWrongPasswordIsNewClient: Dispatch<SetStateAction<boolean>>;
};

export function useClientCredentialActions(options: Options) {
  const {
    clientsResponse, loadClients, navigateToRoute, setSelectedClient, setPendingCredentialClient,
    setClientModalState, setActiveLoginClientKey,
    setWrongPasswordPendingClient, setWrongPasswordIsNewClient,
  } = options;

  const resetEditor = useCallback(() => {
    setPendingCredentialClient(null);
    setClientModalState(null);
  }, [setClientModalState, setPendingCredentialClient]);

  const handleAddClientLogin = useCallback(async (values: NewClientFormValues) => {
    const downloadDir = clientsResponse?.defaultDownloadDir;
    if (!downloadDir) throw new Error("Client metadata is not ready yet. Please wait and try again.");
    const session = await createSession({
      username: values.username, password: values.password, downloadDir, gstin: values.gstin,
    });
    try {
      await loginSession(session.sessionId);
      const saved = await saveClient(values);
      await loadClients().catch(() => undefined);
      setSelectedClient({ ...saved.client, sessionId: session.sessionId, connectionLabel: "Connected" });
      rememberClientSession(saved.client.clientId, session.sessionId, "Connected");
      resetEditor();
      setWrongPasswordPendingClient(null);
      setWrongPasswordIsNewClient(false);
      setActiveLoginClientKey(`${saved.client.username}-${saved.client.gstin}`);
      navigateToRoute("dashboard", "forward");
    } catch (error) {
      await destroySession(session.sessionId).catch(() => undefined);
      if (error instanceof Error && (error as any).workflowState === "wrong_password") {
        setWrongPasswordPendingClient({
          clientId: "", recordVersion: 1, username: values.username, gstUsername: values.username,
          gstin: values.gstin, name: values.name, mobile: "", email: "", displayName: values.name || values.username,
          hasPassword: true, itLogin: values.itLogin,
          hasIncomeTaxCredentials: Boolean(values.itLogin.trim() && values.itPassword), itTdsLogin: values.itTdsLogin,
          hasTdsCredentials: Boolean(values.itTdsLogin.trim() && values.itTdsPassword),
          gstinFolder: "", availableFys: [], segments: values.segments, logins: [],
        });
        setWrongPasswordIsNewClient(true);
        resetEditor();
        return;
      }
      throw error;
    }
  }, [clientsResponse, loadClients, navigateToRoute, resetEditor, setActiveLoginClientKey, setSelectedClient, setWrongPasswordIsNewClient, setWrongPasswordPendingClient]);

  const handleSaveNewClient = useCallback(async (values: NewClientFormValues) => {
    await saveClient(values);
    await loadClients().catch(() => undefined);
    resetEditor();
  }, [loadClients, resetEditor]);

  const saveEdit = useCallback(async (values: EditClientFormValues, clientId: string) => {
    const original = clientsResponse?.clients.find((client) => client.clientId === clientId);
    if (!original) throw new Error("Saved client was not found. Reload clients and try again.");
    const saved = await updateClient(original, {
      username: values.username, password: values.password.trim() ? values.password : undefined,
      gstin: values.gstin, name: values.name, itLogin: values.itLogin,
      itPassword: values.itPassword.trim() ? values.itPassword : undefined,
      itTdsLogin: values.itTdsLogin, itTdsPassword: values.itTdsPassword.trim() ? values.itTdsPassword : undefined,
      segments: values.segments,
    });
    if (original.gstin !== saved.client.gstin) forgetClientSession(clientId);
    return saved.client;
  }, [clientsResponse]);

  const handleSaveClientEdit = useCallback(async (values: EditClientFormValues, clientId: string) => {
    const saved = await saveEdit(values, clientId);
    await loadClients().catch(() => undefined);
    setSelectedClient({ ...saved, sessionId: null, connectionLabel: "Not connected" });
    resetEditor();
    navigateToRoute("dashboard", "forward");
  }, [loadClients, navigateToRoute, resetEditor, saveEdit, setSelectedClient]);

  const handlePasswordExpiredSave = useCallback(async (values: EditClientFormValues, clientId: string) => {
    const saved = await saveEdit(values, clientId);
    await loadClients().catch(() => undefined);
    setSelectedClient((current) => current?.clientId === clientId ? {
      ...saved,
      sessionId: current.sessionId,
      connectionLabel: current.connectionLabel,
    } : current);
    resetEditor();
  }, [loadClients, resetEditor, saveEdit, setSelectedClient]);

  const handleLoginClientEdit = useCallback(async (values: EditClientFormValues, clientId: string) => {
    const downloadDir = clientsResponse?.defaultDownloadDir;
    if (!downloadDir) throw new Error("Client metadata is not ready yet. Please wait and try again.");
    const saved = await saveEdit(values, clientId);
    const session = values.password.trim()
      ? await createSession({ clientId, username: saved.username, password: values.password, downloadDir, gstin: saved.gstin, gstinFolder: saved.gstinFolder })
      : await createSessionFromClient({ clientId, username: saved.username, downloadDir, gstin: saved.gstin, gstinFolder: saved.gstinFolder });
    try {
      await loginSession(session.sessionId);
      await loadClients().catch(() => undefined);
      setSelectedClient({ ...saved, sessionId: session.sessionId, connectionLabel: "Connected" });
      rememberClientSession(clientId, session.sessionId, "Connected");
      resetEditor();
      setWrongPasswordPendingClient(null);
      setWrongPasswordIsNewClient(false);
      setActiveLoginClientKey(`${saved.username}-${saved.gstin}`);
      navigateToRoute("dashboard", "forward");
    } catch (error) {
      await destroySession(session.sessionId).catch(() => undefined);
      if (error instanceof Error && (error as any).workflowState === "wrong_password") {
        setWrongPasswordPendingClient(saved);
        setWrongPasswordIsNewClient(false);
        resetEditor();
        return;
      }
      throw error;
    }
  }, [clientsResponse, loadClients, navigateToRoute, resetEditor, saveEdit, setActiveLoginClientKey, setSelectedClient, setWrongPasswordIsNewClient, setWrongPasswordPendingClient]);

  return { handleAddClientLogin, handleSaveNewClient, handleSaveClientEdit, handlePasswordExpiredSave, handleLoginClientEdit };
}
