import { Fragment, useEffect, useLayoutEffect, useMemo, useRef, useState } from "react";
import { createPortal } from "react-dom";
import { WorkspaceIcon } from "../../app/shell/WorkspaceIcon";
import { useModalAccessibility } from "../../shared/hooks/useModalAccessibility";
import type { ClientRecord } from "../clients/records";
import { fetchFilingStatusClients } from "./api";

type DemoState = "filed" | "pending" | "overdue";
type DemoStatusPresentation = {
  state: DemoState;
  mainLabel: string;
  helperText: string;
};

const MOCK_PERIOD = "March 2026";
const MOBILE_FILING_STATUS = "(max-width: 40rem)";
const FILED_DATES = ["05/04/2026", "08/04/2026", "11/04/2026", "15/04/2026"];
const UPDATED_AT = [
  { time: "10:20", date: "Today" },
  { time: "11:45", date: "Today" },
  { time: "14:30", date: "24/05/2026" },
  { time: "09:15", date: "Yesterday" },
];

export function useFilingStatusMorph(isActive: boolean, onExit?: () => void) {
  const [dialogOpen, setDialogOpen] = useState(false);
  const [syncDialogOpen, setSyncDialogOpen] = useState(false);
  const initialDemoShownRef = useRef(false);
  const suppressInitialDemoRef = useRef(false);

  useEffect(() => {
    if (!isActive) {
      initialDemoShownRef.current = false;
      suppressInitialDemoRef.current = false;
      setDialogOpen(false);
      setSyncDialogOpen(false);
      return;
    }
    if (initialDemoShownRef.current) return;
    const initialDemoTimer = window.setTimeout(() => {
      if (suppressInitialDemoRef.current) return;
      initialDemoShownRef.current = true;
      setDialogOpen(true);
    }, 3_000);
    return () => window.clearTimeout(initialDemoTimer);
  }, [isActive]);

  const finishSync = () => {
    setSyncDialogOpen(false);
    setDialogOpen(true);
  };

  useEffect(() => {
    if (!isActive || dialogOpen || syncDialogOpen || !onExit) return;
    const handleEscape = (event: KeyboardEvent) => {
      if (event.key !== "Escape" || event.defaultPrevented) return;
      event.preventDefault();
      onExit();
    };
    window.addEventListener("keydown", handleEscape);
    return () => window.removeEventListener("keydown", handleEscape);
  }, [dialogOpen, isActive, onExit, syncDialogOpen]);

  return {
    dialogOpen,
    closeDialog: () => setDialogOpen(false),
    openDialog: () => {
      suppressInitialDemoRef.current = true;
      setDialogOpen(true);
    },
    closeSyncDialog: () => setSyncDialogOpen(false),
    finishSync,
    openSyncDialog: () => {
      suppressInitialDemoRef.current = true;
      setSyncDialogOpen(true);
    },
    syncDialogOpen,
  };
}

export function useFilingStatusClientFilter(
  clients: ClientRecord[],
  isActive: boolean,
  selectedSegments: string[],
  includeUnsegmented: boolean,
) {
  const [availableSegments, setAvailableSegments] = useState<string[]>([]);
  const [clientKeys, setClientKeys] = useState<Set<string>>(new Set());
  const [isLoading, setIsLoading] = useState(false);

  useEffect(() => {
    if (!isActive) return;
    let cancelled = false;
    setIsLoading(true);
    fetchFilingStatusClients(selectedSegments, includeUnsegmented)
      .then((response) => {
        if (cancelled) return;
        setAvailableSegments(response.segments);
        setClientKeys(response.clientKeys);
      })
      .catch(() => !cancelled && setClientKeys(new Set()))
      .finally(() => !cancelled && setIsLoading(false));
    return () => { cancelled = true; };
  }, [includeUnsegmented, isActive, selectedSegments]);

  const filteredClients = useMemo(
    () => clients.filter((client) => clientKeys.has(`${client.username}|${client.gstin.toUpperCase()}`)),
    [clientKeys, clients],
  );
  return {
    availableSegments,
    filteredClients,
    isLoading,
  };
}

function useFilingStatusMobileSlot(id: string) {
  const [slot, setSlot] = useState<HTMLElement | null>(null);
  useLayoutEffect(() => {
    const query = window.matchMedia(MOBILE_FILING_STATUS);
    function updateSlot() {
      setSlot(query.matches ? document.getElementById(id) : null);
    }
    updateSlot();
    query.addEventListener("change", updateSlot);
    return () => query.removeEventListener("change", updateSlot);
  }, [id]);
  return slot;
}

export function FilingStatusHeading({ onBack }: { onBack?: () => void }) {
  const slot = useFilingStatusMobileSlot("filing-status-mobile-heading");
  const heading = (
    <div className="filing-morph__heading">
      <button className="filing-morph__back" type="button" aria-label="Back" onClick={onBack}>
        <WorkspaceIcon name="arrow_back" size={18} /> <span>Back</span>
      </button>
      <h1 className="client-selection-page__title">GST Returns Status (demo)</h1>
    </div>
  );
  return slot ? createPortal(heading, slot) : heading;
}

