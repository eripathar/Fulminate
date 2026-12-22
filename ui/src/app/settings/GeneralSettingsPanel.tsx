import { RemoteAccessSettingsPanel } from "./RemoteAccessSettingsPanel";
import { FirmDetailsSettingsSection } from "./FirmDetailsSettingsSection";
import { StorageLocationSettingsRow } from "./StorageLocationSettingsRow";
import { ThemePreferenceControl } from "./ThemePreferenceControl";
import type { BrowserChoice, GlobalSettings } from "./records";
import { isRemoteBrowser } from "../../api/runtimeMode";

type BrowserOption = { label: string; value: BrowserChoice; tooltip: string };

type Props = {
  settings: GlobalSettings;
  options: BrowserOption[];
  isSaving: boolean;
  systemTrayEnabled: boolean;
  conflictMessage: string;
  actionError: string;
  onBrowserChoice: (value: BrowserChoice) => void;
  onDownloadBanner: (value: boolean) => void;
  onKeepBrowserReady: (value: boolean) => void;
  onSystemTrayEnabled: (value: boolean) => void;
  onDisplayPreference: (preference: "smootherTransitions" | "skipIntroScreen", value: boolean) => void;
  onCloseActiveSession: () => void;
  onSettingsChange: (next: GlobalSettings) => void;
};

export function GeneralSettingsPanel({
  settings, options, isSaving, systemTrayEnabled, conflictMessage, actionError,
  onBrowserChoice, onDownloadBanner, onKeepBrowserReady, onSystemTrayEnabled,
  onDisplayPreference, onCloseActiveSession, onSettingsChange,
}: Props) {
  return <>
    <div className="global-settings-section global-settings-browser">
      <div className="unified-settings-row unified-settings-row--segmented">
        <span><strong>Browser</strong><small>Browser used for portal automations.</small></span>
        <div className="global-settings-browser__rail" aria-label="Browser choice">
          {options.map((option) => {
            const isActive = option.value === settings.browserChoice;
            return <button key={option.value} className={`global-settings-browser__option${isActive ? " global-settings-browser__option--active" : ""}`} type="button" onClick={() => onBrowserChoice(option.value)} disabled={isSaving} aria-pressed={isActive} title={option.tooltip} aria-label={`${option.label}: ${option.tooltip}`}><span>{option.label}</span></button>;
          })}
        </div>
      </div>
      <label className="global-settings-modal__setting"><span><strong>Warning banner on browser</strong><small>Show a warning when browser automation is active.</small></span><input className="global-settings-modal__switch" type="checkbox" checked={settings.showDownloadBanner} disabled={isSaving} onChange={(event) => onDownloadBanner(event.target.checked)} /></label>
      <label className="global-settings-modal__setting global-settings-modal__setting--stacked"><span className="global-settings-modal__setting-main"><span><strong>Keep warmed up</strong><small>Keeps a hidden browser ready for faster operations.</small></span></span><input className="global-settings-modal__switch" type="checkbox" checked={settings.keepBrowserReady} disabled={isSaving} onChange={(event) => onKeepBrowserReady(event.target.checked)} /></label>
      <label className="global-settings-modal__setting"><span><strong>Minimise to tray</strong><small>Keeps Fulminate running in the background.</small></span><input className="global-settings-modal__switch" type="checkbox" checked={systemTrayEnabled} onChange={(event) => onSystemTrayEnabled(event.target.checked)} /></label>
      {!isRemoteBrowser() && (
        <label className="global-settings-modal__setting">
          <span><strong>Skip intro screen</strong><small>On the next launch, go straight to Fulminate. The GSTR-9 &amp; 9C workbook is in Utilities.</small></span>
          <input className="global-settings-modal__switch" type="checkbox" checked={settings.skipIntroScreen} disabled={isSaving} onChange={(event) => onDisplayPreference("skipIntroScreen", event.target.checked)} />
        </label>
      )}
    </div>
    <RemoteAccessSettingsPanel>
      <div className="remote-access-settings__lan">
        <strong id="gst-api-provider-label">Connect GST API Provider <small>(Coming soon)</small></strong>
        <label className="remote-access-settings__toggle"><span>OFF</span><input className="global-settings-modal__switch" type="checkbox" role="switch" aria-labelledby="gst-api-provider-label" checked={false} disabled /></label>
      </div>
    </RemoteAccessSettingsPanel>
    {!isRemoteBrowser() ? <><FirmDetailsSettingsSection /><StorageLocationSettingsRow /></> : null}
    <div className="global-settings-section global-settings-appearance">
      <div className="global-settings-section__heading"><h3>Appearance</h3></div>
      <ThemePreferenceControl settings={settings} onSettingsChange={onSettingsChange} />
      <label className="global-settings-modal__setting"><span><strong>Smoother transitions (overrides system settings)</strong></span><input className="global-settings-modal__switch" type="checkbox" checked={settings.smootherTransitions} disabled={isSaving} onChange={(event) => onDisplayPreference("smootherTransitions", event.target.checked)} /></label>
    </div>
    {conflictMessage ? <div className="global-settings-modal__conflict"><p>{conflictMessage}</p><button className="pill-button" type="button" onClick={onCloseActiveSession} disabled={isSaving}>Close active session</button></div> : null}
    {actionError ? <div className="client-modal__error">{actionError}</div> : null}
  </>;
}
