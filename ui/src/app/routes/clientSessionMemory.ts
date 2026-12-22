import type { ClientRecord, SelectedClient } from "../../features/clients/records";

export type ClientSessionMemoryEntry = {
  sessionId: string;
  connectionLabel: string;
  lastVerifiedAt: number;
};

const clientSessions = new Map<string, ClientSessionMemoryEntry>();

export function clearClientSessions(): void { clientSessions.clear(); }

export function readClientSession(clientId: string): ClientSessionMemoryEntry | null {
  return clientSessions.get(clientId) ?? null;
}

export function rememberClientSession(clientId: string, sessionId: string | null | undefined, connectionLabel: string): void {
  if (!clientId) {
    return;
  }
  if (!sessionId) {
    clientSessions.delete(clientId);
    return;
  }
  clientSessions.set(clientId, {
    sessionId,
    connectionLabel,
    lastVerifiedAt: Date.now(),
  });
}

export function forgetClientSession(clientId: string): void {
  clientSessions.delete(clientId);
}

export function withRememberedClientSession<T extends ClientRecord>(client: T): SelectedClient {
  const remembered = readClientSession(client.clientId);
  return {
    ...client,
    sessionId: remembered?.sessionId ?? null,
    connectionLabel: remembered?.connectionLabel ?? "Not connected",
  };
}
