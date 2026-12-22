/**
 * native.ts — Tauri native OS API wrappers
 *
 * All functions check isTauri() at runtime before calling Tauri APIs.
 * When running in plain browser (npm run dev -> 127.0.0.1:5173 in a browser,
 * or Playwright Vite test suite), OS operations fall back gracefully.
 * This file is the ONLY place in the codebase that imports from @tauri-apps/.
 */

import { open, save } from "@tauri-apps/plugin-dialog";
import { getCurrentWindow } from "@tauri-apps/api/window";

const APPLICATION_SESSION_STORAGE_KEY = "fulminate.application-session";

/**
 * Returns true only when running inside the Tauri native shell.
 * Use this guard before any Tauri API call.
 */
export function isTauri(): boolean {
  return typeof window !== "undefined" && "__TAURI_INTERNALS__" in window;
}

/** Reads the opaque app-session token from desktop or tab-scoped storage. */
export async function readPersistedApplicationSession(): Promise<string | null> {
  try {
    if (!isTauri()) return window.sessionStorage.getItem(APPLICATION_SESSION_STORAGE_KEY);
    const { invoke } = await import("@tauri-apps/api/core");
    return await invoke<string | null>("read_application_session");
  } catch {
    return null;
  }
}

/** Stores only the opaque token; browser tabs must validate it again after reload. */
export async function storePersistedApplicationSession(token: string): Promise<void> {
  if (!isTauri()) {
    window.sessionStorage.setItem(APPLICATION_SESSION_STORAGE_KEY, token);
    return;
  }
  const { invoke } = await import("@tauri-apps/api/core");
  await invoke("store_application_session", { token });
}

/** Best-effort cleanup for expiry and rejected sessions. */
export async function clearPersistedApplicationSession(): Promise<void> {
  await removePersistedApplicationSession().catch(() => undefined);
}

/** Removes the persisted token and lets explicit sign-out handle failures. */
export async function removePersistedApplicationSession(): Promise<void> {
  if (!isTauri()) {
    window.sessionStorage.removeItem(APPLICATION_SESSION_STORAGE_KEY);
    return;
  }
  const { invoke } = await import("@tauri-apps/api/core");
  await invoke("clear_application_session");
}

/** Opens a URL in the operating system's default browser. */
export async function openExternalUrl(url: string): Promise<void> {
  if (isTauri()) {
    const { openUrl } = await import("@tauri-apps/plugin-opener");
    await openUrl(url);
    return;
  }
  window.open(url, "_blank", "noopener,noreferrer");
}

/**
 * Brings the app window to the front and restores it if minimized.
 * In Tauri: uses OS-level window focus. In browser: best-effort window.focus() + title flash.
 * Returns a cleanup function that restores the original document title.
 */
export async function focusAppWindow(alertTitle?: string): Promise<() => void> {
  if (isTauri()) {
    try {
      const win = getCurrentWindow();
      await win.unminimize();
      await win.setFocus();
    } catch {
      // ignore — window may already be focused
    }
    return () => undefined;
  }

  // Browser fallback: flash document title so the user sees it in the taskbar/tab bar
  const originalTitle = document.title;
  if (alertTitle) {
    document.title = alertTitle;
  }
  try {
    window.focus();
  } catch {
    // browsers may block this
  }
  return () => {
    document.title = originalTitle;
  };
}

/**
 * Brings the Tauri app window to the foreground via the native Rust command.
 * Uses FlashWindowEx on Windows if the OS blocks the foreground steal.
 * No-op in browser dev mode.
 */
export async function focusApp(): Promise<void> {
  if (!isTauri()) return;
  const { invoke } = await import("@tauri-apps/api/core");
  await invoke("focus_app").catch(() => {});
}

export async function showMcpApprovalOverlay(taskId: string, purpose: "approval" | "purchase_register" = "approval"): Promise<boolean> {
  if (!isTauri()) return false;
  const { invoke } = await import("@tauri-apps/api/core");
  return await invoke<boolean>("show_mcp_approval_overlay", { taskId, purpose }).catch(() => false);
}

