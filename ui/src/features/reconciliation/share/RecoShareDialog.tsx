import { useEffect, useMemo, useState, type KeyboardEvent } from "react";
import { createPortal } from "react-dom";
import { AtSign, Check, ChevronLeft, ChevronRight, Copy, Heading, Moon, Sun, X } from "lucide-react";
import { useModalAccessibility } from "../../../shared/hooks/useModalAccessibility";
import { saveContactPerson, fetchContactPerson } from "../../clients/contactPersonApi";
import { loadShare, renderShare, type ShareFinding, type ShareMessage, type SharePerson, type ShareRecipient, type ShareRender, type ShareRenderOptions, type ShareSession, type ShareSource } from "./shareApi";
import { copyShareHtml, copyShareImage, copyShareText } from "./shareClipboard";
import { appImageTheme, sharePaletteStyle, themeLetterHtml, type ShareImageTheme } from "./shareImageTheme";
import { LetterPreview, ShareEditToggle, applyLetterEdits, cleanLetterHtml, pastePlainText, type ShareEdit } from "./SharePreview";
import { DEFAULT_SHARE_COLUMNS, SHARE_COLUMNS, SHARE_FINDINGS, copySignature, currentShareRender, letterPlainText, sectionSummary, shareRenderKey, toggleShareColumn, toggleShareFinding, whatsAppSegments, type ShareColumnKey } from "./shareState";
import "../../../styles/purchase-modal-shell.css";
import "../../../styles/purchase-reco-buttons.css";
import "../../../styles/reco-share.css";

type Props = { source: ShareSource; gstinFolder: string; baseDir: string; clientId?: string; onClose: () => void };
type Mode = "text" | "image" | "html";
const MODE_LABELS: Record<Mode, string> = { text: "Text", image: "Image", html: "HTML" };
const COPIED_NOTES: Record<Mode, string> = { text: "Copied", image: "Image copied", html: "HTML copied" };
const RENDER_DELAY_MS = 150;
const EMPTY_PERSON: SharePerson = { salutation: "", name: "" };

