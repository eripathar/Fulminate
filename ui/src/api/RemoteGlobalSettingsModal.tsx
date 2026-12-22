import type { GlobalSettingsModal as DesktopSettings } from "../app/settings/GlobalSettingsModal";
import { useModalAccessibility } from "../shared/hooks/useModalAccessibility";
import { useEffect, useState } from "react";
import { requestJson } from "./client";

type BusinessSettings = Record<string, boolean | string>;
const options = [
  { key: "two_b_conso_validate_with_sysgen_gstr3b", label: "Validate GSTR 2B with Sysgen GSTR 3B" },
  { key: "two_b_conso_include_type_slicer", label: "Include GSTR 2B type slicer" },
  { key: "conso_include_first_row_subtotals", label: "Include first-row subtotals" },
];

/** Runtime, installation, credential and access management remain desktop-only. */
export function GlobalSettingsModal({ onClose }: Parameters<typeof DesktopSettings>[0]) {
  const ref = useModalAccessibility<HTMLElement>({ onClose, closeOnEscape: true });
  const [settings, setSettings] = useState<BusinessSettings | null>(null);
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  useEffect(() => {
    let active = true;
    void requestJson<BusinessSettings>("/api/remote/settings/global").then((value) => { if (active) setSettings(value); })
      .catch((cause) => { if (active) setError(cause instanceof Error ? cause.message : "Could not load settings."); });
    return () => { active = false; };
  }, []);
  async function save(key: string, value: boolean | string) {
    setBusy(true); setError("");
    try {
      const response = await requestJson<BusinessSettings>("/api/remote/settings/global", { method: "PUT", body: JSON.stringify({ [key]: value }) });
      setSettings(response);
    } catch (cause) { setError(cause instanceof Error ? cause.message : "Could not save settings."); }
    finally { setBusy(false); }
  }
  return <div className="client-modal-backdrop">
    <section ref={ref} className="global-settings-modal unified-settings-modal" role="dialog" aria-modal="true" aria-labelledby="remote-settings-title" tabIndex={-1}>
      <div className="client-modal__header">
        <h2 id="remote-settings-title">Settings</h2>
        <span>Fulminate {import.meta.env.VITE_APP_VERSION}</span>
        <button type="button" className="pill-button" onClick={onClose}>Close</button>
      </div>
      <div className="global-settings-section">
        <label className="purchase-check"><input type="checkbox" checked={false} disabled /><span>Allow LAN browser access — Coming Soon</span></label>
        {error ? <p role="alert">{error}</p> : null}
        {!settings && !error ? <p role="status">Loading settings...</p> : null}
        {settings ? <fieldset disabled={busy}>
          <legend>Consolidation</legend>
          {options.map(({ key, label }) => <label key={key} className="purchase-check"><input type="checkbox" checked={settings[key] === true} onChange={(event) => void save(key, event.target.checked)} /><span>{label}</span></label>)}
          <label>GSTR 2B amendments<select value={String(settings.two_b_conso_amendment_mode || "final")} onChange={(event) => void save("two_b_conso_amendment_mode", event.target.value)}><option value="final">Final</option><option value="differential">Differential</option><option value="raw">Raw</option></select></label>
        </fieldset> : null}
        <p>For this increment, Portal and report processing run on Server. Execution location is independent of browser or desktop access.</p>
        <p>Runtime, installation and access settings are managed in the desktop app. Server/Client execution settings are not available yet.</p>
      </div>
    </section>
  </div>;
}
