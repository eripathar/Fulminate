import { Check, Copy, User } from "lucide-react";

type ClientModalActionsProps = {
  copied: boolean;
  disabled: boolean;
  onCopy: () => void;
  onProfile?: () => void;
};

export function ClientModalActions({
  copied,
  disabled,
  onCopy,
  onProfile,
}: ClientModalActionsProps) {
  return (
    <div className="client-modal__footer-actions client-modal__footer-actions--left" aria-label="Client actions">
      <button
        className={`client-modal__icon-action ${copied ? "client-modal__icon-action--copied" : "client-modal__icon-action--active"}`}
        type="button"
        onClick={onCopy}
        aria-label={copied ? "Copied all credentials" : "Copy all GST, IT, and TDS credentials"}
        title={copied ? "Copied all" : "Copy all credentials"}
        disabled={disabled}
      >
        {copied ? <Check size={16} /> : <Copy size={16} />}
      </button>
      <button
        className={`client-modal__icon-action ${onProfile ? "client-modal__icon-action--active" : "client-modal__icon-action--disabled"}`}
        type="button"
        onClick={onProfile}
        aria-label="Open client profile"
        title="Open client profile"
        disabled={disabled || !onProfile}
      >
        <User size={16} />
      </button>
    </div>
  );
}
