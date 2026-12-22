import { Check, ChevronDown, Copy, Mail, MessageSquare, Phone, RefreshCw } from "lucide-react";
import { useEffect, useMemo, useState, type ReactNode } from "react";
import whatsAppIcon from "../../../assets/whatsapp.svg";
import { fetchClientProfile, getPortalProfileSyncStatus, startPortalProfileSync } from "../api";
import { readClientSession } from "../../../app/routes/clientSessionMemory";
import { TaxpayerIdentitySummary } from "../../../shared/components/TaxpayerIdentitySummary";
import { formatCapturedAt, formatRegistrationDate, groupContacts, jurisdictionClipboardText, normalizeContactName, selectJurisdiction, type GroupedContact } from "../clientProfilePresentation";
import type { ClientProfileSnapshot, ClientRecord } from "../records";
import { ContactPersonSection, type ContactPrefill } from "./ContactPersonSection";

type ClientProfileViewProps = { client: ClientRecord; view: "profile" | "history"; onHistory: () => void; onBack: () => void };

export function ClientProfileView({ client, view, onHistory, onBack }: ClientProfileViewProps) {
  const [profile, setProfile] = useState<ClientProfileSnapshot | null>(null);
  const [history, setHistory] = useState<ClientProfileSnapshot[]>([]);
  const [contactPhotos, setContactPhotos] = useState<Record<string, string>>({});
  const [state, setState] = useState<"loading" | "ready" | "unavailable" | "error">("loading");
  const [reloadKey, setReloadKey] = useState(0);
  const [refreshMessage, setRefreshMessage] = useState("");
  const [isRefreshing, setIsRefreshing] = useState(false);
  const [contactPrefill, setContactPrefill] = useState<ContactPrefill | null>(null);
  const useAsContact = (contact: GroupedContact) => setContactPrefill({ salutation: "", name: contact.name, mobile: contact.mobiles[0] ?? "", email: contact.emails[0] ?? "", source: "From authorized signatory", nonce: Date.now(), note: "Prefilled from the authorized signatory. Check the details, then save." });
  const contactSection = <ContactPersonSection clientId={client.clientId} prefill={contactPrefill} renderValue={(value, name, type) => <ContactValue key={type} value={value} name={name} type={type} />} renderCopy={(value) => <CopyAction value={value} label="Copy greeting" />} />;

  useEffect(() => {
    let active = true;
    setState("loading");
    void fetchClientProfile(client.clientId).then((result) => {
      if (!active) return;
      setProfile(result.profile);
      setHistory(result.history);
      setContactPhotos(result.contactPhotos);
      setState(result.profile ? "ready" : "unavailable");
    }).catch(() => { if (active) setState("error"); });
    return () => { active = false; };
  }, [client.clientId, reloadKey]);

  async function refreshProfile() {
    const session = readClientSession(client.clientId);
    if (!session?.sessionId) {
      setRefreshMessage("Connect using GST Portal, then try Refresh again.");
      return;
    }
    setIsRefreshing(true);
    setRefreshMessage("Refreshing profile…");
    try {
      await startPortalProfileSync(session.sessionId);
      for (let attempt = 0; attempt < 240; attempt += 1) {
        await new Promise((resolve) => window.setTimeout(resolve, 800));
        const status = await getPortalProfileSyncStatus(session.sessionId);
        if (status.state === "running" || status.state === "idle") {
          setRefreshMessage(status.message || "Refreshing profile…");
          continue;
        }
        if (status.state !== "completed" && status.state !== "warning") throw new Error(status.error || status.warning || status.message || "Profile refresh failed.");
        setRefreshMessage(status.warning || "");
        setReloadKey((value) => value + 1);
        return;
      }
      throw new Error("Profile refresh is taking longer than expected. Reopen the profile to check the latest saved result.");
    } catch (error) {
      setRefreshMessage(error instanceof Error ? error.message : "Profile refresh failed. The current saved profile is unchanged.");
    } finally { setIsRefreshing(false); }
  }

  if (state === "loading") return <div className="client-profile__state" aria-live="polite">Loading saved profile…</div>;
  if (state === "error") return <><div className="client-profile__state" role="alert">Saved profile details are unavailable right now. Your client edits are unchanged.</div><div className="client-profile">{contactSection}</div></>;
  if (!profile) return <div className="client-profile client-profile--empty"><div className="client-profile__state client-profile__state--empty">
    <h2>Sync client profile</h2>
    {!isRefreshing ? <p>No saved profile is available yet. Connect to GST Portal to download the client details.</p> : null}
    <button className="pill-button" type="button" onClick={() => void refreshProfile()} disabled={isRefreshing}>
      <RefreshCw size={16} className={isRefreshing ? "client-profile__refresh-spin" : ""} aria-hidden="true" /> {isRefreshing ? "Syncing profile..." : "Sync from GST Portal"}
    </button>
    {refreshMessage ? <p className="client-profile__refresh-message" role="status">{refreshMessage}</p> : null}
  </div>{contactSection}</div>;
  return view === "history"
    ? <ProfileHistory snapshots={history} onBack={onBack} />
    : <ProfileDetails profile={profile} contactPhotos={contactPhotos} contactSection={contactSection} onUseAsContact={useAsContact} onHistory={onHistory} onRefresh={() => void refreshProfile()} isRefreshing={isRefreshing} refreshMessage={refreshMessage} />;
}