export function RecoShareDialog({ source, gstinFolder, baseDir, clientId, onClose }: Props) {
  const modalRef = useModalAccessibility<HTMLElement>({ onClose });
  const [session, setSession] = useState<ShareSession | null>(null);
  const [loadError, setLoadError] = useState("");
  const [findings, setFindings] = useState<ShareFinding[]>(["books_only"]);
  const listKey = findings.join("+");
  const [recipient, setRecipient] = useState<ShareRecipient>("client");
  const [columns, setColumns] = useState(DEFAULT_SHARE_COLUMNS);
  const [mode, setMode] = useState<Mode>("text");
  const [header, setHeader] = useState(false);
  const [includeCompliance, setIncludeCompliance] = useState(true);
  const [opening, setOpening] = useState("Dear");
  const [imageTheme, setImageTheme] = useState<ShareImageTheme>(appImageTheme);
  const [client, setClient] = useState<SharePerson>(EMPTY_PERSON);
  const [overrides, setOverrides] = useState<Record<number, SharePerson>>({});
  const [supplierIndex, setSupplierIndex] = useState(0);
  const [render, setRender] = useState<(ShareRender & { key: string; scope: string }) | null>(null);
  const [pending, setPending] = useState(true);
  const [feedback, setFeedback] = useState<{ text: string; error: boolean }>({ text: "", error: false });
  const [busy, setBusy] = useState(false);
  const [copied, setCopied] = useState<Record<string, string>>({});
  const [editing, setEditing] = useState(false);
  const [edits, setEdits] = useState<Record<string, ShareEdit>>({});
  const [undoCount, setUndoCount] = useState(0);

  useEffect(() => {
    let active = true;
    void loadShare(source, gstinFolder, baseDir).then((loaded) => {
      if (!active) return;
      setSession(loaded);
      if (loaded.clientContact) setClient({ salutation: loaded.clientContact.salutation, name: loaded.clientContact.name });
      if (!loaded.findings.books_only.count && loaded.findings.two_b_only.count) setFindings(["two_b_only"]);
    }).catch((error: unknown) => { if (active) setLoadError(error instanceof Error ? error.message : "Could not open the reconciliation workbook."); });
    return () => { active = false; };
  }, [source, gstinFolder, baseDir]);

  const token = session?.token;
  const findingError = findings.map((key) => session?.findings[key].error ?? "").find(Boolean) ?? "";
  const request = useMemo<ShareRenderOptions | null>(() => token && !findingError
    ? { token, findings, recipient, columns: columns[recipient], header, includeCompliance, opening, client, overrides }
    : null, [token, findingError, findings, recipient, columns, header, includeCompliance, opening, client, overrides]);
  const requestKey = request ? shareRenderKey(request) : "";
  const scope = `${listKey}:${recipient}`;

  useEffect(() => {
    if (!request) return;
    setPending(true);
    const controller = new AbortController();
    const timer = window.setTimeout(() => {
      void renderShare(request, controller.signal)
        .then((next) => { if (!controller.signal.aborted) { setRender({ ...next, key: requestKey, scope }); setPending(false); } })
        .catch((error: unknown) => {
          if (controller.signal.aborted) return;
          setPending(false);
          setFeedback({ text: error instanceof Error ? error.message : "Could not prepare the message.", error: true });
        });
    }, RENDER_DELAY_MS);
    return () => { window.clearTimeout(timer); controller.abort(); };
  }, [request, requestKey, scope]);

  const current = render?.scope === scope ? render : null;
  const canCopy = Boolean(currentShareRender(current, requestKey)) && !pending && !busy;
  const messages = current?.messages ?? [];
  const index = recipient === "supplier" ? Math.min(supplierIndex, Math.max(0, messages.length - 1)) : 0;
  const message: ShareMessage | undefined = messages[index];
  const showCompliance = recipient === "supplier" && message?.sections.some((section) => section.finding === "books_only");
  const copyKey = (at: number) => `${listKey}:${recipient}:${at}`;
  const person = recipient === "supplier" ? overrides[index] ?? EMPTY_PERSON : client;
  const baseOf = (target: ShareMessage) => `${target.body}\u0000${target.html}`;
  // Edits apply only to the exact message they were made on; changed options regenerate it.
  const editFor = (target: ShareMessage | undefined, at: number) => {
    const edit = target ? edits[copyKey(at)] : undefined;
    return edit && target && edit.base === baseOf(target) ? edit : undefined;
  };
  const effective = (target: ShareMessage, at: number) => {
    const edit = editFor(target, at);
    const letterHtml = edit?.letterHtml ? cleanLetterHtml(edit.letterHtml) : target.html;
    return { body: edit?.text ?? target.body, html: letterHtml, document: applyLetterEdits(target.document, edit?.letterHtml) };
  };
  const currentEdit = editFor(message, index);
  const updateEdit = (change: Partial<ShareEdit>) => {
    if (!message) return;
    const key = copyKey(index);
    setEdits((all) => ({ ...all, [key]: { ...(all[key]?.base === baseOf(message) ? all[key] : {}), ...change, base: baseOf(message) } }));
  };

  useEffect(() => {
    // Drop edits whose message has since changed, and say so once.
    if (!message) return;
    const edit = edits[copyKey(index)];
    if (edit && edit.base !== baseOf(message)) {
      setEdits((all) => { const next = { ...all }; delete next[copyKey(index)]; return next; });
      setFeedback({ text: "Edits cleared because the message changed", error: false });
    }
  }, [message]); // eslint-disable-line react-hooks/exhaustive-deps -- runs when the generated message changes

  const copyMessage = async (target: ShareMessage | undefined, at: number) => {
    if (!target || !canCopy) return;
    setBusy(true);
    setFeedback({ text: "", error: false });
    try {
      const output = effective(target, at);
      if (mode === "image") await copyShareImage(output.document, imageTheme);
      // The plain-text fallback follows the edited letter, never the WhatsApp message or its edits.
      else if (mode === "html") await copyShareHtml(themeLetterHtml(output.html, imageTheme), letterPlainText(output.document));
      else await copyShareText(output.body);
      setCopied((current) => ({ ...current, [copyKey(at)]: copySignature(mode, output) }));
      setFeedback({ text: COPIED_NOTES[mode], error: false });
    } catch (error) {
      setFeedback({ text: error instanceof Error ? error.message : "Could not copy.", error: true });
    } finally { setBusy(false); }
  };

  const navigate = (next: number, copy = false) => {
    if (recipient !== "supplier" || busy || next < 0 || next >= messages.length) return;
    setSupplierIndex(next);
    setFeedback({ text: "", error: false });
    if (copy) void copyMessage(messages[next], next);
  };

  const onKeyDown = (event: KeyboardEvent<HTMLElement>) => {
    const typing = event.target instanceof HTMLElement && (event.target.matches("input, textarea, select") || event.target.isContentEditable);
    if (typing || event.altKey || event.shiftKey) return;
    const ctrl = event.ctrlKey || event.metaKey;
    if (event.key === "ArrowRight" || event.key === "ArrowLeft") {
      if (recipient !== "supplier") return;
      event.preventDefault();
      navigate(index + (event.key === "ArrowRight" ? 1 : -1), ctrl);
    } else if (ctrl && event.key.toLowerCase() === "c" && !window.getSelection()?.toString()) {
      event.preventDefault();
      void copyMessage(message, index);
    }
  };

  const editPerson = (field: keyof SharePerson, value: string) => {
    if (recipient === "supplier") setOverrides((current) => ({ ...current, [index]: { ...(current[index] ?? EMPTY_PERSON), [field]: value } }));
    else setClient((current) => ({ ...current, [field]: value }));
  };

  const saveAsContact = async () => {
    if (!clientId || !client.name.trim()) return;
    try {
      const saved = await fetchContactPerson(clientId);
      const samePerson = saved && saved.name.trim().toLowerCase() === client.name.trim().toLowerCase();
      await saveContactPerson(clientId, { salutation: client.salutation, name: client.name, mobile: samePerson ? saved.mobile : "", email: samePerson ? saved.email : "", source: samePerson ? saved.source : "Entered in Share" });
      setSession((current) => current && { ...current, clientContact: { ...client, source: "Saved contact person" } });
      setFeedback({ text: "Saved as the client's contact person", error: false });
    } catch (error) {
      setFeedback({ text: error instanceof Error ? error.message : "Could not save the contact person.", error: true });
    }
  };

  const contactSource = useMemo(() => {
    const saved = session?.clientContact;
    if (!saved) return client.name.trim() ? "For this reconciliation only" : "No saved contact person";
    return saved.name === client.name && saved.salutation === client.salutation ? saved.source : "Edited for this reconciliation";
  }, [session, client]);

  // Compare with what was copied: the message with its edits, as copyMessage signed it.
  const isCopied = (at: number) => Boolean(messages[at]) && copied[copyKey(at)] === copySignature(mode, effective(messages[at], at));

  return createPortal(
    <div className="purchase-modal-backdrop">
      <section ref={modalRef} className="purchase-modal reco-share" role="dialog" aria-modal="true" aria-labelledby="reco-share-title" tabIndex={-1} onKeyDown={onKeyDown}>
        <header className="purchase-modal__header reco-share__header">
          <h2 id="reco-share-title">Share</h2>
          <span className="reco-share__muted">{session?.fileName}</span>
          <button className="purchase-modal__close" type="button" aria-label="Close Share" onClick={onClose}><X size={18} aria-hidden="true" /></button>
        </header>
        <div className="purchase-modal__body reco-share__body">
          {loadError ? <p className="purchase-inline-error" role="alert">{loadError}</p> : null}
          {!session && !loadError ? <p className="reco-share__muted" aria-live="polite">Reading the reconciliation workbook…</p> : null}
          {session ? <>
            <div className="reco-share__row">
              <div className="reco-share__seg" role="group" aria-label="Lists to share">
                {SHARE_FINDINGS.map(({ key, label }) => <button key={key} type="button" aria-pressed={findings.includes(key)} disabled={Boolean(session.findings[key].error)} title={session.findings[key].error || undefined} onClick={() => { setFindings((current) => toggleShareFinding(current, key)); setSupplierIndex(0); setOverrides({}); }}>{findings.includes(key) ? <Check size={13} aria-hidden="true" className="reco-share__mode-icon" /> : null}{label} <span className="reco-share__count">{session.findings[key].count}</span></button>)}
              </div>
              <div className="reco-share__seg" role="group" aria-label="Recipient">
                {(["client", "supplier"] as ShareRecipient[]).map((key) => <button key={key} type="button" aria-pressed={recipient === key} onClick={() => { setRecipient(key); setFeedback({ text: "", error: false }); }}>{key === "client" ? "Client" : "Suppliers"}</button>)}
              </div>
            </div>
            {findingError ? <p className="purchase-inline-error">{findingError}</p> : null}
            {recipient === "supplier" && messages.length ? <div className="reco-share__nav">
              <div className="reco-share__progress" aria-label="Supplier progress">
                {messages.map((item, at) => <button key={at} type="button" className={`${at === index ? "is-active" : ""} ${isCopied(at) ? "is-copied" : ""}`} aria-label={`Supplier ${at + 1}${isCopied(at) ? ", copied" : ""}`} onClick={() => navigate(at)} />)}
              </div>
              <div className="reco-share__nav-row">
                <button type="button" className="reco-share__icon" aria-label="Previous supplier" disabled={index === 0} onClick={() => navigate(index - 1)}><ChevronLeft size={18} /></button>
                <span className="reco-share__nav-text"><strong className="u-tabular-nums">{index + 1}/{messages.length}</strong> · <span title={message?.supplier}>{message?.supplier || "Supplier without name"}</span> · {message && message.sections.length > 1 ? sectionSummary(message.sections) : <>{message?.count} {message?.count === 1 ? "document" : "documents"}</>}{message?.gstTotal ? <> · GST <span className="u-tabular-nums">{message.gstTotal}</span></> : null}{isCopied(index) ? <Check size={14} className="reco-share__copied-mark" aria-label="Copied" /> : null}</span>
                <button type="button" className="reco-share__icon" aria-label="Next supplier" disabled={index >= messages.length - 1} onClick={() => navigate(index + 1)}><ChevronRight size={18} /></button>
              </div>
            </div> : null}
            <div className="reco-share__recipient">
              <div className="reco-share__recipient-head">
                {recipient === "client" ? <span className="reco-share__muted">{contactSource}</span> : null}
                {recipient === "client" && clientId && client.name.trim() && contactSource !== "Saved contact person" ? <button type="button" className="reco-share__link" onClick={() => void saveAsContact()}>Save as contact person</button> : null}
              </div>
              <div className="reco-share__greeting" role="group" aria-label="Greeting">
                <input className="reco-share__greeting-word" aria-label="Greeting word" value={opening} placeholder="Dear" maxLength={20} onChange={(event) => setOpening(event.target.value)} />
                <input className="reco-share__greeting-salutation" aria-label="Salutation" value={person.salutation} placeholder="Mr. / Ms." maxLength={30} onChange={(event) => editPerson("salutation", event.target.value)} />
                <input className="reco-share__greeting-name" aria-label={recipient === "client" ? "Contact person" : "Name"} value={person.name} placeholder={recipient === "client" ? "Sir/Madam" : message?.supplier || "Supplier name"} maxLength={120} onChange={(event) => editPerson("name", event.target.value)} />
              </div>
            </div>
            <div className="reco-share__chips" role="group" aria-label="Columns">
              <span className="reco-share__muted">Columns</span>
              {SHARE_COLUMNS.map((column) => <button key={column.key} type="button" aria-pressed={columns[recipient].includes(column.key)} onClick={() => setColumns((current) => ({ ...current, [recipient]: toggleShareColumn(current[recipient], column.key as ShareColumnKey) }))}>{columns[recipient].includes(column.key) ? <Check size={13} aria-hidden="true" /> : null}{column.label}</button>)}
            </div>
            <div className="reco-share__row">
              <div className="reco-share__seg" role="group" aria-label="Output format">
                {(Object.keys(MODE_LABELS) as Mode[]).map((key) => <button key={key} type="button" aria-pressed={mode === key} onClick={() => { setMode(key); setFeedback({ text: "", error: false }); }}>{key === "html" ? <AtSign size={14} aria-hidden="true" className="reco-share__mode-icon" /> : null}{MODE_LABELS[key]}</button>)}
              </div>
              <div className="reco-share__options">
                {mode !== "text" ? <div className="reco-share__seg reco-share__seg--icons" role="group" aria-label="Letter theme">
                  {(["light", "dark"] as ShareImageTheme[]).map((key) => <button key={key} type="button" aria-pressed={imageTheme === key} aria-label={key === "light" ? "Light theme" : "Dark theme"} title={key === "light" ? "Light theme" : "Dark theme"} onClick={() => setImageTheme(key)}>{key === "light" ? <Sun size={15} aria-hidden="true" /> : <Moon size={15} aria-hidden="true" />}</button>)}
                </div> : null}
                <div className="reco-share__seg" role="group" aria-label="Header">
                  <button type="button" aria-pressed={header} onClick={() => setHeader((current) => !current)}><Heading size={15} aria-hidden="true" className="reco-share__mode-icon" />Header</button>
                </div>
                <ShareEditToggle editing={editing} disabled={!message || pending} edited={Boolean(currentEdit && (mode === "text" ? currentEdit.text !== undefined : currentEdit.letterHtml !== undefined))} onChange={setEditing} onUndo={() => { updateEdit(mode === "text" ? { text: undefined } : { letterHtml: undefined }); setUndoCount((count) => count + 1); }} />
              </div>
            </div>
            <div className={`reco-share__preview${mode !== "text" ? " reco-share__preview--paper reco-share__preview--themed" : ""}${pending ? " is-pending" : ""}`} style={mode === "text" ? undefined : sharePaletteStyle(imageTheme)} aria-live="polite" aria-busy={pending}>
              {!message ? <p className="reco-share__muted">{pending ? "Preparing…" : "No documents in this list."}</p>
                : mode !== "text" ? <LetterPreview key={`${copyKey(index)}:${baseOf(message)}:${undoCount}`} html={currentEdit?.letterHtml ?? message.html} editable={editing} onEdit={(letterHtml) => updateEdit({ letterHtml })} />
                : editing ? <textarea className="reco-share__editor" aria-label="Edit message text" value={currentEdit?.text ?? message.body} onChange={(event) => updateEdit({ text: event.target.value })} onPaste={(event) => { event.preventDefault(); const value = event.clipboardData.getData("text/plain"); const area = event.currentTarget; area.setRangeText(value, area.selectionStart, area.selectionEnd, "end"); updateEdit({ text: area.value }); }} />
                : (currentEdit?.text ?? message.body).split("\n").map((line, at) => <p key={at}>{whatsAppSegments(line).map((part, key) => part.bold ? <strong key={key}>{part.text}</strong> : <span key={key}>{part.text}</span>)}{line ? null : " "}</p>)}
            </div>
            {current?.warnings.length ? <ul className="reco-share__warnings">{current.warnings.map((warning) => <li key={warning}>{warning}</li>)}</ul> : null}
          </> : null}
        </div>
        <footer className="purchase-modal__footer reco-share__footer">
          <div className="reco-share__keys"><kbd>Ctrl+C</kbd> Copy{recipient === "supplier" ? <> <kbd>←</kbd><kbd>→</kbd> Move <kbd>Ctrl+→</kbd> Next and copy</> : null} <kbd>Esc</kbd> Close</div>
          {showCompliance && <label className="purchase-check reco-share__compliance" title="Include the payment and compliance paragraph">
            <input type="checkbox" checked={includeCompliance} disabled={busy} onChange={(event) => {
              setIncludeCompliance(event.target.checked);
              setFeedback({ text: "", error: false });
            }} />
            <span>2 way street!</span>
          </label>}
          <span className={`reco-share__toast${feedback.error ? " is-error" : ""}`} role="status">{feedback.text}</span>
          <button type="button" className="purchase-button purchase-button--primary" disabled={!message || !canCopy} onClick={() => void copyMessage(message, index)}><Copy size={16} aria-hidden="true" /> {busy ? "Copying…" : "Copy"}</button>
        </footer>
      </section>
    </div>,
    document.body,
  );
}
