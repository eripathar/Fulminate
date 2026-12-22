import { useState } from "react";
import { useTheme } from "../theme/ThemeProvider";
import { updateGlobalSettings } from "./api";
import type { GlobalSettings, ThemeAccent, ThemePreference } from "./records";

const THEME_OPTIONS: Array<{ value: ThemePreference; label: string; help: string }> = [
  { value: "system", label: "System", help: "Follow Windows appearance" },
  { value: "light", label: "Light", help: "Always use light appearance" },
  { value: "dark", label: "Dark", help: "Always use dark appearance" },
];

const ACCENT_OPTIONS: Array<{ value: ThemeAccent; label: string }> = [
  { value: "teal", label: "Teal" },
  { value: "cobalt", label: "Cobalt" },
  { value: "graphite", label: "Graphite" },
];

export function ThemePreferenceControl({
  settings,
  onSettingsChange,
}: {
  settings: GlobalSettings;
  onSettingsChange: (next: GlobalSettings) => void;
}) {
  const { applyAccent, applyPreference, resolvedTheme } = useTheme();
  const [isSaving, setIsSaving] = useState(false);
  const [error, setError] = useState("");

  async function selectTheme(nextPreference: ThemePreference) {
    if (isSaving || nextPreference === settings.themeMode) return;
    const previousPreference = settings.themeMode;
    applyPreference(nextPreference);
    setIsSaving(true);
    setError("");
    try {
      const next = await updateGlobalSettings({
        themeMode: nextPreference,
      });
      onSettingsChange(next);
    } catch (cause) {
      applyPreference(previousPreference);
      setError(cause instanceof Error ? cause.message : "Failed to update appearance.");
    } finally {
      setIsSaving(false);
    }
  }

  async function selectAccent(nextAccent: ThemeAccent) {
    if (isSaving || nextAccent === settings.themeAccent) return;
    const previousAccent = settings.themeAccent;
    applyAccent(nextAccent);
    setIsSaving(true);
    setError("");
    try {
      const next = await updateGlobalSettings({ themeAccent: nextAccent });
      onSettingsChange(next);
    } catch (cause) {
      applyAccent(previousAccent);
      setError(cause instanceof Error ? cause.message : "Failed to update theme color.");
    } finally {
      setIsSaving(false);
    }
  }

  return (
    <div className="theme-preference-control">
      <span className="theme-preference-control__label">Theme</span>
      <div className="theme-preference-control__rail global-settings-browser__rail" role="group" aria-label="Theme preference">
        {THEME_OPTIONS.map((option) => (
          <button
            key={option.value}
            type="button"
            className={`theme-preference-control__option global-settings-browser__option${settings.themeMode === option.value ? " theme-preference-control__option--active global-settings-browser__option--active" : ""}`}
            aria-pressed={settings.themeMode === option.value}
            disabled={isSaving}
            title={option.help}
            onClick={() => void selectTheme(option.value)}
          >
            {option.label}
          </button>
        ))}
      </div>
      {resolvedTheme === "light" ? <>
        <div className="theme-accent-control__options" role="group" aria-label="Theme color">
        {ACCENT_OPTIONS.map((option) => (
          <button
            key={option.value}
            type="button"
            className={`theme-accent-control__option theme-accent-control__option--${option.value}${settings.themeAccent === option.value ? " theme-accent-control__option--active" : ""}`}
            aria-pressed={settings.themeAccent === option.value}
            disabled={isSaving}
            onClick={() => void selectAccent(option.value)}
            aria-label={option.label}
            title={option.label}
          >
            <span className={`theme-accent-control__swatch theme-accent-control__swatch--${option.value}`} aria-hidden="true" />
            <span className="theme-accent-control__option-label">{option.label}</span>
          </button>
        ))}
      </div>
      </> : null}
      {error ? <span className="theme-preference-control__error" role="alert">{error}</span> : null}
    </div>
  );
}
