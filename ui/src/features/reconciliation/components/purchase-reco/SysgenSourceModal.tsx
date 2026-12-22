import type { PropsWithChildren } from "react";
import { X } from "lucide-react";
import { useModalAccessibility } from "../../../../shared/hooks/useModalAccessibility";

type Props = PropsWithChildren<{
  onCancelValidation: () => void;
  onUseAvailableFiles: () => void;
  useAvailableLabel: string;
}>;

export function SysgenSourceModal({ children, onCancelValidation, onUseAvailableFiles, useAvailableLabel }: Props) {
  const modalRef = useModalAccessibility<HTMLElement>({ onClose: onCancelValidation });

  return (
    <div className="purchase-modal-backdrop" role="presentation" onClick={onCancelValidation}>
      <section
        ref={modalRef}
        className="preco-basic__section ui-section-card sysgen-source-modal"
        role="dialog"
        aria-modal="true"
        aria-label="SysGen GSTR 3B PDF"
        tabIndex={-1}
        onClick={(event) => event.stopPropagation()}
      >
        <div className="preco-basic__section-header ui-section-header">
          <h3>SysGen GSTR 3B PDF</h3>
          <button type="button" className="purchase-modal__close" onClick={onCancelValidation} aria-label="Cancel validation"><X size={18} aria-hidden="true" /></button>
        </div>
        {children}
        <footer className="sysgen-source-modal__actions">
          <button type="button" className="purchase-button purchase-button--ghost" onClick={onCancelValidation}>Cancel validation</button>
          <button type="button" className="purchase-button purchase-button--primary" onClick={onUseAvailableFiles}>{useAvailableLabel}</button>
        </footer>
      </section>
    </div>
  );
}
