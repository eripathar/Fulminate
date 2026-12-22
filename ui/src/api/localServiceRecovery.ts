import { applicationSessionHeaders } from "./appSession";
export type LocalServiceFailureReason = "authentication" | "unreachable";
export type LocalServiceConnectionPhase = "connected" | "reconnecting" | "disconnected";

export type LocalServiceConnectionSnapshot = Readonly<{
  phase: LocalServiceConnectionPhase;
  reason: LocalServiceFailureReason | null;
  incidentStartedAt: number | null;
}>;

type RecoveryDependencies = {
  refreshRuntime: () => Promise<boolean>;
  resolveBaseUrl: () => string;
  authHeaders: () => Record<string, string>;
};

const RECOVERY_PROBE_TIMEOUT_MS = 3000;
const CONNECTED_SNAPSHOT: LocalServiceConnectionSnapshot = Object.freeze({
  phase: "connected",
  reason: null,
  incidentStartedAt: null,
});

let snapshot = CONNECTED_SNAPSHOT;
let dependencies: RecoveryDependencies | null = null;
let recoveryPromise: Promise<boolean> | null = null;
let requestEpoch = 0;
let shuttingDown = false;
let sidecarStopping = false;
let failureDuringShutdown: LocalServiceFailureReason | null = null;
const listeners = new Set<() => void>();

export function configureLocalServiceRecovery(next: RecoveryDependencies): void {
  dependencies = next;
}

export function getLocalServiceConnectionSnapshot(): LocalServiceConnectionSnapshot {
  return snapshot;
}

export function subscribeLocalServiceConnection(listener: () => void): () => void {
  listeners.add(listener);
  return () => listeners.delete(listener);
}

export function captureLocalServiceRequestEpoch(): number {
  return requestEpoch;
}

export function reportLocalServiceResponse(status: number, epoch: number): void {
  if (shuttingDown || status < 200 || status >= 300 || recoveryPromise || epoch !== requestEpoch) {
    return;
  }
  publish(CONNECTED_SNAPSHOT);
}

export function recoverLocalService(trigger: LocalServiceFailureReason, force = false): Promise<boolean> {
  if (shuttingDown) {
    failureDuringShutdown = trigger;
    return Promise.resolve(false);
  }
  if (recoveryPromise) {
    return recoveryPromise;
  }
  if (!force && snapshot.phase === "disconnected" && snapshot.reason === trigger) {
    return Promise.resolve(false);
  }

  const recoveryEpoch = ++requestEpoch;
  const incidentStartedAt = snapshot.incidentStartedAt ?? Date.now();
  publish(Object.freeze({ phase: "reconnecting", reason: null, incidentStartedAt }));

  const activeRecovery = runRecovery(recoveryEpoch, incidentStartedAt);
  recoveryPromise = activeRecovery;
  void activeRecovery.finally(() => {
    if (recoveryPromise === activeRecovery) {
      recoveryPromise = null;
    }
  });
  return activeRecovery;
}

export function isLocalServiceShuttingDown(): boolean { return shuttingDown; }

export function setLocalServiceShuttingDown(value: boolean, source: "desktop" | "sidecar" = "desktop"): void {
  if (source === "sidecar" && value) sidecarStopping = true;
  if (!value && sidecarStopping) return;
  if (shuttingDown === value) return;
  shuttingDown = value;
  if (value) {
    failureDuringShutdown = null;
    ++requestEpoch;
    recoveryPromise = null;
  } else if (failureDuringShutdown || snapshot.phase !== "connected") {
    const reason = failureDuringShutdown ?? snapshot.reason ?? "unreachable";
    failureDuringShutdown = null;
    void recoverLocalService(reason, true);
  }
  listeners.forEach((listener) => listener());
}

export function retryLocalServiceConnection(): Promise<boolean> {
  return recoverLocalService("authentication", true);
}

async function runRecovery(recoveryEpoch: number, incidentStartedAt: number): Promise<boolean> {
  const configured = dependencies;
  if (!configured) {
    publishDisconnected(recoveryEpoch, incidentStartedAt, "unreachable");
    return false;
  }

  await waitForRuntimeRefresh(configured.refreshRuntime);
  if (recoveryEpoch !== requestEpoch || shuttingDown) {
    return false;
  }
  const result = await probeAuthenticatedService(configured);
  if (recoveryEpoch !== requestEpoch) {
    return false;
  }
  if (result === "connected") {
    publish(CONNECTED_SNAPSHOT);
    return true;
  }
  publishDisconnected(recoveryEpoch, incidentStartedAt, result);
  return false;
}

async function waitForRuntimeRefresh(refreshRuntime: () => Promise<boolean>): Promise<void> {
  let timeoutHandle: number | undefined;
  try {
    await Promise.race([
      refreshRuntime().catch(() => false),
      new Promise<boolean>((resolve) => {
        timeoutHandle = window.setTimeout(() => resolve(false), RECOVERY_PROBE_TIMEOUT_MS);
      }),
    ]);
  } finally {
    window.clearTimeout(timeoutHandle);
  }
}

async function probeAuthenticatedService(
  configured: RecoveryDependencies,
): Promise<"connected" | LocalServiceFailureReason> {
  const controller = new AbortController();
  const timeoutHandle = window.setTimeout(() => controller.abort(), RECOVERY_PROBE_TIMEOUT_MS);
  try {
    const response = await fetch(isRemoteBrowser() ? "/api/remote/runtime" : `${configured.resolveBaseUrl()}/api/modules`, {
      cache: "no-store",
      headers: { ...configured.authHeaders(), ...applicationSessionHeaders() },
      signal: controller.signal,
    });
    return response.status === 401 ? "authentication" : "connected";
  } catch {
    return "unreachable";
  } finally {
    window.clearTimeout(timeoutHandle);
  }
}

function publishDisconnected(
  recoveryEpoch: number,
  incidentStartedAt: number,
  reason: LocalServiceFailureReason,
): void {
  if (recoveryEpoch !== requestEpoch) {
    return;
  }
  publish(Object.freeze({ phase: "disconnected", reason, incidentStartedAt }));
}

function publish(next: LocalServiceConnectionSnapshot): void {
  if (
    snapshot.phase === next.phase
    && snapshot.reason === next.reason
    && snapshot.incidentStartedAt === next.incidentStartedAt
  ) {
    return;
  }
  snapshot = next;
  listeners.forEach((listener) => listener());
}
import { isRemoteBrowser } from "./runtimeMode";