export async function activeMcpApprovalRun(): Promise<string> {
  if (!isTauri()) return "";
  const { invoke } = await import("@tauri-apps/api/core");
  return await invoke<string>("active_mcp_approval_run").catch(() => "");
}

export async function closeMcpApprovalOverlay(taskId: string): Promise<void> {
  if (!isTauri()) return;
  const { invoke } = await import("@tauri-apps/api/core");
  await invoke("close_mcp_approval_overlay", { taskId }).catch(() => {});
}

export async function dismissMcpApprovalOverlay(): Promise<void> {
  if (!isTauri()) return;
  const { invoke } = await import("@tauri-apps/api/core");
  await invoke("dismiss_mcp_approval_overlay").catch(() => {});
}

export async function minimizeCurrentWindow(): Promise<void> {
  if (!isTauri()) return;
  await getCurrentWindow().minimize().catch(() => {});
}

export async function logMcpApprovalDiagnostic(event: string, detail = ""): Promise<void> {
  if (!isTauri()) return;
  const { invoke } = await import("@tauri-apps/api/core");
  await invoke("log_mcp_approval_diagnostic", { event, detail }).catch(() => {});
}

export async function dragCurrentWindow(): Promise<void> {
  if (!isTauri()) return;
  await getCurrentWindow().startDragging().catch(() => {});
}

export async function minimizeToTray(): Promise<void> {
  if (!isTauri()) return;
  const { invoke } = await import("@tauri-apps/api/core");
  await invoke("hide_to_tray");
}

const SYSTEM_TRAY_PREFERENCE_KEY = "fulminate:system-tray-enabled";

export function isSystemTrayEnabled(): boolean {
  try {
    return localStorage.getItem(SYSTEM_TRAY_PREFERENCE_KEY) !== "false";
  } catch {
    return true;
  }
}

export function setSystemTrayEnabled(enabled: boolean): void {
  try {
    localStorage.setItem(SYSTEM_TRAY_PREFERENCE_KEY, String(enabled));
    window.dispatchEvent(new CustomEvent("fulminate:system-tray-preference", { detail: enabled }));
  } catch {
    // Settings storage may be unavailable in a restricted webview.
  }
}

export async function updateTrayActivity(status: string, activeCount: number): Promise<void> {
  if (!isTauri()) return;
  const { invoke } = await import("@tauri-apps/api/core");
  await invoke("update_tray_activity", {
    status,
    activeCount: Math.max(0, Math.trunc(activeCount)),
  }).catch(() => {});
}

export async function getAutoStart(): Promise<boolean> {
  if (!isTauri()) return false;
  const { invoke } = await import("@tauri-apps/api/core");
  return await invoke<boolean>("get_auto_start").catch(() => false);
}

export async function setAutoStart(enabled: boolean): Promise<boolean> {
  if (!isTauri()) return false;
  const { invoke } = await import("@tauri-apps/api/core");
  return await invoke<boolean>("set_auto_start", { enabled });
}

export async function showNativeNotification(title: string, body: string): Promise<void> {
  if (!isTauri()) return;
  const {
    isPermissionGranted,
    requestPermission,
    sendNotification,
  } = await import("@tauri-apps/plugin-notification");
  let granted = await isPermissionGranted();
  if (!granted) {
    granted = (await requestPermission()) === "granted";
  }
  if (granted) {
    sendNotification({ title, body });
  }
}

/**
 * Opens a native OS folder picker dialog.
 * Returns the selected folder path, or null if cancelled or not in Tauri.
 */
export async function pickFolder(title?: string): Promise<string | null> {
  if (!isTauri()) return null;
  try {
    const result = await open({ directory: true, multiple: false, title });
    if (Array.isArray(result)) return result[0] ?? null;
    return result;
  } catch {
    return null;
  }
}

/**
 * Opens a native OS file picker filtered to Excel files (.xlsx, .xls).
 * Returns the selected file path, or null if cancelled or not in Tauri.
 */
