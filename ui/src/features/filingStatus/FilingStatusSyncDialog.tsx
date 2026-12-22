import { useEffect, useRef, useState } from "react";
import { createPortal } from "react-dom";
import { WorkspaceIcon } from "../../app/shell/WorkspaceIcon";
import { PortalExecutionOptions, type PortalExecutionOptionsState } from "../../shared/components/PortalExecutionOptions";
import { useModalAccessibility } from "../../shared/hooks/useModalAccessibility";

const DEFAULT_OPTIONS: PortalExecutionOptionsState = {
  withLogin: false,
  showBrowser: true,
  saveScreenshots: false,
};

export function FilingStatusSyncDialog({
  availableSegments,
  initialSegments,
  onClose,
  onSyncAll,
  open,
}: {
  availableSegments: string[];
  initialSegments: string[];
  onClose: () => void;
  onSyncAll: () => void;
  open: boolean;
}) {
  const dialogRef = useModalAccessibility<HTMLDivElement>({ onClose, enabled: open });
  const primaryActionRef = useRef<HTMLButtonElement | null>(null);
  const [options, setOptions] = useState(DEFAULT_OPTIONS);
  const [segmentsOpen, setSegmentsOpen] = useState(true);
  const [selectedSegments, setSelectedSegments] = useState(initialSegments);

  useEffect(() => {
    if (!open) return;
    setSelectedSegments(initialSegments);
    setOptions(DEFAULT_OPTIONS);
    setSegmentsOpen(true);
    primaryActionRef.current?.focus();
  }, [initialSegments, open]);

  const toggleSegment = (segment: string) => setSelectedSegments((current) =>
    current.includes(segment) && current.length === 1 ? current : current.includes(segment)
      ? current.filter((item) => item !== segment)
      : [...current, segment],
  );
  const selectedLabel = selectedSegments.length
    ? `${selectedSegments[0] ?? ""}${selectedSegments.length > 1 ? ` +${selectedSegments.length - 1}` : ""}`
    : "Choose segments";

  if (!open) return null;
  return createPortal(
    <div className="client-modal-backdrop" role="presentation" onMouseDown={(event) => event.target === event.currentTarget && onClose()}>
      <div ref={dialogRef} className="filing-morph__sync-dialog glass-panel" role="dialog" aria-modal="true" aria-labelledby="filing-status-sync-title" tabIndex={-1}>
        <header className="filing-morph__sync-header">
          <div><h2 id="filing-status-sync-title">Sync</h2><p>Think before you Sync</p></div>
          <button className="filing-morph__sync-close" type="button" onClick={onClose} aria-label="Close Sync dialog"><WorkspaceIcon name="close" size={19} /></button>
        </header>
        <div className="filing-morph__sync-content">
          <span className="filing-morph__sync-section-label">Segments</span>
          <details className="filing-morph__sync-segments" open={segmentsOpen} onToggle={(event) => setSegmentsOpen(event.currentTarget.open)}>
            <summary><span>{selectedLabel}</span><WorkspaceIcon name="chevron_right" size={18} /></summary>
            <div className="filing-morph__sync-segments-menu">
              {availableSegments.map((segment) => (
                <label key={segment}>
                  <input type="checkbox" checked={selectedSegments.includes(segment)} onChange={() => toggleSegment(segment)} />
                  <span>{segment}</span>
                </label>
              ))}
            </div>
          </details>
          <div className="search-tp-settings filing-morph__sync-options" aria-label="Sync settings">
            <PortalExecutionOptions options={options} onChange={(changes) => setOptions((current) => ({ ...current, ...changes }))} />
          </div>
        </div>
        <footer className="filing-morph__sync-actions">
          <button className="ghost-button" type="button" onClick={onClose}>Cancel</button>
          <button ref={primaryActionRef} className="pill-button" type="button" onClick={onSyncAll}>Sync all</button>
        </footer>
      </div>
    </div>,
    document.body,
  );
}
