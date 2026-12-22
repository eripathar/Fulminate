import { useEffect, useMemo, useRef, useState } from "react";
import { Check, Filter, Pencil, Trash2, X } from "lucide-react";
import { createSegment, deleteSegment, fetchSegmentCatalog, renameSegment } from "../api";
import { WorkspaceIcon } from "../../../app/shell/WorkspaceIcon";
import type { SegmentCatalogItem } from "../records";

type PickerView = "select" | "manage" | "create";

type ClientSegmentPickerProps = {
  disabled?: boolean;
  catalogOverride?: SegmentCatalogItem[];
  filterLabel?: string;
  hasUnsegmentedClients?: boolean;
  includeNone?: boolean;
  mode?: "edit" | "filter";
  showManagement?: boolean;
  selected: string[];
  selectionOnly?: boolean;
  onChange: (segments: string[]) => void;
  onIncludeNoneChange?: (includeNone: boolean) => void;
};

export function ClientSegmentPicker({
  catalogOverride,
  disabled = false,
  filterLabel = "Choose segments",
  hasUnsegmentedClients = false,
  includeNone = false,
  mode = "edit",
  onIncludeNoneChange,
  selected,
  selectionOnly = false,
  showManagement = false,
  onChange,
}: ClientSegmentPickerProps) {
  const [open, setOpen] = useState(false);
  const [view, setView] = useState<PickerView>("select");
  const [catalog, setCatalog] = useState<SegmentCatalogItem[]>([]);
  const [visibleCatalog, setVisibleCatalog] = useState<SegmentCatalogItem[]>([]);
  const [loaded, setLoaded] = useState(false);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState("");
  const [search, setSearch] = useState("");
  const [pendingName, setPendingName] = useState("");
  const [pendingDelete, setPendingDelete] = useState<SegmentCatalogItem | null>(null);
  const [editingSegment, setEditingSegment] = useState<SegmentCatalogItem | null>(null);
  const [editingName, setEditingName] = useState("");
  const rootRef = useRef<HTMLDivElement>(null);
  const triggerRef = useRef<HTMLButtonElement>(null);

  const orderedSelected = useMemo(() => {
    const selectedSet = new Set(selected);
    const fromCatalog = catalog.filter((item) => selectedSet.has(item.displayName)).map((item) => item.displayName);
    return fromCatalog.length ? fromCatalog : selected;
  }, [catalog, selected]);
  const isFilterMode = mode === "filter" && !selectionOnly;
  const summary = isFilterMode
    ? filterSummary(filterLabel, orderedSelected, includeNone)
    : filterSummary(selected.length ? "Edit segments" : "Add segments", orderedSelected, false);

  const filtered = useMemo(() => {
    const query = search.trim().toLocaleLowerCase();
    if (!query) return visibleCatalog;
    return visibleCatalog.filter((item) =>
      item.displayName.toLocaleLowerCase().includes(query),
    );
  }, [search, visibleCatalog]);

  const exactMatch = useMemo(() => {
    const query = search.trim().toLocaleLowerCase();
    return !query || visibleCatalog.some((item) =>
      item.displayName.toLocaleLowerCase() === query,
    );
  }, [search, visibleCatalog]);

  useEffect(() => {
    if (!catalogOverride) return;
    setCatalog(catalogOverride);
    setVisibleCatalog(catalogOverride);
    setLoaded(true);
    setLoading(false);
    setError("");
  }, [catalogOverride]);

  async function loadCatalog() {
    setLoading(true);
    setError("");
    try {
      const items = await fetchSegmentCatalog();
      setCatalog(items);
      setVisibleCatalog(items);
      if (mode === "filter") {
        const available = new Set(items.map((item) => item.displayName));
        const validSelection = selected.filter((name) => available.has(name));
        if (validSelection.length !== selected.length) onChange(validSelection);
      }
      setLoaded(true);
    } catch (loadError) {
      setError(loadError instanceof Error ? loadError.message : "Segments could not be loaded.");
    } finally {
      setLoading(false);
    }
  }

  function closePicker() {
    setOpen(false);
    setView("select");
    setSearch("");
    setPendingDelete(null);
    setEditingSegment(null);
    setEditingName("");
    window.setTimeout(() => triggerRef.current?.focus(), 0);
  }

  function togglePicker() {
    if (open) {
      closePicker();
      return;
    }
    setVisibleCatalog(catalog);
    setView("select");
    setSearch("");
    setError("");
    setOpen(true);
    if (!catalogOverride && (!loaded || mode === "filter")) void loadCatalog();
  }

  useEffect(() => {
    if (!open) return;
    const handlePointerDown = (event: PointerEvent) => {
      if (!rootRef.current?.contains(event.target as Node)) closePicker();
    };
    document.addEventListener("pointerdown", handlePointerDown);
    return () => document.removeEventListener("pointerdown", handlePointerDown);
  }, [open]);

  useEffect(() => {
    if (!open) return;
    const selector = view === "select" ? ".client-segment-picker__search" : ".client-segment-picker__view-focus";
    window.setTimeout(() => rootRef.current?.querySelector<HTMLElement>(selector)?.focus(), 0);
  }, [open, view]);

  function toggleSegment(displayName: string) {
    onChange(selected.includes(displayName)
      ? selected.filter((item) => item !== displayName)
      : [...selected, displayName]);
  }

  function toggleAll() {
    if (isFilterMode) {
      onChange([]);
      onIncludeNoneChange?.(false);
      return;
    }
    const names = visibleCatalog.map((item) => item.displayName);
    const allSelected = names.length > 0 && names.every((name) => selected.includes(name));
    onChange(allSelected ? selected.filter((name) => !names.includes(name)) : Array.from(new Set([...selected, ...names])));
  }

  function selectSingleSearchMatch() {
    if (filtered.length !== 1) return;
    const [match] = filtered;
    if (!match) return;
    onChange([match.displayName]);
    onIncludeNoneChange?.(false);
    closePicker();
  }

  async function confirmCreate() {
    setLoading(true);
    setError("");
    try {
      const created = await createSegment(pendingName);
      setCatalog((current) => current.some((item) => item.segmentId === created.segmentId) ? current : [...current, created]);
      setVisibleCatalog((current) => current.some((item) => item.segmentId === created.segmentId) ? current : [...current, created]);
      if (!selected.includes(created.displayName)) onChange([...selected, created.displayName]);
      setSearch("");
      setView("select");
    } catch (createError) {
      setError(createError instanceof Error ? createError.message : "The segment could not be created.");
    } finally {
      setLoading(false);
    }
  }

  async function confirmDelete() {
    if (!pendingDelete) return;
    setLoading(true);
    setError("");
    try {
      await deleteSegment(pendingDelete.segmentId);
      setCatalog((current) => current.filter((item) => item.segmentId !== pendingDelete.segmentId));
      setVisibleCatalog((current) => current.filter((item) => item.segmentId !== pendingDelete.segmentId));
      onChange(selected.filter((item) => item !== pendingDelete.displayName));
      setPendingDelete(null);
      setView("manage");
    } catch (deleteError) {
      setError(deleteError instanceof Error ? deleteError.message : "The segment could not be deleted.");
    } finally {
      setLoading(false);
    }
  }

  async function confirmRename() {
    if (!editingSegment) return;
    const nextName = editingName.trim();
    if (nextName === editingSegment.displayName) {
      setEditingSegment(null);
      setEditingName("");
      return;
    }
    setLoading(true);
    setError("");
    try {
      const renamed = await renameSegment(editingSegment, nextName);
      const replace = (items: SegmentCatalogItem[]) => items.map((item) =>
        item.segmentId === renamed.segmentId ? renamed : item,
      );
      setCatalog(replace);
      setVisibleCatalog(replace);
      onChange(selected.map((item) => item === editingSegment.displayName ? renamed.displayName : item));
      setEditingSegment(null);
      setEditingName("");
    } catch (renameError) {
      setError(renameError instanceof Error ? renameError.message : "The segment could not be renamed.");
    } finally {
      setLoading(false);
    }
  }

  const allSelected = isFilterMode
    ? selected.length === 0 && !includeNone
    : visibleCatalog.length > 0 && visibleCatalog.every((item) => selected.includes(item.displayName));
  const someSelected = isFilterMode
    ? selected.length > 0 || includeNone
    : visibleCatalog.some((item) => selected.includes(item.displayName));

  return (
    <div className="client-segment-picker" ref={rootRef}>
      {open && view !== "create" ? (
        <input
          className="client-segment-picker__trigger client-segment-picker__trigger--search client-segment-picker__search"
          value={search}
          maxLength={64}
          placeholder="Search segments"
          aria-label="Search segments"
          aria-controls="client-segment-picker-popover"
          onChange={(event) => setSearch(event.target.value)}
          onKeyDown={(event) => {
            if (event.key !== "Enter" || view !== "select") return;
            event.preventDefault();
            selectSingleSearchMatch();
          }}
        />
      ) : (
        <button
          ref={triggerRef}
          className="client-segment-picker__trigger"
          type="button"
          aria-expanded={open}
          aria-controls="client-segment-picker-popover"
          disabled={disabled}
          onClick={togglePicker}
        >
          <span>{summary}</span>
          {mode === "filter" ? <Filter size={16} aria-hidden="true" /> : null}
        </button>
      )}

      {open ? (
        <div id="client-segment-picker-popover" className="client-segment-picker__popover" role="dialog" aria-label="Client segments">
          <div key={view} className="client-segment-picker__view" data-view={view}>
            {view === "select" ? (
              <>
                {loading && !loaded ? <p className="client-segment-picker__message">Loading segments…</p> : null}
                {error ? <PickerError message={error} onRetry={() => void loadCatalog()} /> : null}
                {!loading && loaded ? (
                  <div className="client-segment-picker__options" role="group" aria-label="Available segments">
                    <label className="client-segment-picker__option client-segment-picker__option--all">
                      <input
                        type="checkbox"
                        checked={allSelected}
                        ref={(element) => { if (element) element.indeterminate = someSelected && !allSelected; }}
                        onChange={toggleAll}
                      />
                      <span>All segments</span>
                    </label>
                    {filtered.map((item) => (
                      <label className="client-segment-picker__option" key={item.segmentId}>
                        <input type="checkbox" checked={selected.includes(item.displayName)} onChange={() => toggleSegment(item.displayName)} />
                        <span>{item.displayName} ({item.memberCount})</span>
                      </label>
                    ))}
                    {filtered.length === 0 && exactMatch ? <p className="client-segment-picker__message">No segments found.</p> : null}
                  </div>
                ) : null}
                {mode === "edit" && !selectionOnly && loaded && search.trim() && !exactMatch ? (
                  <button className="client-segment-picker__create-row" type="button" onClick={() => { setPendingName(search.trim()); setView("create"); }}>
                    + Create “{search.trim()}”
                  </button>
                ) : null}
                {(mode === "edit" || showManagement) && !selectionOnly && loaded ? <button className="client-segment-picker__manage" type="button" onClick={() => { setSearch(""); setView("manage"); }}><WorkspaceIcon name="settings" size={16} />Manage segments</button> : null}
              </>
            ) : null}

            {view === "manage" ? (
              <>
                <div className="client-segment-picker__options" role="group" aria-label="Manage segments">
                  <button className="client-segment-picker__option client-segment-picker__option--all client-segment-picker__manage-back client-segment-picker__view-focus" type="button" aria-label="Back to segment selection" onClick={() => { setPendingDelete(null); setEditingSegment(null); setEditingName(""); setView("select"); }}>
                    <WorkspaceIcon name="chevron_left" size={18} />
                    <span>Manage segments</span>
                  </button>
                  {error ? <PickerError message={error} onRetry={() => void loadCatalog()} /> : null}
                  {visibleCatalog.map((item) => (
                    <div className="client-segment-picker__option client-segment-picker__manage-row" key={item.segmentId}>
                      {editingSegment?.segmentId === item.segmentId ? (
                        <>
                          <input
                            className="client-segment-picker__rename-input"
                            value={editingName}
                            autoFocus
                            maxLength={64}
                            aria-label={`Rename ${item.displayName}`}
                            disabled={loading}
                            onChange={(event) => setEditingName(event.target.value)}
                            onKeyDown={(event) => {
                              if (event.key === "Enter") { event.preventDefault(); void confirmRename(); }
                              if (event.key === "Escape") { event.preventDefault(); event.stopPropagation(); setEditingSegment(null); setEditingName(""); setError(""); }
                            }}
                          />
                          <div className="client-segment-picker__row-actions">
                            <button className="client-segment-picker__cancel-delete" type="button" aria-label="Cancel rename" disabled={loading} onClick={() => { setEditingSegment(null); setEditingName(""); setError(""); }}><X size={18} /></button>
                            <button className="client-segment-picker__confirm-delete" type="button" aria-label={`Save name for ${item.displayName}`} disabled={loading || !editingName.trim()} onClick={() => void confirmRename()}><Check size={18} /></button>
                          </div>
                        </>
                      ) : pendingDelete?.segmentId === item.segmentId ? (
                        <>
                          <span className="client-segment-picker__delete-warning">Contains {item.memberCount} client{item.memberCount === 1 ? "" : "s"}</span>
                          <div className="client-segment-picker__row-actions">
                          <button className="client-segment-picker__confirm-delete" type="button" aria-label={`Confirm deletion of ${item.displayName}`} disabled={loading} onClick={() => void confirmDelete()}><Check size={18} /></button>
                          <button className="client-segment-picker__cancel-delete" type="button" aria-label="Cancel deletion" disabled={loading} onClick={() => setPendingDelete(null)}><X size={18} /></button>
                          </div>
                        </>
                      ) : (
                        <>
                          <span>{item.displayName} ({item.memberCount})</span>
                          <div className="client-segment-picker__row-actions">
                            <button className="client-segment-picker__edit-button" type="button" aria-label={`Rename ${item.displayName}`} onClick={() => { setPendingDelete(null); setEditingSegment(item); setEditingName(item.displayName); setError(""); }}><Pencil size={16} /></button>
                            <button className="client-segment-picker__delete-button" type="button" aria-label={`Delete ${item.displayName}`} onClick={() => { setEditingSegment(null); setPendingDelete(item); setError(""); }}><Trash2 size={16} /></button>
                          </div>
                        </>
                      )}
                    </div>
                  ))}
                </div>
              </>
            ) : null}

            {view === "create" ? (
              <ConfirmationView
                focusClass="client-segment-picker__view-focus"
                title={`Create “${pendingName}”?`}
                message="This immediately adds a shared segment, even if you later cancel this client."
                confirmLabel="Create"
                busy={loading}
                error={error}
                onCancel={() => { setError(""); setView("select"); }}
                onConfirm={() => void confirmCreate()}
              />
            ) : null}

          </div>
        </div>
      ) : null}
    </div>
  );
}