function ProfileDetails({ profile, contactPhotos, contactSection, onUseAsContact, onHistory, onRefresh, isRefreshing, refreshMessage }: { profile: ClientProfileSnapshot; contactPhotos: Record<string, string>; contactSection: ReactNode; onUseAsContact: (contact: GroupedContact) => void; onHistory: () => void; onRefresh: () => void; isRefreshing: boolean; refreshMessage: string }) {
  const jurisdiction = selectJurisdiction(profile);
  const promoters = useMemo(() => groupContacts(profile.contacts.promotersPartners), [profile.contacts.promotersPartners]);
  const signatories = useMemo(() => groupContacts(profile.contacts.authorizedSignatories), [profile.contacts.authorizedSignatories]);
  const identity = profile.identity;
  const registrationDate = formatRegistrationDate(identity.registrationDate);
  const principal = [...profile.placesOfBusiness.declared, ...profile.placesOfBusiness.geocoded].find((place) => /principal/i.test(place.type ?? "") && place.address)?.address ?? null;
  const additional = profile.placesOfBusiness.declared.filter((place) => /additional/i.test(place.type ?? "") && place.address);

  return <div className="client-profile client-profile--content-transition">
    <section className="client-profile__identity">
      <div className="client-profile__identity-main"><h2>{identity.legalName || identity.tradeName || "Saved client profile"}</h2>{identity.gstin ? <CopyValue value={identity.gstin} label="Copy GSTIN" className="client-profile__gstin" /> : null}</div>
      <TaxpayerIdentitySummary constitution={identity.constitutionOfBusiness} status={identity.status} registrationDate={registrationDate} />
    </section>

    <ProfileSection title={<>Jurisdictional office {jurisdiction.kind === "Centre" || jurisdiction.kind === "State" ? <span className="client-profile__badge">{jurisdiction.kind}</span> : null}{jurisdiction.kind === "Centre" || jurisdiction.kind === "State" ? <CopyAction value={jurisdictionClipboardText(jurisdiction)} label="Copy jurisdiction" /> : null}</>}>
      {jurisdiction.kind === "missing" ? <p className="client-profile__placeholder">Jurisdictional office not identified</p> : null}
      {jurisdiction.kind === "ambiguous" ? <p className="client-profile__placeholder">Jurisdictional office is ambiguous in the saved profile.</p> : null}
      {jurisdiction.kind === "Centre" || jurisdiction.kind === "State" ? <div className="client-profile__jurisdiction-lines"><strong className="client-profile__office">{jurisdiction.office}</strong>{jurisdiction.parents.map((parent) => <span key={parent}>{parent}</span>)}</div> : null}
    </ProfileSection>

    {contactSection}

    <ProfileSection title="Authorized signatories">
      {signatories.length ? signatories.map((contact) => <ContactCard key={contact.name} contact={contact} compact onUseAsContact={() => onUseAsContact(contact)} />) : <p className="client-profile__placeholder">No authorized signatory details available in saved profile.</p>}
    </ProfileSection>

    <ProfileSection title="Promoters / partners">
      {promoters.length ? promoters.map((contact) => <ContactCard key={contact.name} contact={contact} photoDataUrl={contactPhotos[normalizeContactName(contact.name)]} />) : <p className="client-profile__placeholder">No promoter or partner details are available in the saved profile.</p>}
    </ProfileSection>

    <ProfileSection title="Business details">
      <dl className="client-profile__business-details">
        {identity.tradeName && identity.tradeName !== identity.legalName ? <Detail label="Trade name" value={identity.tradeName} /> : null}
        {identity.taxpayerType ? <Detail label="Taxpayer type" value={identity.taxpayerType} /> : null}
        {identity.constitutionOfBusiness ? <Detail label="Constitution" value={identity.constitutionOfBusiness} /> : null}
        {registrationDate ? <Detail label="Registration date" value={registrationDate} /> : null}
        <Detail label="Principal place" value={principal || "Not captured in saved profile"} />
        {additional.length === 1 ? <Detail label="Additional place" value={additional[0].address!} /> : null}
      </dl>
      {additional.length > 1 ? <details className="client-profile__places">
        <summary><span>Additional places</span><span className="client-profile__places-count">{additional.length}</span><ChevronDown size={14} aria-hidden="true" /></summary>
        <ol>{additional.map((place, index) => <li key={index}><span className="client-profile__place-number">{String(index + 1).padStart(2, "0")}</span><span>{place.address}</span></li>)}</ol>
      </details> : null}
    </ProfileSection>

    <footer className="client-profile__footer">
      <span>Last synced: {formatCapturedAt(profile.collectedAtUtc)}</span>
      <span className="client-profile__footer-actions"><button className="client-profile__link" type="button" onClick={onRefresh} disabled={isRefreshing}><RefreshCw size={12} className={isRefreshing ? "client-profile__refresh-spin" : ""} /> {isRefreshing ? "Refreshing" : "Refresh"}</button><button className="client-profile__link" type="button" onClick={onHistory}>History</button></span>
      {refreshMessage ? <span className="client-profile__refresh-message" role="status">{refreshMessage}</span> : null}
    </footer>
  </div>;
}

