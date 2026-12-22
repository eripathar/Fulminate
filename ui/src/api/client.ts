import { checkUploadForm } from "./uploadFileAccess";
import { reportSourceFileWarnings } from "./sourceFileWarnings";
import { developmentSidecarToken } from "virtual:fulminate-dev-runtime";
import { captureLocalServiceRequestEpoch, configureLocalServiceRecovery, recoverLocalService, reportLocalServiceResponse } from "./localServiceRecovery";
import { parseApiError, sendWithAuthenticationRecovery } from "./requestTransport";
import { applicationSessionHeaders, captureApplicationSession, checkedApplicationResult } from "./appSession";
import { isFullDevelopmentRemote } from "./runtimeMode";

const DEFAULT_SIDECAR_URL = "http://127.0.0.1:8765";

export { ApiError } from "./requestTransport";

type RuntimeUrlListener = {
  resolve: (value: string) => void;
  reject: (reason?: unknown) => void;
};

const runtimeUrlListeners = new Set<RuntimeUrlListener>();
let runtimeEventBound = false;
let runtimeUrlResolved: string | null = null;
let refreshedDevelopmentToken = "";
let developmentRuntimeRefresh: Promise<boolean> | null = null;
let developmentRuntimeInitialization: Promise<void> | null = null;

function normalizeBaseUrl(raw: string): string {
  return raw.replace(/\/+$/, "");
}

function currentRuntimeUrl(): string | null {
  if (typeof window === "undefined") {
    return null;
  }

  const runtime = window.__FULMINATE_NATIVE__;
  const nativeUrl = runtime?.sidecarUrl;
  if (runtime?.ready && typeof nativeUrl === "string" && nativeUrl.trim()) {
    return normalizeBaseUrl(nativeUrl);
  }

  return null;
}

function currentRuntimeToken(): string {
  if (isRemoteBrowserDevelopment()) {
    return "";
  }
  if (typeof window !== "undefined") {
    const token = window.__FULMINATE_NATIVE__?.sidecarToken;
    if (typeof token === "string" && token.trim()) {
      return token.trim();
    }
  }
  if (refreshedDevelopmentToken) {
    return refreshedDevelopmentToken;
  }
  const viteEnv = import.meta.env as { VITE_SIDECAR_TOKEN?: string } | undefined;
  return viteEnv?.VITE_SIDECAR_TOKEN?.trim() || developmentSidecarToken;
}

export function sidecarAuthHeaders(): Record<string, string> {
  const token = currentRuntimeToken();
  return token ? { Authorization: `Bearer ${token}` } : {};
}

configureLocalServiceRecovery({ refreshRuntime: refreshDevelopmentRuntime, resolveBaseUrl, authHeaders: sidecarAuthHeaders });

async function refreshDevelopmentRuntime(): Promise<boolean> {
  if (!import.meta.env.DEV || typeof window === "undefined" || isRemoteBrowserDevelopment()) {
    return false;
  }
  if (!developmentRuntimeRefresh) {
    developmentRuntimeRefresh = (async () => {
      try {
        const response = await fetch("/__fulminate/dev-runtime", {
          cache: "no-store",
          headers: { Accept: "application/json" },
        });
        if (!response.ok) {
          return false;
        }
        const payload = await response.json() as { baseUrl?: unknown; token?: unknown };
        const baseUrl = typeof payload.baseUrl === "string" ? normalizeBaseUrl(payload.baseUrl) : "";
        const token = typeof payload.token === "string" ? payload.token.trim() : "";
        if (!/^http:\/\/(?:127\.0\.0\.1|localhost|\[::1\])(?::\d+)?$/i.test(baseUrl)) {
          return false;
        }
        if (!/^[a-f0-9]{64}$/i.test(token)) {
          return false;
        }
        refreshedDevelopmentToken = token;
        resolveRuntimeUrl(baseUrl);
        return true;
      } catch {
        return false;
      }
    })().finally(() => {
      developmentRuntimeRefresh = null;
    });
  }
  return developmentRuntimeRefresh;
}

async function initializeDevelopmentRuntime(): Promise<void> {
  if (!import.meta.env.DEV || isRemoteBrowserDevelopment()) {
    return;
  }
  if (!developmentRuntimeInitialization) {
    developmentRuntimeInitialization = refreshDevelopmentRuntime().then(() => undefined);
  }
  await developmentRuntimeInitialization;
}

