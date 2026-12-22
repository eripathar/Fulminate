import { useModalAccessibility } from "../../../shared/hooks/useModalAccessibility";

type DownloadsLoginRequiredModalProps = {
  isOpen: boolean;
  isBusy: boolean;
  message: string;
  onLogin: () => void;
  onCancel: () => void;
};

export function DownloadsLoginRequiredModal({
  isOpen,
  isBusy,
  message,
  onLogin,
  onCancel,
}: DownloadsLoginRequiredModalProps) {
  const modalRef = useModalAccessibility<HTMLDivElement>({
    onClose: () => {
      if (!isBusy) onCancel();
    },
    closeOnEscape: !isBusy,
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
        aria-labelledby="downloads-login-required-title"
        tabIndex={-1}
      >
        <div className="glass-panel__shine" />
        <div className="overview-modal__header">
          <h2 id="downloads-login-required-title">Login Required</h2>
        </div>
        <p className="overview-modal__copy">{message}</p>
        <div className="overview-modal__actions">
          <button className="pill-button pill-button--ghost" disabled={isBusy} type="button" onClick={onCancel}>
            Cancel
          </button>
          <button className="pill-button" disabled={isBusy} type="button" onClick={onLogin}>
            {isBusy ? "Logging in..." : "Log in"}
          </button>
        </div>
      </div>
    </div>
  );
}
