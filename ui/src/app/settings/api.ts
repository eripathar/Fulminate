import { requestJson } from "../../api/client";

export type McpToolPermission = "allow" | "ask" | "off";
export type McpToolPolicy = {
  id: string;
  description: string;
  availability: "available" | "unavailable";
  permission: McpToolPermission;
};

export type McpClient = "claude_desktop" | "antigravity" | "codex";
type McpClientConfig =
  | { available: true; development: boolean; note: string | null; clients: Record<McpClient, { copy_text: string }> }
  | { available: false; message: string };
type McpOpenResult = { opened: true; message?: string } | { opened: false; message: string };

export function fetchMcpClientConfig(): Promise<McpClientConfig> {
  return requestJson("/settings/mcp-client-config", { cache: "no-store" });
}

export function openMcpClientFolder(client: McpClient): Promise<McpOpenResult> {
  return requestJson("/settings/mcp-client-config/open-folder", { method: "POST", body: JSON.stringify({ client }) });
}

export function openMcpSetupHelp(): Promise<McpOpenResult> {
  return requestJson("/settings/mcp-client-config/open-help", { method: "POST" });
}

export async function fetchMcpToolPolicies(): Promise<McpToolPolicy[]> {
  const response = await requestJson<{ tools: McpToolPolicy[] }>("/settings/mcp-tools");
  return response.tools;
}

export async function saveMcpToolPolicies(
  tools: McpToolPolicy[],
): Promise<McpToolPolicy[]> {
  const response = await requestJson<{ tools: McpToolPolicy[] }>("/settings/mcp-tools", {
    method: "PUT",
    body: JSON.stringify({
      permissions: Object.fromEntries(tools.map((tool) => [tool.id, tool.permission])),
    }),
  });
  return response.tools;
}
import type {
  BrowserChoice,
  BrowserMode,
  BrowserRuntimeStatus,
  GlobalSettings,
  ThemeAccent,
  ThemePreference,
} from "./records";

type ActiveSessionApiResponse = {
  session_id: string;
  browser_choice: BrowserChoice;
  browser_running: boolean;
};

type GlobalSettingsApiResponse = {
  browser_choice: BrowserChoice;
  use_system_edge: boolean;
  playwright_missing_prompt_suppressed: boolean;
  show_download_banner?: boolean;
  keep_browser_ready?: boolean;
  smoother_transitions?: boolean;
  skip_intro_screen?: boolean;
  respect_system_motion?: boolean;
  upcoming_enabled?: boolean;
  upcoming_updates_enabled?: boolean;
  browser_mode?: BrowserMode;
  theme_mode?: ThemePreference;
  theme_accent?: ThemeAccent;
  active_session: ActiveSessionApiResponse | null;
};

type BrowserModeApiResponse = {
  mode: BrowserMode;
  session_saved: boolean;
};

type BrowserRuntimeStatusApiResponse = {
  playwright_chromium_available: boolean;
  system_edge_available: boolean;
  system_chrome_available: boolean;
};

const DEFAULT_GLOBAL_SETTINGS: GlobalSettings = {
  browserChoice: "edge",
  useSystemEdge: true,
  playwrightMissingPromptSuppressed: false,
  showDownloadBanner: true,
  keepBrowserReady: false,
  smootherTransitions: true,
  skipIntroScreen: false,
  respectSystemMotion: false,
  themeMode: "dark",
  themeAccent: "teal",
  browserMode: "headed_automated",
  activeSession: null,
};

function mapGlobalSettings(response: GlobalSettingsApiResponse): GlobalSettings {
  return {
    browserChoice: response.browser_choice,
    useSystemEdge: response.use_system_edge,
    playwrightMissingPromptSuppressed: response.playwright_missing_prompt_suppressed,
    showDownloadBanner: response.show_download_banner ?? true,
    keepBrowserReady: response.keep_browser_ready ?? false,
    smootherTransitions: response.smoother_transitions ?? true,
    skipIntroScreen: response.skip_intro_screen ?? false,
    respectSystemMotion: response.respect_system_motion ?? false,
    upcomingEnabled: response.upcoming_enabled === true,
    upcomingUpdatesEnabled: response.upcoming_updates_enabled === true,
    themeMode: response.theme_mode ?? "dark",
    themeAccent: response.theme_accent ?? "teal",
    browserMode: response.browser_mode ?? "headed_automated",
    activeSession: response.active_session
      ? {
          sessionId: response.active_session.session_id,
          browserChoice: response.active_session.browser_choice,
          browserRunning: response.active_session.browser_running,
        }
      : null,
  };
}

