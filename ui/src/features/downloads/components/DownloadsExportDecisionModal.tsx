import { useModalAccessibility } from "../../../shared/hooks/useModalAccessibility";

type DownloadsExportDecisionModalProps = {
  isOpen: boolean;
  label: string;
  message: string;
  onContinue: () => void;
  onStop: () => void;
};

export function DownloadsExportDecisionModal({
  isOpen,
  label,
  message,
  onContinue,
  onStop,
}: DownloadsExportDecisionModalProps) {
  const modalRef = useModalAccessibility<HTMLDivElement>({
    onClose: onStop,
    enabled: isOpen,
  });

  if (!isOpen) {
    return null;
  }

  return (
    <div className="client-modal-backdrop" role="presentation">
      <div
        ref={modalRef}
        className="client-modal glass-panel overview-modal"
        role="dialog"
        aria-modal="true"
        aria-labelledby="downloads-export-decision-title"
        tabIndex={-1}
      >
        <div className="glass-panel__shine" />
        <div className="overview-modal__header">
          <h2 id="downloads-export-decision-title">Export Error</h2>
        </div>
        <p className="overview-modal__copy">{label} failed.</p>
        <div className="overview-modal__stack">
          <div className="overview-modal__section">
            <h3>Details</h3>
            <p>{message}</p>
          </div>
        </div>
        <div className="overview-modal__actions">
          <button className="pill-button pill-button--ghost" type="button" onClick={onStop}>
            Stop queue
          </button>
          <button className="pill-button" type="button" onClick={onContinue}>
            Continue queue
          </button>
        </div>
      </div>
    </div>
  );
}