function ProfileHistory({ snapshots, onBack }: { snapshots: ClientProfileSnapshot[]; onBack: () => void }) {
  return <div className="client-profile client-profile--content-transition">
    {snapshots.length ? <ol className="client-profile__history-list">
      {snapshots.map((snapshot, index) => <li key={`${snapshot.collectedAtUtc}-${index}`}>
        <strong>Captured</strong><span>{formatCapturedAt(snapshot.collectedAtUtc)}</span>
      </li>)}
    </ol> : <p className="client-profile__placeholder">No saved profile history is available.</p>}
    <footer className="client-profile__footer"><button className="client-profile__link" type="button" onClick={onBack}>Back to profile</button></footer>
  </div>;
}

function ProfileSection({ title, children }: { title: ReactNode; children: ReactNode }) {
  return <section className="client-profile__section"><h3>{title}</h3>{children}</section>;
}

function Detail({ label, value }: { label: string; value: string }) {
  return <><dt>{label}</dt><dd>{value}</dd></>;
}

function ContactCard({ contact, compact = false, photoDataUrl, onUseAsContact }: { contact: GroupedContact; compact?: boolean; photoDataUrl?: string; onUseAsContact?: () => void }) {
  const [expanded, setExpanded] = useState(false);
  const [firstMobile, ...additionalMobiles] = contact.mobiles;
  return <article className={`client-profile__contact ${compact ? "client-profile__contact--compact" : ""}`}>
    <div className="client-profile__contact-body">
      <div className="client-profile__contact-summary">
        <span className="client-profile__contact-name">{photoDataUrl ? <img src={photoDataUrl} alt="" /> : null}<strong>{contact.name}</strong></span>{contact.designation ? <span>{contact.designation}</span> : null}
        {firstMobile ? <ContactValue value={firstMobile} name={contact.name} type="mobile" emails={contact.emails} /> : <span className="client-profile__actions">{contact.emails.map((email) => <ContactLink key={email} href={`mailto:${email}`} label={`Email ${contact.name}: ${email}`}><Mail size={14} /></ContactLink>)}</span>}
        <button className="client-profile__expand" type="button" onClick={() => setExpanded((current) => !current)} aria-expanded={expanded} aria-label={`${expanded ? "Hide" : "Show"} details for ${contact.name}`} title={expanded ? "Hide details" : "Show details"}><ChevronDown size={18} /></button>
      </div>
      {expanded ? <div className="client-profile__contact-details">
        {additionalMobiles.map((mobile) => <ContactValue key={mobile} value={mobile} name={contact.name} type="mobile" />)}
        {contact.emails.map((email) => <ContactValue key={email} value={email} name={contact.name} type="email" />)}
        {contact.address ? <small>{contact.address}</small> : null}
        {onUseAsContact ? <button className="client-profile__link client-profile__contact-choice" type="button" onClick={onUseAsContact}>Use as contact person</button> : null}
      </div> : null}
    </div>
  </article>;
}

