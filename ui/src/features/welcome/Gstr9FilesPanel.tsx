import { useEffect, useRef, useState, type ReactNode } from "react";
import { ArrowLeft, X } from "lucide-react";
import type { WorkbookSource } from "./useGstr9Workbook";

/** One box's files inside the card: it covers the form at the same size and returns with Back, Done or Escape. */
export function Gstr9FilesPanel({ title, files, meta, disabled = false, notice, onRemove, onRemoveAll, onClose }: {
  title: string;
  files: readonly WorkbookSource[];
  /** Short text after a name, by its position in the box, such as "Part 2". */
  meta?: (index: number) => string;
  disabled?: boolean;
  /** The form's message, such as the outcome of a drop made while the list is open. */
  notice?: ReactNode;
  onRemove: (id: string) => void;
  onRemoveAll: () => void;
  onClose: () => void;
}) {
  const [filter, setFilter] = useState("");
  const filterRef = useRef<HTMLInputElement>(null);
  const listRef = useRef<HTMLUListElement>(null);
  const refocusRow = useRef<number | null>(null);
  const query = filter.trim().toLowerCase();
  const rows = files.map((file, index) => ({ file, index })).filter(({ file }) => !query || file.label.toLowerCase().includes(query));

  useEffect(() => { filterRef.current?.focus(); }, []);
  useEffect(() => {
    function keydown(event: KeyboardEvent) {
      if (event.key !== "Escape") return;
      event.preventDefault();
      onClose();
    }
    window.addEventListener("keydown", keydown);
    return () => window.removeEventListener("keydown", keydown);
  }, [onClose]);
  useEffect(() => { if (!files.length) onClose(); }, [files.length, onClose]);
  // After a removal, focus moves to the next file's remove button, or the filter when none is left.
  useEffect(() => {
    if (refocusRow.current === null) return;
    const buttons = listRef.current?.querySelectorAll<HTMLButtonElement>(".gstr9-files__remove");
    const target = buttons?.length ? buttons[Math.min(refocusRow.current, buttons.length - 1)] : filterRef.current;
    refocusRow.current = null;
    target?.focus();
  }, [files]);

  return <div className="gstr9-files" role="dialog" aria-labelledby="gstr9-files-title">
    <div className="gstr9-files__head">
      <button type="button" className="gstr9-files__back" aria-label="Back to the form" onClick={onClose}><ArrowLeft aria-hidden="true" /></button>
      <div className="gstr9-files__heading">
        <h2 id="gstr9-files-title">{title}</h2>
        <span>{files.length} file{files.length === 1 ? "" : "s"}</span>
      </div>
      <kbd aria-hidden="true">Esc</kbd>
    </div>
    <input ref={filterRef} className="gstr9-files__filter" type="text" placeholder="Filter by name" aria-label={`Filter ${title} files`}
      value={filter} onChange={(event) => setFilter(event.target.value)} />
    <ul ref={listRef} className="gstr9-files__list" aria-label={`${title} files`}>
      {rows.map(({ file, index }, position) => <li key={file.id}>
        <span className="gstr9-files__name" title={file.label}>{file.label}</span>
        {meta && <span className="gstr9-files__meta">{meta(index)}</span>}
        <button type="button" className="gstr9-files__remove" aria-label={`Remove ${file.label}`} disabled={disabled}
          onClick={() => { refocusRow.current = position; onRemove(file.id); }}><X aria-hidden="true" /></button>
      </li>)}
      {!rows.length && <li className="gstr9-files__empty">No file name contains “{filter.trim()}”.</li>}
    </ul>
    {notice && <div className="gstr9-files__notice">{notice}</div>}
    <div className="gstr9-files__foot">
      <button type="button" className="gstr9-files__remove-all" disabled={disabled} onClick={onRemoveAll}>Remove all</button>
      <button type="button" className="purchase-button purchase-button--ghost purchase-button--small gstr9-files__done" onClick={onClose}>Done</button>
    </div>
  </div>;
}