function filterSummary(defaultLabel: string, selected: string[], includeNone: boolean): string {
  const labels = [...selected, ...(includeNone ? ["None"] : [])];
  if (labels.length === 0) return defaultLabel;
  if (labels.length <= 3) return labels.join(", ");
  return `${labels.slice(0, 3).join(", ")} +${labels.length - 3}`;
}

function PickerError({ message, onRetry }: { message: string; onRetry: () => void }) {
  return <div className="client-segment-picker__error"><span>{message}</span><button type="button" onClick={onRetry}>Retry</button></div>;
}

function ConfirmationView({
  busy, confirmLabel, destructive = false, error, focusClass, message, onCancel, onConfirm, title,
}: {
  busy: boolean; confirmLabel: string; destructive?: boolean; error: string; focusClass: string; message: string;
  onCancel: () => void; onConfirm: () => void; title: string;
}) {
  return (
    <div className="client-segment-picker__confirmation">
      <strong>{title}</strong>
      <p>{message}</p>
      {error ? <p className="client-segment-picker__confirmation-error">{error}</p> : null}
      <div>
        <button className={focusClass} type="button" disabled={busy} onClick={onCancel}>Cancel</button>
        <button className={destructive ? "client-segment-picker__delete-confirm" : ""} type="button" disabled={busy} onClick={onConfirm}>
          {busy ? "Working…" : confirmLabel}
        </button>
      </div>
    </div>
  );
}
