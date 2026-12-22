import { Fragment, useCallback, useEffect, useRef, useState, type ReactNode } from "react";
import { ChevronRight, CircleAlert, FolderOpen, LoaderCircle, Sparkles } from "lucide-react";
import { FileSelector } from "../../shared/components/FileSelector";
import { GoldDustBackdrop } from "../../shared/components/GoldDustBackdrop";
import { isTauri, pickNativeFile } from "../../lib/native";
import { useGstr9Workbook } from "./useGstr9Workbook";
import { useGstr9CardDrop } from "./useGstr9CardDrop";
import { Gstr9FilesPanel } from "./Gstr9FilesPanel";
import "../../styles/welcome-screen.css";
import "../../styles/workflow-activity.css";
import "./gstr9-workbook-preview.css";

const SOURCES = ["System-computed PDF", "Draft GSTR-9 PDF"] as const;
const TABLE8A_LABEL = "Table 8A Excel (optional)";
const TABLE8A_INTRO_LABEL = "Table 8A Excel/Zip";
const TABLE8A_EXTENSIONS = ["xlsx", "zip"];
const TABLE2B_LABEL = "GSTR-2B JSON (optional)";
const TABLE2B_INTRO_LABEL = "GSTR-2B JSONs";
const TABLE2B_EXTENSIONS = ["json"];
/** From this many files, a multi-file box shows "N files" and opens its list in the card. */
const SUMMARY_FROM = 2;
/** Endings that tell the two PDFs apart stay visible when a name is cut. */
const PDF_ENDINGS = ["_system_computed.pdf", "_draft.pdf"];
const KEPT_TAIL_CHARS = 16;
const ENTRANCE_DURATION_MS = 2600;
const REDUCED_MOTION_ENTRANCE_DURATION_MS = 250;

type ListBox = "table8a" | "table2b";
type RevealOrigin = { x: number; y: number; scale: number };
const CENTERED_REVEAL_ORIGIN: RevealOrigin = { x: 0, y: 0, scale: 1 };

function middleCut({ label }: { label: string }) {
  const ending = PDF_ENDINGS.find((item) => label.toLowerCase().endsWith(item));
  const split = Math.max(0, label.length - (ending?.length ?? KEPT_TAIL_CHARS));
  return <span className="gstr9-preview__cut" title={label}>{split > 0 && <span>{label.slice(0, split)}</span>}<span>{label.slice(split)}</span></span>;
}
const EXPLORE_HINT_DELAY_MS = 4000;
const AUTO_REVEAL_DELAY_MS = 63_000;

