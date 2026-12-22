/** Human app session for this UI run; the sidecar caller token is separate. */
import { appQueryClient } from "../app/query/queryClient";
import { clearClientSessions } from "../app/routes/clientSessionMemory";
import { clearPersistedApplicationSession, removePersistedApplicationSession, storePersistedApplicationSession } from "../lib/native";

let sessionToken = "";
let role = "";
let generation = 0;
let expiryTimer: ReturnType<typeof setTimeout> | undefined;
let persistenceQueue: Promise<void> = Promise.resolve();
const listeners = new Set<() => void>();

export function captureApplicationSession(): number { return generation; }

export function checkedApplicationResult<T>(value: T, expectedGeneration: number): T {
  if (generation !== expectedGeneration) throw new DOMException("Application account changed.", "AbortError");
  return value;
}

export function subscribeApplicationSession(listener: () => void): () => void {
  listeners.add(listener);
  return () => { listeners.delete(listener); };
}

export async function setApplicationSession(token: string, userRole = "", expiresInSeconds?: number): Promise<boolean> {
  if (!restoreApplicationSession(token, userRole, expiresInSeconds)) throw new Error("Your sign-in has expired. Please sign in again.");
  const account = captureApplicationSession();
  let persisted = false;
  await queueSessionPersistence(async () => {
    checkedApplicationResult(undefined, account);
    try {
      await storePersistedApplicationSession(token);
      persisted = true;
    } catch {
      // A failed overwrite must not silently retain an older account's sign-in.
      await clearPersistedApplicationSession();
    }
  });
  return checkedApplicationResult(persisted, account);
}

/** Restores a server-validated token without extending its server-side lifetime. */
export function restoreApplicationSession(token: string, userRole = "", expiresInSeconds?: number): boolean {
  if (expiresInSeconds !== undefined && (!Number.isFinite(expiresInSeconds) || expiresInSeconds <= 0)) {
    clearApplicationSession();
    return false;
  }
  clearSessionState(false);
  sessionToken = token;
  role = userRole;
  if (expiresInSeconds && expiresInSeconds > 0) {
    expiryTimer = setTimeout(clearApplicationSession, expiresInSeconds * 1000);
  }
  return true;
}

export function applicationSessionHeaders(): Record<string, string> {
  return sessionToken ? { "x-fulminate-user-session": sessionToken } : {};
}

export function isApplicationAdmin(): boolean {
  return role === "admin";
}

export function clearApplicationSession(clearPersisted = true): void {
  clearSessionState(clearPersisted);
}

/** Removes this account's saved token without deleting a newer account's sign-in. */
export function removeApplicationSessionPersistence(expectedGeneration = generation): Promise<void> {
  return queueSessionPersistence(() => {
    checkedApplicationResult(undefined, expectedGeneration);
    return removePersistedApplicationSession();
  });
}

function clearSessionState(clearPersisted: boolean): void {
  generation++;
  clearTimeout(expiryTimer);
  expiryTimer = undefined;
  sessionToken = "";
  role = "";
  void appQueryClient.cancelQueries();
  appQueryClient.clear();
  clearClientSessions();
  if (clearPersisted) void queueSessionPersistence(clearPersistedApplicationSession).catch(() => undefined);
  for (const listener of listeners) listener();
}

function queueSessionPersistence(operation: () => Promise<void>): Promise<void> {
  const next = persistenceQueue.catch(() => undefined).then(operation);
  persistenceQueue = next.catch(() => undefined);
  return next;
}