function ContactValue({ value, name, type, emails = [] }: { value: string; name: string; type: "mobile" | "email"; emails?: string[] }) {
  const phone = value.replace(/\D/g, "");
  const whatsappPhone = /^\+|^00/.test(value.trim()) ? phone.replace(/^00/, "") : `91${phone}`;
  const directHref = type === "mobile" ? `tel:${phone}` : `mailto:${value}`;
  const directLabel = type === "mobile" ? `Call ${name}` : `Email ${name}`;
  return <div className={`client-profile__contact-value client-profile__contact-value--${type}`}><span><a className="client-profile__contact-direct" href={directHref} aria-label={directLabel} title={directLabel}>{type === "mobile" ? <Phone size={14} /> : <Mail size={14} />}<span>{value}</span></a></span><span className="client-profile__actions">
    <CopyAction value={value} label={`Copy ${type === "mobile" ? "mobile number" : "email"} for ${name}`} />
    {type === "mobile" ? <>
      <ContactLink href={`sms:${phone}`} label={`SMS ${name}`}><MessageSquare size={14} /></ContactLink>
      <ContactLink href={`https://wa.me/${whatsappPhone}`} label={`WhatsApp ${name}`} external><img className="client-profile__whatsapp-icon" src={whatsAppIcon} alt="" /></ContactLink>
      {emails.map((email) => <ContactLink key={email} href={`mailto:${email}`} label={`Email ${name}: ${email}`}><Mail size={14} /></ContactLink>)}
    </> : null}
  </span></div>;
}

function ContactLink({ href, label, external = false, children }: { href: string; label: string; external?: boolean; children: ReactNode }) {
  return <a className="client-profile__action" href={href} aria-label={label} title={label} {...(external ? { target: "_blank", rel: "noreferrer" } : {})}>{children}</a>;
}

function CopyValue({ value, label, className = "" }: { value: string; label: string; className?: string }) {
  return <span className={`client-profile__copy-value ${className}`}><span>{value}</span><CopyAction value={value} label={label} /></span>;
}

function CopyAction({ value, label }: { value: string; label: string }) {
  const [copied, setCopied] = useState(false);
  async function copy() {
    try {
      if (navigator.clipboard?.writeText) await navigator.clipboard.writeText(value);
      else {
        const textarea = document.createElement("textarea");
        textarea.value = value;
        textarea.setAttribute("readonly", "true");
        textarea.style.position = "fixed";
        textarea.style.left = "-9999px";
        document.body.appendChild(textarea);
        textarea.select();
        const copied = document.execCommand("copy");
        document.body.removeChild(textarea);
        if (!copied) throw new Error("Clipboard copy failed.");
      }
      setCopied(true);
      window.setTimeout(() => setCopied(false), 1200);
    } catch { /* Existing profile remains usable if the clipboard is unavailable. */ }
  }
  return <button type="button" className="client-profile__action" onClick={() => void copy()} aria-label={copied ? "Copied" : label} title={copied ? "Copied" : label}>{copied ? <Check size={14} /> : <Copy size={14} />}</button>;
}
