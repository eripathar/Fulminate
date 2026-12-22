type RefundWorkbookModalProps = {
  isOpen: boolean;
  clientLabel: string;
  fyLabel: string;
  periodLabel: string;
  higherRate: string;
  lowerRate: string;
  submitError: string;
  onHigherRateChange: (value: string) => void;
  onLowerRateChange: (value: string) => void;
  onClose: () => void;
  onSubmit: () => void;
};

export function RefundWorkbookModal({
  isOpen,
  clientLabel,
  fyLabel,
  periodLabel,
  higherRate,
  lowerRate,
  submitError,
  onHigherRateChange,
  onLowerRateChange,
  onClose,
  onSubmit,
}: RefundWorkbookModalProps) {
  const modalRef = useModalAccessibility<HTMLDivElement>({ onClose, enabled: isOpen });

  if (!isOpen) {
    return null;
  }

  return (
    <div className="client-modal-backdrop">
      <div ref={modalRef} className="client-modal glass-panel overview-modal overview-modal--compact" role="dialog" aria-modal="true" aria-label="Refund workbook" tabIndex={-1}>
        <div className="glass-panel__shine" />
        <div className="overview-modal__header">
          <h2>Refund workbook</h2>
          <button className="icon-button" type="button" aria-label="Close" onClick={onClose}>
            x
          </button>
        </div>

        <div className="overview-modal__stack">
          <div className="overview-modal__section">
            <h3>Selection</h3>
            <p>{clientLabel}</p>
            <p>{fyLabel}</p>
            <p>{periodLabel}</p>
          </div>

          <div className="overview-modal__section">
            <h3>Rates</h3>
            <label className="overview-form-field">
              <span>Higher tax rate (%)</span>
              <input
                type="number"
                min="0.01"
                step="0.01"
                value={higherRate}
                onChange={(event) => onHigherRateChange(event.target.value)}
              />
            </label>
            <label className="overview-form-field">
              <span>Lower tax rate (%)</span>
              <input
                type="number"
                min="0.01"
                step="0.01"
                value={lowerRate}
                onChange={(event) => onLowerRateChange(event.target.value)}
              />
            </label>
          </div>
        </div>

        {submitError ? <div className="client-modal__error">{submitError}</div> : null}

        <div className="overview-modal__actions">
          <button className="ghost-button" type="button" onClick={onClose}>
            Cancel
          </button>
          <button className="pill-button" type="button" onClick={() => void Promise.resolve(onSubmit())}>
            Generate
          </button>
        </div>
      </div>
    </div>
  );
}
import { useModalAccessibility } from "../../../shared/hooks/useModalAccessibility";