export async function pickExcelFile(title?: string): Promise<string | null> {
  const result = await pickNativeFile({ title, extensions: ["xlsx", "xls"], filterName: "Excel Files" });
  return typeof result === "string" ? result : null;
}

type NativeFilePickerOptions = {
  title?: string;
  defaultPath?: string;
  extensions?: string[];
  filterName?: string;
  multiple?: boolean;
};

/** Opens the native picker in Tauri. Browser callers receive null so FileSelector can use its input fallback. */
export async function pickNativeFile({
  title,
  defaultPath,
  extensions,
  filterName = "Supported files",
  multiple = false,
}: NativeFilePickerOptions = {}): Promise<string | string[] | null> {
  if (!isTauri()) return null;
  try {
    const result = await open({
      directory: false,
      multiple,
      defaultPath,
      filters: extensions?.length ? [{ name: filterName, extensions }] : undefined,
      title,
    });
    if (!result) return null;
    return multiple ? (Array.isArray(result) ? result : [result]) : (Array.isArray(result) ? result[0] ?? null : result);
  } catch {
    return null;
  }
}

/**
 * Opens a native OS file picker for purchase workbook files.
 * Starts in the provided folder when running in Tauri.
 */
export async function pickPurchaseRecoFile(defaultPath: string, title?: string, extensions = ["xlsx", "xls", "csv"]): Promise<string | null> {
  const result = await pickNativeFile({ defaultPath, title, extensions: extensions.map((extension) => extension.replace(/^\./, "")), filterName: "Reconciliation input files" });
  return typeof result === "string" ? result : null;
}

export async function pickRecoSourceFiles(
  defaultPath: string,
  extensions: string[],
  title?: string,
): Promise<string[]> {
  const result = await pickNativeFile({ defaultPath, title, extensions, filterName: "Reco source files", multiple: true });
  return Array.isArray(result) ? result : result ? [result] : [];
}

/**
 * Opens a native OS file picker with no extension filter.
 * Returns the selected file path, or null if cancelled or not in Tauri.
 */
export async function pickAnyFile(title?: string): Promise<string | null> {
  if (!isTauri()) return null;
  try {
    const result = await open({ directory: false, multiple: false, title });
    if (Array.isArray(result)) return result[0] ?? null;
    return result;
  } catch {
    return null;
  }
}

export async function pickSaveFilePath(suggestedName: string, title?: string): Promise<string | null> {
  if (!isTauri()) return null;
  try {
    return await save({
      title,
      defaultPath: suggestedName || "download",
    });
  } catch {
    return null;
  }
}

/**
 * Opens a downloaded file with its default OS application (Windows/macOS/Linux).
 * In Tauri: uses the Tauri invoke to call Rust open command.
 * In browser: always returns (the backend FastAPI endpoint handles this).
 *
 * @param filePath Absolute file path to open
 * @returns True if opened successfully in Tauri, false in browser mode
 */
export async function openNativeFile(filePath: string): Promise<boolean> {
  if (!isTauri()) return false;
  try {
    const { invoke } = await import("@tauri-apps/api/core");
    await invoke("open_download_file", { filePath });
    return true;
  } catch (error) {
    console.error("Failed to open file:", error);
    return false;
  }
}

/**
 * Reveals a downloaded file in the OS file manager (Windows Explorer, Finder, etc.).
 * In Tauri: uses the Tauri invoke to call Rust reveal command.
 * In browser: always returns (the backend FastAPI endpoint handles this).
 *
 * @param filePath Absolute file path to reveal
 * @returns True if revealed successfully in Tauri, false in browser mode
 */
export async function revealNativeFile(filePath: string): Promise<boolean> {
  if (!isTauri()) return false;
  try {
    const { invoke } = await import("@tauri-apps/api/core");
    await invoke("reveal_download_file", { filePath });
    return true;
  } catch (error) {
    console.error("Failed to reveal file:", error);
    return false;
  }
}
