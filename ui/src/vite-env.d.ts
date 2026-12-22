/// <reference types="vite/client" />

declare module "virtual:fulminate-dev-runtime" {
  export const developmentSidecarToken: string;
  export const remoteBrowserRuntime: boolean;
  export const scopedRemoteRuntime: boolean;
}

interface FulminateTauriInternals {
  invoke: (command: string, args?: Record<string, unknown>, options?: unknown) => Promise<unknown>;
  metadata?: {
    currentWindow?: {
      label: string;
    };
  };
}

interface FulminateNativeRuntime {
  sidecarUrl: string;
  sidecarToken: string;
  sidecarPort: number;
  packaged: boolean;
  ready: boolean;
  startupError?: string | null;
}

type FulminateThemePreference = "system" | "light" | "dark";
type FulminateResolvedTheme = "light" | "dark";
type FulminateThemeAccent = "teal" | "cobalt" | "graphite";

interface FulminateThemeRuntime {
  storageKey: string;
  accentStorageKey: string;
  initialPreference: FulminateThemePreference;
  initialResolvedTheme: FulminateResolvedTheme;
  initialAccent: FulminateThemeAccent;
  normalizePreference: (value: unknown) => FulminateThemePreference;
  resolvePreference: (preference: FulminateThemePreference) => FulminateResolvedTheme;
  readPreference: () => FulminateThemePreference;
  writePreference: (preference: FulminateThemePreference) => FulminateThemePreference;
  applyPreference: (preference: FulminateThemePreference) => {
    preference: FulminateThemePreference;
    resolved: FulminateResolvedTheme;
  };
  normalizeAccent: (value: unknown) => FulminateThemeAccent;
  readAccent: () => FulminateThemeAccent;
  writeAccent: (accent: FulminateThemeAccent) => FulminateThemeAccent;
  applyAccent: (accent: FulminateThemeAccent) => FulminateThemeAccent;
}

interface Window {
  __FULMINATE_NATIVE__?: FulminateNativeRuntime;
  __TAURI_INTERNALS__?: FulminateTauriInternals;
  __FULMINATE_THEME__?: FulminateThemeRuntime;
}