/** Account-independent workbook entry before normal app setup. */
export function Gstr9WorkbookScreen({ onStartApp, onOpenApp }: { onStartApp: () => void; onOpenApp: () => void }) {
  const workbook = useGstr9Workbook();
  const { files, busy, create } = workbook;
  const [hintVisible, setHintVisible] = useState(false);
  // A message takes the hint's place in the shared slot under Generate.
  const hintShown = hintVisible && !workbook.message;
  useEffect(() => {
    const timer = window.setTimeout(() => setHintVisible(true), EXPLORE_HINT_DELAY_MS);
    return () => window.clearTimeout(timer);
  }, []);
  const autoOpenTimer = useRef<number | undefined>(undefined);
  const cancelAutoOpen = useCallback(() => {
    window.clearTimeout(autoOpenTimer.current);
  }, []);
  const fRef = useRef<HTMLElement>(null);
  const [origin, setOrigin] = useState(CENTERED_REVEAL_ORIGIN);
  const [entering, setEntering] = useState(false);
  const startReveal = useCallback(() => {
    cancelAutoOpen();
    const rect = fRef.current?.getBoundingClientRect();
    if (rect) setOrigin({ x: rect.left + rect.width / 2 - window.innerWidth / 2, y: rect.top + rect.height / 2 - window.innerHeight / 2, scale: rect.height / Math.min(120, Math.max(48, window.innerWidth * .1)) });
    onStartApp();
    setEntering(true);
  }, [cancelAutoOpen, onStartApp]);
  useEffect(() => {
    autoOpenTimer.current = window.setTimeout(startReveal, AUTO_REVEAL_DELAY_MS);
    return cancelAutoOpen;
  }, [cancelAutoOpen, startReveal]);
  function explore() {
    if (!busy && !entering) startReveal();
  }
  const cardDrop = useGstr9CardDrop(workbook.addSorted, workbook.setMessage, busy || entering);
  useEffect(() => {
    function keydown(event: KeyboardEvent) {
      const key = event.key.toLowerCase();
      if (event.repeat || event.ctrlKey || event.metaKey || event.altKey || (key !== "f" && key !== "e")) return;
      if (event.target instanceof Element && event.target.closest("input, textarea, select, [contenteditable], [role=dialog]")) return;
      event.preventDefault();
      if (key === "e") {
        cancelAutoOpen();
        if (!busy && !entering) void create(true);
      } else explore();
    }
    window.addEventListener("keydown", keydown);
    return () => window.removeEventListener("keydown", keydown);
  }, [busy, entering, files]);
  return <main className={`welcome-screen gstr9-preview${entering ? " gstr9-preview--entering" : ""}`}>
    <GoldDustBackdrop className="welcome-screen__dust" showCenterGlow={false} />
    <div className="gstr9-preview__layout" onPointerDownCapture={cancelAutoOpen} onClickCapture={cancelAutoOpen}
      onDragEnterCapture={cancelAutoOpen} onPasteCapture={cancelAutoOpen} onKeyDownCapture={(event) => {
        if (!event.altKey && !event.ctrlKey && !event.metaKey && ["Tab", "Enter", " "].includes(event.key)) cancelAutoOpen();
      }}>
    <section className="welcome-card" aria-labelledby="gstr9-title" {...cardDrop.handlers}>
      {cardDrop.dragging && <div className="gstr9-preview__drop" aria-hidden="true">
        <b>Drop files to sort them</b><span>PDF to the GSTR-9 boxes</span><span>.xlsx or .zip to Table 8A</span><span>.json to GSTR-2B</span>
      </div>}
      <h1 id="gstr9-title" className="gstr9-preview__title">GSTR 9 &amp; 9C <Sparkles aria-hidden="true" strokeWidth={2.5} /></h1>
      <p className="welcome-card__intro">FY 2025-26</p>
      <div className="welcome-card__form">
        <Gstr9WorkbookForm workbook={workbook} intro disabled={entering} status={
          <div className={`entrance entrance--delayed${hintVisible ? " is-visible" : ""}`} aria-hidden={!hintShown}>
            <span>Press</span>
            <button type="button" onClick={explore} disabled={entering || busy} tabIndex={hintShown ? undefined : -1} aria-label="Explore Fulminate"><kbd ref={fRef}>F</kbd></button>
            <span>to explore</span>
          </div>} />
      </div>
    </section>
    </div>
    {entering && <FulminateReveal origin={origin} onOpenApp={onOpenApp} />}
  </main>;
}

export function FulminateReveal({ origin = CENTERED_REVEAL_ORIGIN, onOpenApp }: { origin?: RevealOrigin; onOpenApp: () => void }) {
  useEffect(() => {
    const reduced = window.matchMedia("(prefers-reduced-motion: reduce)").matches;
    const timer = window.setTimeout(onOpenApp, reduced ? REDUCED_MOTION_ENTRANCE_DURATION_MS : ENTRANCE_DURATION_MS);
    return () => window.clearTimeout(timer);
  }, [onOpenApp]);

  return <div className="reveal" style={{ "--f-x": `${origin.x}px`, "--f-y": `${origin.y}px`, "--f-scale": origin.scale, "--fire": 1.55 } as React.CSSProperties} role="status" aria-label="Opening Fulminate">
    <div className="reveal__lift" aria-hidden="true" />
    <div className="reveal__sunshine" aria-hidden="true" />
    <div className="reveal__halo" aria-hidden="true" />
    <div className="reveal__wave" aria-hidden="true" />
    <div className="reveal__match" aria-hidden="true">
      <div className="reveal__fire-core">
        <span className="reveal__spark" /><span className="reveal__flame" /><span className="reveal__flame-inner" />
        {[1, 2, 3, 4, 5].map((number) => <span key={number} className={`reveal__ember reveal__ember--${number}`} />)}
      </div>
      <span className="reveal__stick" />
    </div>
    <div className="reveal__word" aria-hidden="true"><span className="reveal__f">F</span><span className="reveal__rest">ulminate</span></div>
  </div>;
}