function isTauriWindow(): boolean {
  return typeof window !== "undefined" && window.location.hostname === "tauri.localhost";
}

function isRemoteBrowserDevelopment(): boolean {
  return isFullDevelopmentRemote();
}

function currentStartupError(): string | null {
  if (typeof window === "undefined") {
    return null;
  }

  const message = window.__FULMINATE_NATIVE__?.startupError;
  return typeof message === "string" && message.trim() ? message : null;
}

function resolveRuntimeUrl(raw: string): string {
  const baseUrl = normalizeBaseUrl(raw);
  runtimeUrlResolved = baseUrl;
  for (const listener of runtimeUrlListeners) {
    listener.resolve(baseUrl);
  }
  runtimeUrlListeners.clear();
  return baseUrl;
}

function ensureRuntimeEventBridge(): void {
  if (runtimeEventBound || typeof window === "undefined") {
    return;
  }

  runtimeEventBound = true;
  window.addEventListener("fulminate:native-runtime", (event) => {
    const nextRuntime = (event as CustomEvent<typeof window.__FULMINATE_NATIVE__>).detail;
    const startupError = nextRuntime?.startupError;
    if (typeof startupError === "string" && startupError.trim()) {
      for (const listener of runtimeUrlListeners) {
        listener.reject(new Error(startupError));
      }
      runtimeUrlListeners.clear();
      return;
    }
    const nextUrl = nextRuntime?.sidecarUrl;
    if (nextRuntime?.ready && typeof nextUrl === "string" && nextUrl.trim()) {
      resolveRuntimeUrl(nextUrl);
    }
  });
}

function getFallbackUrl(): string {
  if (isRemoteBrowserDevelopment()) {
    return "";
  }
  const viteEnv = import.meta.env as { VITE_SIDECAR_URL?: string } | undefined;
  return normalizeBaseUrl(viteEnv?.VITE_SIDECAR_URL ?? DEFAULT_SIDECAR_URL);
}

const runtimeUrlPromise: Promise<string> = (() => {
  if (typeof window === "undefined") {
    runtimeUrlResolved = getFallbackUrl();
    return Promise.resolve(runtimeUrlResolved);
  }

  ensureRuntimeEventBridge();

  const immediate = currentRuntimeUrl();
  if (immediate) {
    runtimeUrlResolved = immediate;
    return Promise.resolve(immediate);
  }

  if (!isTauriWindow()) {
    runtimeUrlResolved = getFallbackUrl();
    return Promise.resolve(runtimeUrlResolved);
  }

  return new Promise<string>((resolve, reject) => {
    const listener: RuntimeUrlListener = { resolve, reject };
    runtimeUrlListeners.add(listener);

    const startupError = currentStartupError();
    if (startupError) {
      runtimeUrlListeners.delete(listener);
      reject(new Error(startupError));
      return;
    }

    const lateBound = currentRuntimeUrl();
    if (lateBound) {
      runtimeUrlListeners.delete(listener);
      resolveRuntimeUrl(lateBound);
      return;
    }

    const pollHandle = window.setInterval(() => {
      const message = currentStartupError();
      if (message) {
        window.clearInterval(pollHandle);
        runtimeUrlListeners.delete(listener);
        reject(new Error(message));
        return;
      }
      const candidate = currentRuntimeUrl();
      if (!candidate) {
        return;
      }
      window.clearInterval(pollHandle);
      runtimeUrlListeners.delete(listener);
      resolveRuntimeUrl(candidate);
    }, 150);

    listener.resolve = (value) => {
      window.clearInterval(pollHandle);
      resolve(value);
    };
    listener.reject = (reason) => {
      window.clearInterval(pollHandle);
      reject(reason);
    };
  });
})();

export async function waitForRuntimeBaseUrl(timeoutMs?: number): Promise<string> {
  if (!timeoutMs || timeoutMs <= 0) {
    return runtimeUrlPromise;
  }

  return await Promise.race<string>([
    runtimeUrlPromise,
    new Promise<string>((_, reject) => {
      window.setTimeout(() => {
        reject(new Error("Fulminate did not receive the backend runtime details in time."));
      }, timeoutMs);
    }),
  ]);
}

export function resolveBaseUrl(): string {
  return runtimeUrlResolved ?? currentRuntimeUrl() ?? getFallbackUrl();
}

export function buildBackendUnavailableMessage(baseUrl: string): string {
  void baseUrl;
  return "Backend is unavailable. Please try again shortly.";
}

