import { createContext, useCallback, useContext, useEffect, useMemo, useState, type PropsWithChildren } from "react";
import type { ResolvedTheme, ThemeAccent, ThemePreference } from "../settings/records";
import { updateGlobalSettings } from "../settings/api";

type ThemeContextValue = {
  preference: ThemePreference;
  resolvedTheme: ResolvedTheme;
  accent: ThemeAccent;
  applyPreference: (preference: ThemePreference) => void;
  applyAccent: (accent: ThemeAccent) => void;
  toggleResolvedTheme: () => Promise<void>;
};

const ThemeContext = createContext<ThemeContextValue | null>(null);

function runtime() {
  if (!window.__FULMINATE_THEME__) throw new Error("Theme bootstrap runtime is unavailable.");
  return window.__FULMINATE_THEME__;
}

export function ThemeProvider({ children }: PropsWithChildren) {
  const themeRuntime = runtime();
  const [preference, setPreference] = useState<ThemePreference>(themeRuntime.initialPreference);
  const [resolvedTheme, setResolvedTheme] = useState<ResolvedTheme>(themeRuntime.initialResolvedTheme);
  const [accent, setAccent] = useState<ThemeAccent>(themeRuntime.initialAccent);

  const applyPreference = useCallback((nextPreference: ThemePreference) => {
    const normalized = themeRuntime.writePreference(nextPreference);
    const next = themeRuntime.applyPreference(normalized);
    setPreference(next.preference);
    setResolvedTheme(next.resolved);
  }, [themeRuntime]);

  const applyAccent = useCallback((nextAccent: ThemeAccent) => {
    const normalized = themeRuntime.writeAccent(nextAccent);
    setAccent(themeRuntime.applyAccent(normalized));
  }, [themeRuntime]);

  useEffect(() => {
    if (preference !== "system" || !window.matchMedia) return undefined;
    const query = window.matchMedia("(prefers-color-scheme: dark)");
    const handleChange = () => {
      const next = themeRuntime.applyPreference("system");
      setResolvedTheme(next.resolved);
    };
    query.addEventListener("change", handleChange);
    return () => query.removeEventListener("change", handleChange);
  }, [preference, themeRuntime]);

  const toggleResolvedTheme = useCallback(async () => {
    const previousPreference = preference;
    const nextPreference = resolvedTheme === "dark" ? "light" : "dark";
    applyPreference(nextPreference);
    try {
      await updateGlobalSettings({ themeMode: nextPreference });
    } catch {
      applyPreference(previousPreference);
      window.alert("Could not save the appearance change. The previous theme has been restored.");
    }
  }, [applyPreference, preference, resolvedTheme]);

  const value = useMemo<ThemeContextValue>(() => ({
    preference,
    resolvedTheme,
    accent,
    applyPreference,
    applyAccent,
    toggleResolvedTheme,
  }), [accent, applyAccent, applyPreference, preference, resolvedTheme, toggleResolvedTheme]);

  return <ThemeContext.Provider value={value}>{children}</ThemeContext.Provider>;
}

export function useTheme() {
  const value = useContext(ThemeContext);
  if (!value) throw new Error("useTheme must be used inside ThemeProvider.");
  return value;
}