export function FilingStatusToolbar({
  onDemoAction,
  onSync,
}: {
  onDemoAction: () => void;
  onSync: () => void;
}) {
  const slot = useFilingStatusMobileSlot("filing-status-mobile-actions");
  const [atRisk, setAtRisk] = useState(false);

  const controls = (
    <div className="filing-morph__toolbar-extra">
      <div className="filing-morph__period" role="group" aria-label={`Demo filing period: ${MOCK_PERIOD}`}>
        <button type="button" aria-label="Previous period" onClick={onDemoAction}><WorkspaceIcon name="chevron_left" size={17} /></button>
        <strong>{MOCK_PERIOD}</strong>
        <button type="button" aria-label="Next period" onClick={onDemoAction}><WorkspaceIcon name="chevron_right" size={17} /></button>
      </div>
      <label className="filing-morph__risk">
        <input type="checkbox" checked={atRisk} onChange={(event) => setAtRisk(event.target.checked)} />
        <span>At risk</span>
        <b>[3]</b>
      </label>
      <button className="filing-morph__check" type="button" onClick={onSync}>Sync</button>
    </div>
  );
  return slot ? createPortal(controls, slot) : controls;
}

export function FilingStatusTableHeader({ hasClients, onDemoAction }: { hasClients: boolean; onDemoAction: () => void }) {
  return (
    <div className="filing-morph__table-header">
      <div className="filing-morph__selection">
        <span className="filing-morph__checkbox filing-morph__checkbox--selected" aria-hidden="true" />
        <strong>{hasClients ? "1 Selected" : "0 Selected"}</strong>
        <span>•</span>
        <button type="button" onClick={onDemoAction}>× Clear</button>
      </div>
      <span>GSTR 1</span>
      <span>GSTR 3B</span>
      <span>Last sync</span>
    </div>
  );
}

export function FilingStatusRowExtras({ client, onDemoAction }: { client: ClientRecord; onDemoAction: () => void }) {
  // TODO(backend): Replace deterministic demo status, delay, late-fee, and last-sync values with filing-status API fields.
  const seed = hashClientKey(client.gstin);
  const updated = UPDATED_AT[seed % UPDATED_AT.length];
  return (
    <Fragment>
      <StatusChip label="GSTR 1" status={buildDemoStatus(seed, 0)} onClick={onDemoAction} />
      <StatusChip label="GSTR 3B" status={buildDemoStatus(seed, 1)} onClick={onDemoAction} />
      <button className="filing-morph__updated" type="button" onClick={onDemoAction} aria-label={`Last sync for ${client.displayName}: ${updated.date}, ${updated.time}. Open demo notice.`}>
        <span className="filing-morph__field-label">Last sync</span>
        <small>{updated.date}</small>
        <strong>{updated.time}</strong>
      </button>
    </Fragment>
  );
}

function StatusChip({ label, status, onClick }: { label: string; status: DemoStatusPresentation; onClick: () => void }) {
  const icon = status.state === "filed" ? "check_circle" : status.state === "pending" ? "schedule" : "warning";
  return (
    <div className="filing-morph__status-cell">
      <button className={`filing-morph__chip filing-morph__chip--${status.state}`} type="button" onClick={onClick} aria-label={`${label}: ${status.mainLabel}${status.helperText ? `, ${status.helperText}` : ""}. Open demo notice.`}>
        <span>
          <span className="filing-morph__field-label" aria-hidden="true">{label}</span>
          <WorkspaceIcon name={icon} size={15} />
          <strong>{status.mainLabel}</strong>
        </span>
      </button>
      {status.helperText ? <small className={`filing-morph__status-helper filing-morph__status-helper--${status.state}`}>{status.helperText}</small> : null}
    </div>
  );
}

export function FilingStatusDemoDialog({ open, onClose }: { open: boolean; onClose: () => void }) {
  const dialogRef = useModalAccessibility<HTMLDivElement>({ onClose, enabled: open, closeOnEscape: false });

  useEffect(() => {
    if (!open) return;
    const handleEscape = (event: KeyboardEvent) => {
      if (event.key !== "Escape") return;
      event.preventDefault();
      event.stopImmediatePropagation();
      onClose();
    };
    window.addEventListener("keydown", handleEscape, true);
    return () => window.removeEventListener("keydown", handleEscape, true);
  }, [onClose, open]);

  if (!open) return null;
  return createPortal(
    <div className="client-modal-backdrop" role="presentation" onMouseDown={(event) => event.target === event.currentTarget && onClose()}>
      <div ref={dialogRef} className="filing-morph__dialog glass-panel" role="dialog" aria-modal="true" aria-labelledby="filing-status-dialog-title" tabIndex={-1}>
        <WorkspaceIcon name="hourglass" size={24} />
        <div><h2 id="filing-status-dialog-title">Coming soon</h2><p>Filing status is currently a demo. Live portal data will be added later.</p></div>
        <button className="pill-button" type="button" onClick={onClose}>Got it</button>
      </div>
    </div>,
    document.body,
  );
}

function buildDemoStatus(seed: number, offset: number): DemoStatusPresentation {
  const statusSeed = seed + offset * 5;
  const state = (["filed", "pending", "overdue"] as DemoState[])[statusSeed % 3];
  const delayDays = state === "filed" ? Math.floor(statusSeed / 3) % 3 : 0;
  const mainLabel = state === "filed"
    ? FILED_DATES[statusSeed % FILED_DATES.length]
    : state === "pending" ? "Pending" : `${(statusSeed % 4) + 1}D overdue`;
  const helperText = state === "overdue"
    ? "~ Late fee: ₹20/50"
    : delayDays > 0 ? `${delayDays} day${delayDays === 1 ? "" : "s"} delay` : "";
  return { state, mainLabel, helperText };
}

function hashClientKey(value: string): number {
  return Array.from(value).reduce((hash, character) => ((hash * 31) + character.charCodeAt(0)) >>> 0, 7);
}