export async function probeBackendHealth(baseUrl = resolveBaseUrl(), timeoutMs = 1500): Promise<boolean> {
  const controller = new AbortController();
  const timeoutHandle = window.setTimeout(() => controller.abort(), timeoutMs);

  try {
    const response = await fetch(`${baseUrl}/health`, {
      method: "GET",
      cache: "no-store",
      signal: controller.signal,
    });
    return response.ok;
  } catch {
    return false;
  } finally {
    window.clearTimeout(timeoutHandle);
  }
}

export async function requestJson<T>(path: string, init?: RequestInit): Promise<T> {
  const account = captureApplicationSession(); await initializeDevelopmentRuntime();
  const requestEpoch = captureLocalServiceRequestEpoch();
  let baseUrl = await waitForRuntimeBaseUrl(); checkedApplicationResult(undefined, account);
  let response: Response;

  try {
    const send = () => fetch(`${baseUrl}${path}`, {
        ...init,
        headers: {
          "Content-Type": "application/json",
          ...sidecarAuthHeaders(),
          ...applicationSessionHeaders(),
          ...(init?.headers ?? {}),
        },
      });
    response = await sendWithAuthenticationRecovery(send, () => recoverLocalService("authentication"), () => { baseUrl = resolveBaseUrl(); });
  } catch (error) {
    if (error instanceof TypeError) {
      await recoverLocalService("unreachable");
      throw new Error(buildBackendUnavailableMessage(baseUrl));
    }
    throw error instanceof Error ? error : new Error("Request failed before reaching the backend.");
  }

  reportLocalServiceResponse(response.status, requestEpoch);

  if (!response.ok) {
    throw await parseApiError(response);
  }

  if (response.status === 204) {
    return undefined as T;
  }
  const payload = checkedApplicationResult((await response.json()) as T, account);
  reportSourceFileWarnings(payload);
  return payload;
}

export async function requestBlob(path: string, init?: RequestInit): Promise<Blob> {
  const account = captureApplicationSession(); await initializeDevelopmentRuntime();
  const requestEpoch = captureLocalServiceRequestEpoch();
  let baseUrl = await waitForRuntimeBaseUrl(); checkedApplicationResult(undefined, account);
  const send = () => fetch(`${baseUrl}${path}`, {
    ...init,
    headers: { "Content-Type": "application/json", ...sidecarAuthHeaders(), ...applicationSessionHeaders(), ...(init?.headers ?? {}) },
  });
  let response: Response;
  try {
    response = await sendWithAuthenticationRecovery(send, () => recoverLocalService("authentication"), () => { baseUrl = resolveBaseUrl(); });
  } catch (error) {
    if (error instanceof TypeError) {
      await recoverLocalService("unreachable");
    }
    throw error instanceof Error ? error : new Error("Workbook request failed before reaching the backend.");
  }
  reportLocalServiceResponse(response.status, requestEpoch);
  if (!response.ok) {
    throw await parseApiError(response);
  }
  return checkedApplicationResult(await response.blob(), account);
}

export async function requestFormData<T>(path: string, formData: FormData, init?: Omit<RequestInit, "body" | "headers">): Promise<T> {
  const account = captureApplicationSession();
  await checkUploadForm(formData);
  await initializeDevelopmentRuntime();
  const requestEpoch = captureLocalServiceRequestEpoch();
  let baseUrl = await waitForRuntimeBaseUrl(); checkedApplicationResult(undefined, account);
  let response: Response;

  try {
    const send = () => fetch(`${baseUrl}${path}`, {
        ...init,
        headers: { ...sidecarAuthHeaders(), ...applicationSessionHeaders() },
        body: formData,
      });
    response = await sendWithAuthenticationRecovery(send, () => recoverLocalService("authentication"), () => { baseUrl = resolveBaseUrl(); });
  } catch (error) {
    if (error instanceof TypeError) {
      await recoverLocalService("unreachable");
      throw new Error(buildBackendUnavailableMessage(baseUrl));
    }
    throw error instanceof Error ? error : new Error("Request failed before reaching the backend.");
  }

  reportLocalServiceResponse(response.status, requestEpoch);

  if (!response.ok) {
    throw await parseApiError(response);
  }

  const payload = checkedApplicationResult((await response.json()) as T, account);
  reportSourceFileWarnings(payload);
  return payload;
}
