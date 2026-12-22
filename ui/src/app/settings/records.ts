export type BrowserChoice = "pw" | "chrome" | "edge";

export type BrowserMode = "headed_automated" | "headed_manual";
export type ThemePreference = "system" | "light" | "dark";
export type ResolvedTheme = "light" | "dark";
export type ThemeAccent = "teal" | "cobalt" | "graphite";

export type ActiveSessionInfo = {
  sessionId: string;
  browserChoice: BrowserChoice;
  browserRunning: boolean;
};

export type GlobalSettings = {
  browserChoice: BrowserChoice;
  useSystemEdge: boolean;
  playwrightMissingPromptSuppressed: boolean;
  showDownloadBanner: boolean;
  keepBrowserReady: boolean;
  smootherTransitions: boolean;
  skipIntroScreen: boolean;
  respectSystemMotion: boolean;
  upcomingEnabled?: boolean;
  upcomingUpdatesEnabled?: boolean;
  themeMode: ThemePreference;
  themeAccent: ThemeAccent;
  browserMode: BrowserMode;
  activeSession: ActiveSessionInfo | null;
};

export type BrowserRuntimeStatus = {
  playwrightChromiumAvailable: boolean;
  systemEdgeAvailable: boolean;
  systemChromeAvailable: boolean;
};

export type NoticeAiTuning = {
  preset: "speed" | "balanced" | "quality";
  temperature: number;
  top_p: number;
  top_k: number;
  num_ctx: number;
  num_predict: number;
  repeat_penalty: number;
};

export type NoticeAiSettings = {
  model: string;
  tuning: NoticeAiTuning;
  recommended_models: NoticeAiModel[];
};

export type NoticeAiModel = {
  name: string;
  size_text: string;
  description: string;
  tier?: "speed" | "balanced" | "quality";
  installed?: boolean;
};

export type NoticeAiHardware = {
  ram_gb: number;
  vram_gb: number;
};

export type NoticeAiBudget = {
  model_size_gb: number;
  context_size_gb: number;
  footprint_gb: number;
  vram_capacity_gb: number;
  ram_capacity_gb: number;
  vram_percent: number;
  ram_percent: number;
  vram_over_limit: boolean;
  gpu_available: boolean;
  running_engine: "gpu" | "cpu";
  verdict: string;
};

export type ChatLlmTuning = NoticeAiTuning;

export type ChatLlmModel = {
  name: string;
  size_text: string;
  description: string;
};

export type ChatLlmSettings = {
  model: string;
  tuning: ChatLlmTuning;
  recommended_models: ChatLlmModel[];
};