export async function fetchGlobalSettings(): Promise<GlobalSettings> {
  try {
    const response = await requestJson<GlobalSettingsApiResponse>("/settings/global");
    return mapGlobalSettings(response);
  } catch (error) {
    const message = error instanceof Error ? error.message.trim().toLowerCase() : "";
    if (message === "not found") {
      return DEFAULT_GLOBAL_SETTINGS;
    }
    throw error;
  }
}

export async function updateGlobalSettings(payload: {
  browserChoice?: BrowserChoice;
  playwrightMissingPromptSuppressed?: boolean;
  showDownloadBanner?: boolean;
  keepBrowserReady?: boolean;
  smootherTransitions?: boolean;
  skipIntroScreen?: boolean;
  themeMode?: ThemePreference;
  themeAccent?: ThemeAccent;
}): Promise<GlobalSettings> {
  try {
    const response = await requestJson<GlobalSettingsApiResponse>("/settings/global", {
      method: "PUT",
      body: JSON.stringify({
        browser_choice: payload.browserChoice,
        playwright_missing_prompt_suppressed: payload.playwrightMissingPromptSuppressed,
        show_download_banner: payload.showDownloadBanner,
        keep_browser_ready: payload.keepBrowserReady,
        smoother_transitions: payload.smootherTransitions,
        skip_intro_screen: payload.skipIntroScreen,
        theme_mode: payload.themeMode,
        theme_accent: payload.themeAccent,
      }),
    });
    return mapGlobalSettings(response);
  } catch (error) {
    const message = error instanceof Error ? error.message.trim().toLowerCase() : "";
    if (message === "not found") {
      throw new Error("Settings backend is stale. Restart the backend, then try again.");
    }
    throw error;
  }
}

export async function fetchBrowserRuntimeStatus(): Promise<BrowserRuntimeStatus> {
  const response = await requestJson<BrowserRuntimeStatusApiResponse>("/settings/browser-runtime");
  return {
    playwrightChromiumAvailable: response.playwright_chromium_available,
    systemEdgeAvailable: response.system_edge_available,
    systemChromeAvailable: response.system_chrome_available,
  };
}

export type PlaywrightChromiumInstallJob = {
  jobId: string;
  status: "running" | "cancelling" | "cancelled" | "done" | "error";
  message: string;
};

type PlaywrightChromiumInstallJobApi = {
  job_id: string;
  status: PlaywrightChromiumInstallJob["status"];
  message: string;
};

function mapPlaywrightChromiumInstallJob(data: PlaywrightChromiumInstallJobApi): PlaywrightChromiumInstallJob {
  return { jobId: data.job_id, status: data.status, message: data.message };
}

export async function installPlaywrightChromium(): Promise<PlaywrightChromiumInstallJob> {
  const response = await requestJson<PlaywrightChromiumInstallJobApi>("/settings/browser-runtime/install-chromium", {
    method: "POST",
  });
  return mapPlaywrightChromiumInstallJob(response);
}

export async function getPlaywrightChromiumInstall(jobId: string): Promise<PlaywrightChromiumInstallJob> {
  return mapPlaywrightChromiumInstallJob(
    await requestJson<PlaywrightChromiumInstallJobApi>(`/settings/browser-runtime/install-chromium/${jobId}`),
  );
}

export async function cancelPlaywrightChromiumInstall(jobId: string): Promise<PlaywrightChromiumInstallJob> {
  return mapPlaywrightChromiumInstallJob(
    await requestJson<PlaywrightChromiumInstallJobApi>(`/settings/browser-runtime/install-chromium/${jobId}/cancel`, { method: "POST" }),
  );
}

export async function fetchBrowserMode(): Promise<{ mode: BrowserMode; sessionSaved: boolean }> {
  const response = await requestJson<BrowserModeApiResponse>("/browser/mode");
  return { mode: response.mode, sessionSaved: response.session_saved };
}

export async function switchBrowserMode(target: BrowserMode): Promise<BrowserMode> {
  const response = await requestJson<BrowserModeApiResponse>("/browser/switch", {
    method: "POST",
    body: JSON.stringify({ target }),
  });
  return response.mode;
}

export async function fetchMcpSecurityNoticeSuppressed(): Promise<boolean> {
  const response = await requestJson<{ mcp_security_notice_suppressed?: boolean }>("/settings/global");
  return response.mcp_security_notice_suppressed === true;
}

export async function suppressMcpSecurityNotice(): Promise<void> {
  await requestJson("/settings/global", { method: "PUT", body: JSON.stringify({ mcp_security_notice_suppressed: true }) });
}
