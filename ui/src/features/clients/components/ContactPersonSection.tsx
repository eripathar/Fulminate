import { useEffect, useState, type ReactNode } from "react";
import "../../../styles/reco-share.css";
import { fetchContactPerson, removeContactPerson, saveContactPerson, type ContactPerson } from "../contactPersonApi";

export type ContactPrefill = ContactPerson & { nonce: number; note: string };

type Props = {
  clientId: string;
  prefill: ContactPrefill | null;
  renderValue: (value: string, name: string, type: "mobile" | "email") => ReactNode;
  renderCopy: (value: string) => ReactNode;
};

const EMPTY: ContactPerson = { salutation: "", name: "", mobile: "", email: "", source: "" };
const greeting = (contact: Pick<ContactPerson, "salutation" | "name">) => contact.name.trim()
  ? `Dear ${[contact.salutation.trim(), contact.name.trim().replace(/,+$/, "")].filter(Boolean).join(" ")},`
  : "Dear Sir/Madam,";

/** One manually maintained communication contact, kept apart from portal-captured signatories. */
export function ContactPersonSection({ clientId, prefill, renderValue, renderCopy }: Props) {
  const [saved, setSaved] = useState<ContactPerson | null>(null);
  const [state, setState] = useState<"loading" | "ready" | "error">("loading");
  const [draft, setDraft] = useState<ContactPerson | null>(null);
  const [note, setNote] = useState("");
  const [message, setMessage] = useState("");
  const [busy, setBusy] = useState(false);

  useEffect(() => {
    let active = true;
    setState("loading");
    void fetchContactPerson(clientId).then((contact) => { if (active) { setSaved(contact); setState("ready"); } })
      .catch(() => { if (active) setState("error"); });
    return () => { active = false; };
  }, [clientId]);

  useEffect(() => {
    if (!prefill) return;
    setDraft({ salutation: "", name: prefill.name, mobile: prefill.mobile, email: prefill.email, source: prefill.source });
    setNote(prefill.note);
    setMessage("");
  }, [prefill]);

  const update = (field: keyof ContactPerson, value: string) => setDraft((current) => {
    if (!current) return current;
    // A different person must not silently inherit the previous person's mobile and email.
    if (field === "name" && saved && current.mobile === saved.mobile && current.email === saved.email
      && current.name.trim().toLowerCase() === saved.name.trim().toLowerCase() && value.trim().toLowerCase() !== saved.name.trim().toLowerCase()) {
      setNote("Mobile and email were cleared because this is a different person.");
      return { ...current, name: value, mobile: "", email: "" };
    }
    return { ...current, [field]: value };
  });

  async function save() {
    if (!draft) return;
    setBusy(true);
    setMessage("");
    try {
      setSaved(await saveContactPerson(clientId, draft));
      setDraft(null);
      setNote("");
    } catch (error) {
      setMessage(error instanceof Error ? error.message : "Could not save the contact person.");
    } finally { setBusy(false); }
  }

  async function remove() {
    if (!window.confirm("Remove the saved contact person for this client?")) return;
    setBusy(true);
    try { await removeContactPerson(clientId); setSaved(null); }
    catch (error) { setMessage(error instanceof Error ? error.message : "Could not remove the contact person."); }
    finally { setBusy(false); }
  }

  return <section className="client-profile__section client-contact-person">
    <h3>Contact person</h3>
    {state === "loading" ? <p className="client-profile__placeholder">Loading contact person…</p> : null}
    {state === "error" ? <p className="client-profile__placeholder" role="alert">The saved contact person could not be loaded right now.</p> : null}
    {state === "ready" && draft ? <form className="client-contact-person__form" onSubmit={(event) => { event.preventDefault(); void save(); }}>
      {note ? <p className="client-contact-person__note">{note}</p> : null}
      <div className="client-contact-person__fields">
        <label><span>Salutation</span><input value={draft.salutation} maxLength={30} placeholder="Thiru. / Mr. / Ms." onChange={(event) => update("salutation", event.target.value)} /></label>
        <label><span>Name</span><input value={draft.name} maxLength={120} required onChange={(event) => update("name", event.target.value)} /></label>
        <label><span>Mobile</span><input value={draft.mobile} maxLength={20} inputMode="tel" onChange={(event) => update("mobile", event.target.value)} /></label>
        <label><span>Email</span><input value={draft.email} maxLength={254} type="email" onChange={(event) => update("email", event.target.value)} /></label>
      </div>
      <div className="client-contact-person__footer">
        <span className="client-contact-person__greeting"><span>{greeting(draft)}</span>{renderCopy(greeting(draft))}</span>
        <div className="client-contact-person__actions">
        <button className="client-profile__link" type="button" onClick={() => { setDraft(null); setNote(""); setMessage(""); }} disabled={busy}>Cancel</button>
        <button className="pill-button" type="submit" disabled={busy || !draft.name.trim()}>{busy ? "Saving…" : "Save contact"}</button>
        </div>
      </div>
    </form> : null}
    {state === "ready" && !draft && saved ? <div className="client-contact-person__saved">
      <strong>{[saved.salutation, saved.name].filter(Boolean).join(" ")}</strong>
      <span className="client-contact-person__muted">{greeting(saved)}{saved.source ? ` · ${saved.source}` : ""}</span>
      {saved.mobile ? renderValue(saved.mobile, saved.name, "mobile") : null}
      {saved.email ? renderValue(saved.email, saved.name, "email") : null}
      <span className="client-contact-person__actions">
        <button className="client-profile__link" type="button" onClick={() => setDraft({ ...saved })} disabled={busy}>Edit</button>
        <button className="client-profile__link" type="button" onClick={() => void remove()} disabled={busy}>Remove</button>
      </span>
    </div> : null}
    {state === "ready" && !draft && !saved ? <div className="client-contact-person__empty">
      <p className="client-profile__placeholder">No contact person saved. Share uses it to greet the client.</p>
      <button className="client-profile__link" type="button" onClick={() => setDraft({ ...EMPTY })}>Add contact person</button>
    </div> : null}
    {message ? <p className="client-contact-person__error" role="alert">{message}</p> : null}
  </section>;
}
