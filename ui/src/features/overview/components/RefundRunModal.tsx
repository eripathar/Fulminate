import type { RefundWorkbookJobStatus } from "../refundRecords";
import { useModalAccessibility } from "../../../shared/hooks/useModalAccessibility";

type RefundRunModalProps = {
  job: RefundWorkbookJobStatus;
  onClose: () => void;
  onOpenFolder: () => void;
};

export function RefundRunModal({ job, onClose, onOpenFolder }: RefundRunModalProps) {
  const isRunning = job.status === "running";
  const modalRef = useModalAccessibility<HTMLDivElement>({ onClose, closeOnEscape: !isRunning });

  return (
    <div className="client-modal-backdrop">
      <div ref={modalRef} className="client-modal glass-panel overview-modal" role="dialog" aria-modal="true" aria-label="Refund workbook" tabIndex={-1}>
        <div className="glass-panel__shine" />
        <div className="overview-modal__header">
          <h2>{isRunning ? "Running Refund Workbook" : "Refund Workbook Result"}</h2>
          {!isRunning ? (
            <button className="icon-button" type="button" aria-label="Close" onClick={onClose}>
              x
            </button>
          ) : null}
        </div>

        <p className="overview-modal__copy">{job.lastMessage || job.message || "Starting refund workbook..."}</p>

        {job.errors.length > 0 ? <div className="client-modal__error">{job.errors[0]}</div> : null}

        {job.outputPath ? (
          <div className="overview-modal__stack">
            <div className="overview-modal__section">
              <h3>Output</h3>
              <p className="u-mono-code u-allow-select">{job.outputPath}</p>
            </div>
          </div>
        ) : null}

        <div className="overview-modal__log">
          {job.messages.slice(-8).map((message, index) => (
            <div key={`${message}-${index}`} className="overview-modal__log-line">
              {message}
            </div>
          ))}
        </div>

        {!isRunning ? (
          <div className="overview-modal__actions">
            {job.outputPath ? (
              <button className="ghost-button" type="button" onClick={onOpenFolder}>
                Open Folder
              </button>
            ) : null}
            <button className="pill-button" type="button" onClick={onClose}>
              Close
            </button>
          </div>
        ) : null}
      </div>
    </div>
  );
}
