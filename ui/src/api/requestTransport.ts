import { applicationSessionHeaders, clearApplicationSession, captureApplicationSession, checkedApplicationResult } from "./appSession";

/** Shared HTTP mechanics for the local and remote API clients. */
export class ApiError extends Error {
  readonly status: number;
  readonly detail: unknown;

  constructor(message: string, status: number, detail?: unknown) {
    super(message);
    this.name = "ApiError";
    this.status = status;
    this.detail = detail;
  }
}

export async function parseApiError(response: Response, fallbackMessage?: string): Promise<ApiError> {
  try {
    const data = (await response.json()) as { detail?: unknown };
    if (typeof data.detail === "string" && data.detail.trim()) {
      return new ApiError(data.detail, response.status, data.detail);
    }
    if (data.detail && typeof data.detail === "object" && "message" in data.detail) {
      const message = String((data.detail as { message?: unknown }).message ?? "").trim();
      if (message) return new ApiError(message, response.status, data.detail);
    }
  } catch {
    // Use the status text when the response has no structured error body.
  }
  return new ApiError(fallbackMessage || response.statusText || `Request failed with status ${response.status}`, response.status);
}

export async function rejectExpiredApplicationSession(response: Response, requestToken: string | undefined): Promise<void> {
  if (applicationSessionHeaders()["x-fulminate-user-session"] !== requestToken) {
    throw new DOMException("Application account changed.", "AbortError");
  }
  if (response.status !== 401) return;
  const error = await parseApiError(response.clone());
  if (!isApplicationSessionError(error)) return;
  if (applicationSessionHeaders()["x-fulminate-user-session"] === requestToken) clearApplicationSession();
  throw error;
}

export function isApplicationSessionError(error: unknown): boolean {
  return error instanceof ApiError && error.status === 401 && !!error.detail
    && typeof error.detail === "object" && "code" in error.detail
    && error.detail.code === "APP_SESSION_REQUIRED";
}

export async function sendWithAuthenticationRecovery(
  send: () => Promise<Response>,
  recover: () => Promise<boolean>,
  refreshBeforeRetry: () => void,
): Promise<Response> {
  const account = captureApplicationSession();
  const requestToken = applicationSessionHeaders()["x-fulminate-user-session"];
  let response = await send();
  await rejectExpiredApplicationSession(response, requestToken);
  if (response.status === 401 && await recover()) {
    checkedApplicationResult(undefined, account);
    refreshBeforeRetry();
    response = await send();
    await rejectExpiredApplicationSession(response, requestToken);
  }
  return checkedApplicationResult(response, account);
}

export async function requireSuccessfulResponse(response: Response, fallbackMessage?: string): Promise<Response> {
  if (!response.ok) throw await parseApiError(response, fallbackMessage);
  return response;
}
