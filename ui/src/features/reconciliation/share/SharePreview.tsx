import { useEffect, useLayoutEffect, useRef, type ClipboardEvent } from "react";
import { Lock, Pencil } from "lucide-react";
import type { ShareDocument } from "./shareApi";

/** Session-only edits for one message, tied to the generated text they were made on. */
export type ShareEdit = { base: string; text?: string; letterHtml?: string };

const EDITABLE = "[data-part]";

/** Paste as plain text so outside formatting never enters a letter. */
export function pastePlainText(event: ClipboardEvent<HTMLElement>): void {
  event.preventDefault();
  document.execCommand("insertText", false, event.clipboardData.getData("text/plain"));
}

/** The edited letter without editing attributes, ready to copy as email HTML. */
export function cleanLetterHtml(html: string): string {
  const root = new DOMParser().parseFromString(`<div>${html}</div>`, "text/html").body.firstElementChild!;
  root.querySelectorAll("[contenteditable]").forEach((node) => node.removeAttribute("contenteditable"));
  return root.innerHTML;
}

/** Apply edited sentences to the structured letter the image is drawn from. Tables are never edited. */
export function applyLetterEdits(document: ShareDocument, html: string | undefined): ShareDocument {
  if (!html) return document;
  const parts = new Map<string, string>();
  new DOMParser().parseFromString(`<div>${html}</div>`, "text/html").querySelectorAll(EDITABLE)
    .forEach((node) => parts.set(node.getAttribute("data-part") ?? "", (node.textContent ?? "").trim()));
  const pick = (key: string, fallback: string) => parts.get(key) ?? fallback;
  return {
    ...document,
    header: pick("header", document.header),
    subheader: pick("subheader", document.subheader),
    greeting: pick("greeting", document.greeting),
    introduction: pick("introduction", document.introduction),
    paragraphs: document.paragraphs.map((paragraph, at) => ({ ...paragraph, text: pick(`p${at}`, paragraph.text) })),
    // Section parts are keyed by list (books_only-title, two_b_only-intro, mismatch-p0), never by position.
    sections: document.sections?.map((section) => ({
      ...section,
      title: pick(`${section.key}-title`, section.title),
      introduction: pick(`${section.key}-intro`, section.introduction),
      paragraphs: section.paragraphs.map((paragraph, at) => ({ ...paragraph, text: pick(`${section.key}-p${at}`, paragraph.text) })),
    })),
  };
}

type LetterProps = { html: string; editable: boolean; onEdit: (html: string) => void };

/** Letter preview for HTML and Image. The DOM is owned here so typing never resets the caret. */
export function LetterPreview({ html, editable, onEdit }: LetterProps) {
  const ref = useRef<HTMLDivElement>(null);
  useLayoutEffect(() => { if (ref.current) ref.current.innerHTML = html; }, []); // eslint-disable-line react-hooks/exhaustive-deps -- remounted by key
  useEffect(() => {
    ref.current?.querySelectorAll<HTMLElement>(EDITABLE).forEach((node) => { node.contentEditable = editable ? "true" : "false"; });
  }, [editable]);
  return <div ref={ref} className={`reco-share__letter${editable ? " is-editing" : ""}`} onInput={() => ref.current && onEdit(ref.current.innerHTML)} onPaste={pastePlainText} />;
}

type ToggleProps = { editing: boolean; disabled: boolean; edited: boolean; onChange: (editing: boolean) => void; onUndo: () => void };

export function ShareEditToggle({ editing, disabled, edited, onChange, onUndo }: ToggleProps) {
  return (
    <div className="reco-share__edit-tools">
      {edited ? <button type="button" className="reco-share__link" onClick={onUndo}>Undo edits</button> : null}
      <div className="reco-share__seg reco-share__seg--icons" role="group" aria-label="Preview editing">
        <button type="button" aria-pressed={!editing} aria-label="Lock preview" title="Lock preview" onClick={() => onChange(false)}><Lock size={15} aria-hidden="true" /></button>
        <button type="button" aria-pressed={editing} aria-label="Edit preview" title="Edit preview" disabled={disabled} onClick={() => onChange(true)}><Pencil size={15} aria-hidden="true" /></button>
      </div>
    </div>
  );
}
