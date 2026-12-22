import { useEffect, useState } from "react";
import { ChevronDown } from "lucide-react";
import { getFirmDetails, saveFirmDetails, type FirmDetails } from "../../features/reconciliation/share/shareApi";
import "./firm-details-settings.css";

const EMPTY: FirmDetails = { firmName: "", caPhone: "", caEmail: "" };

/** Firm name and CA contact used by Purchase Reco Share messages. */
export function FirmDetailsSettingsSection() {
  const [saved, setSaved] = useState<FirmDetails | null>(null);
  const [draft, setDraft] = useState<FirmDetails>(EMPTY);
  const [message, setMessage] = useState("");
  const [busy, setBusy] = useState(false);

  useEffect(() => {
    let active = true;
    void getFirmDetails().then((details) => { if (active) { setSaved(details); setDraft(details); } })
      .catch(() => { if (active) setMessage("Firm details could not be loaded right now."); });
    return () => { active = false; };
  }, []);

  const dirty = saved !== null && (draft.firmName !== saved.firmName || draft.caPhone !== saved.caPhone || draft.caEmail !== saved.caEmail);
  async function save() {
    setBusy(true);
    setMessage("");
    try {
      const next = await saveFirmDetails(draft);
      setSaved(next);
      setDraft(next);
      setMessage("Firm details saved.");
    } catch (error) {
      setMessage(error instanceof Error ? error.message : "Could not save firm details.");
    } finally { setBusy(false); }
  }
  const field = (key: keyof FirmDetails, label: string, type = "text") => (
    <label className="unified-settings-row">
      <strong>{label}</strong>
      <input
        type={type}
        value={draft[key]}
        maxLength={160}
        disabled={saved === null || busy}
        onChange={(event) => setDraft({ ...draft, [key]: event.target.value })}
      />
    </label>
  );

  return <details className="unified-settings-group firm-details">
    <summary className="firm-details__summary">
      Firm details
      <ChevronDown size={18} aria-hidden="true" />
    </summary>
    <div className="firm-details__body">
      <p className="firm-details__intro">In Purchase Reco Share, the firm name appears in the header and CA contact details appear in supplier messages.</p>
      {field("firmName", "Firm name")}
      {field("caPhone", "CA phone", "tel")}
      {field("caEmail", "CA email", "email")}
      <div className="firm-details__footer">
        <p className="firm-details__status" role="status">{message || (saved === null ? "Loading firm details…" : "")}</p>
        <div className="firm-details__actions">
          <button className="unified-settings-action" type="button" disabled={!dirty || busy} onClick={() => saved && setDraft(saved)}>Cancel</button>
          <button className="unified-settings-action firm-details__save" type="button" disabled={!dirty || busy} onClick={() => void save()}>{busy ? "Saving…" : "Save"}</button>
        </div>
      </div>
    </div>
  </details>;
}
