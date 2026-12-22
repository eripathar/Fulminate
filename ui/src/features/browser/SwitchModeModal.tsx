import { useModalAccessibility } from "../../shared/hooks/useModalAccessibility";
import type { BrowserMode } from "../../app/settings/records";

type SwitchModeModalProps = {
  targetMode: BrowserMode;
  isBusy: boolean;
  onConfirm: () => void;
  onCancel: () => void;
};

export function SwitchModeModal({ targetMode, isBusy, onConfirm, onCancel }: SwitchModeModalProps) {
  const isAutomatic = targetMode === "headed_automated";
  const label = isAutomatic ? "Automated Browser" : "Manual Browser";
  const description = isAutomatic
    ? "Switch back to automated mode so downloads and tasks can run. Your session will be carried over."
    : "Switch to manual browser mode. Automation tasks will be paused until you switch back.";

  const modalRef = useModalAccessibility<HTMLElement>({ onClose: onCancel, closeOnEscape: !isBusy });

  return (
    <div className="downloads-modal-shell" role="presentation">
      <section
        ref={modalRef}
        aria-labelledby="switch-mode-title"
        aria-modal="true"
        className="downloads-modal"
        role="dialog"
        tabIndex={-1}
      >
        <header className="downloads-modal__header">
          <div>
            <p className="downloads-modal__eyebrow">Browser Mode</p>
            <h2 id="switch-mode-title">Switch to {label}?</h2>
          </div>
          <button className="ghost-button" type="button" onClick={onCancel} disabled={isBusy}>
            Close
          </button>
        </header>

        <div className="downloads-modal__body">
          <div className="downloads-modal__stats">
            <div>
              <span>Target</span>
              <strong>{label}</strong>
            </div>
            <div>
              <span>Session</span>
              <strong>Carried over</strong>
            </div>
          </div>
          <p className="downloads-modal__message">{description}</p>
        </div>

        <footer className="downloads-modal__footer">
          <button className="ghost-button" type="button" onClick={onCancel} disabled={isBusy}>
            Cancel
          </button>
          <button
            className="downloads-primary-button"
            type="button"
            onClick={onConfirm}
            disabled={isBusy}
            aria-busy={isBusy}
          >
            {isBusy ? "Switching…" : `Switch to ${label}`}
          </button>
        </footer>
      </section>
    </div>
  );
}