export function Gstr9WorkbookForm({ workbook, intro = false, disabled = false, status }: {
  workbook: ReturnType<typeof useGstr9Workbook>;
  intro?: boolean;
  disabled?: boolean;
  /** Intro only: shown in the message slot under Generate while there is no message. */
  status?: ReactNode;
}) {
  const { files, select, selectMany, eightA, addEightA, removeEightA, clearEightA, twoB, addTwoB, removeTwoB, clearTwoB, message, messageIsError, setMessage, busy, create } = workbook;
  const browseIcon = intro ? <FolderOpen aria-hidden="true" /> : undefined;
  const [openBox, setOpenBox] = useState<ListBox | null>(null);
  const returnTo = useRef<ListBox | null>(null);
  const boxRefs = useRef<Partial<Record<ListBox, HTMLDivElement | null>>>({});
  const closeBox = useCallback(() => setOpenBox((box) => {
    if (box) returnTo.current = box;
    return null;
  }), []);
  // Back on the form, focus returns to the box the list came from.
  useEffect(() => {
    if (openBox || !returnTo.current) return;
    const box = boxRefs.current[returnTo.current];
    returnTo.current = null;
    box?.querySelector<HTMLElement>(".file-selector__summary, .file-selector__dropzone")?.focus();
  }, [openBox]);
  const summary = (box: ListBox) => intro ? { summaryFrom: SUMMARY_FROM, summaryExpanded: openBox === box, onOpenSummary: () => setOpenBox(box) } : {};
  const table8aLabel = intro ? TABLE8A_INTRO_LABEL : TABLE8A_LABEL;
  const table2bLabel = intro ? TABLE2B_INTRO_LABEL : TABLE2B_LABEL;
  const fields: { label: string; required: boolean; box?: ListBox; selector: ReactNode }[] = [
    ...SOURCES.map((label, index) => ({ label, required: true, selector:
      <FileSelector ariaLabel={label} accept=".pdf" allowedExtensions={["pdf"]} compactTabOrder={intro} autoFocus={index === 0} showTooltips={!intro} multiple multiline={false}
        renderFileLabel={intro ? middleCut : undefined}
        files={files[index] ? [files[index]] : []} placeholder="Paste/Drop here" browseLabel="Browse" browseIcon={browseIcon} required={intro} disabled={busy || disabled}
        onBrowse={async () => {
          if (!isTauri()) return false;
          const path = await pickNativeFile({ title: label, extensions: ["pdf"], filterName: "PDF files", multiple: true });
          if (path) selectMany(index, (Array.isArray(path) ? path : [path]).map((id) => ({ id, label: id.split(/[\/]/).pop() ?? id })));
          return true;
        }}
        onUploadFiles={async (uploads) => selectMany(index, uploads.map((file) => ({ id: file.name, label: file.name, file })))}
        onSelectExistingPath={async (path) => {
          const paths = path.split(/\r?\n/).map((part) => part.trim().replace(/^"|"$/g, "")).filter(Boolean);
          if (paths.some((id) => !id.toLowerCase().endsWith(".pdf"))) { setMessage("Select PDF files only."); return; }
          selectMany(index, paths.map((id) => ({ id, label: id.split(/[\/]/).pop() ?? id })));
        }}
        onRemoveFile={() => select(index)}
        onError={setMessage} /> })),
    { label: table8aLabel, required: false, box: "table8a", selector:
      <FileSelector ariaLabel={table8aLabel} accept=".xlsx,.zip" allowedExtensions={TABLE8A_EXTENSIONS} compactTabOrder={intro} showTooltips={!intro} multiple multiline={false} {...summary("table8a")}
        files={eightA} placeholder="Paste/Drop here" browseLabel="Browse" browseIcon={browseIcon} disabled={busy || disabled}
        onBrowse={async () => {
          if (!isTauri()) return false;
          const path = await pickNativeFile({ title: TABLE8A_LABEL, extensions: TABLE8A_EXTENSIONS, filterName: "Table 8A Excel or ZIP", multiple: true });
          if (path) addEightA((Array.isArray(path) ? path : [path]).map((id) => ({ id, label: id.split(/[\/]/).pop() ?? id })));
          return true;
        }}
        onUploadFiles={async (uploads) => addEightA(uploads.map((file) => ({ id: `upload:${file.name}:${file.size}:${file.lastModified}`, label: file.name, file })))}
        onSelectExistingPath={async (path) => {
          const paths = path.split(/\r?\n/).map((part) => part.trim().replace(/^"|"$/g, "")).filter(Boolean);
          if (paths.some((id) => !/\.(xlsx|zip)$/i.test(id))) { setMessage("Select Table 8A Excel (.xlsx) or ZIP files only."); return; }
          addEightA(paths.map((id) => ({ id, label: id.split(/[\/]/).pop() ?? id })));
        }}
        onRemoveFile={removeEightA}
        onError={setMessage} /> },
    { label: table2bLabel, required: false, box: "table2b", selector:
      <FileSelector ariaLabel={table2bLabel} accept=".json" allowedExtensions={TABLE2B_EXTENSIONS} compactTabOrder={intro} showTooltips={!intro} multiple multiline={false} {...summary("table2b")}
        files={twoB} placeholder="Apr 2025 to Oct 2026" browseLabel="Browse" browseIcon={browseIcon} disabled={busy || disabled}
        onBrowse={async () => {
          if (!isTauri()) return false;
          const path = await pickNativeFile({ title: TABLE2B_LABEL, extensions: TABLE2B_EXTENSIONS, filterName: "GSTR-2B JSON", multiple: true });
          if (path) addTwoB((Array.isArray(path) ? path : [path]).map((id) => ({ id, label: id.split(/[\/]/).pop() ?? id })));
          return true;
        }}
        onUploadFiles={async (uploads) => addTwoB(uploads.map((file) => ({ id: `upload:${file.name}:${file.size}:${file.lastModified}`, label: file.name, file })))}
        onSelectExistingPath={async (path) => {
          const paths = path.split(/\r?\n/).map((part) => part.trim().replace(/^"|"$/g, "")).filter(Boolean);
          if (paths.some((id) => !/\.json$/i.test(id))) { setMessage("Select GSTR-2B JSON (.json) files only."); return; }
          addTwoB(paths.map((id) => ({ id, label: id.split(/[\/]/).pop() ?? id })));
        }}
        onRemoveFile={removeTwoB}
        onError={setMessage} /> },
  ];
  const note = <p className={`welcome-card__note${message && messageIsError ? " gstr9-preview__note--error" : ""}`} role="status">
    {message && messageIsError && <CircleAlert aria-hidden="true" />}<span>{message}</span>
  </p>;
  const form = <>
    {intro
      ? <div className="gstr9-preview__sources">
        {fields.map((field, index) => <Fragment key={field.label}>
          {index === SOURCES.length && <div className="gstr9-preview__divider" aria-hidden="true" />}
          <span className="gstr9-preview__label">{field.label}{field.required && <span className="gstr9-preview__required" aria-hidden="true"> *</span>}</span>
          <div className="gstr9-preview__box" ref={field.box ? (node) => { boxRefs.current[field.box!] = node; } : undefined}>{field.selector}</div>
        </Fragment>)}
      </div>
      : fields.map((field) => <div key={field.label} className="gstr9-preview__source"><span>{field.label}</span>{field.selector}</div>)}
    <button className={intro ? "welcome-card__continue" : "utilities-modal__primary-button"} type="button" disabled={busy || disabled || !files[0] || !files[1]}
      onClick={() => void create()}>
      {busy ? <>Generating... <LoaderCircle className="gstr9-preview__spinner" aria-hidden="true" /></> : <>Generate {intro && <ChevronRight aria-hidden="true" />}</>}
    </button>
    {intro
      ? <div className={`gstr9-preview__status${message ? " gstr9-preview__status--message" : ""}`}>
        {!openBox && note}
        {status}
      </div>
      : <p role="status">{message}</p>}
    {!intro && <button className="utilities-modal__secondary-button" type="button" disabled={busy || disabled} onClick={() => void create(true)}>Generate empty workbook</button>}
  </>;
  if (!intro) return form;
  // The list covers the form inside the same card, so the card keeps its size in both views.
  return <div className="gstr9-preview__stage">
    <div className="gstr9-preview__stage-form" inert={Boolean(openBox)}>{form}</div>
    {openBox && <Gstr9FilesPanel key={openBox} title={openBox === "table8a" ? TABLE8A_INTRO_LABEL : TABLE2B_INTRO_LABEL}
      files={openBox === "table8a" ? eightA : twoB} meta={openBox === "table8a" ? (index) => `Part ${index + 1}` : undefined}
      disabled={busy || disabled} notice={message ? note : undefined}
      onRemove={openBox === "table8a" ? removeEightA : removeTwoB} onRemoveAll={openBox === "table8a" ? clearEightA : clearTwoB} onClose={closeBox} />}
  </div>;
}
