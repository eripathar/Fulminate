import { WorkflowWaitingStatus } from "../../../../shared/components/WorkflowWaitingStatus";
import { createContext, useContext, type PropsWithChildren, type ReactNode } from "react";
import { useModalAccessibility } from "../../../../shared/hooks/useModalAccessibility";

export const ReviewPresentationContext = createContext({ error: "", suspended: false });

type PurchaseRecoModalProps = PropsWithChildren<{
  title: string;
  subtitle?: string;
  width?: "normal" | "wide" | "narrow" | "compact";
  className?: string;
  backdropClassName?: string;
  actions?: ReactNode;
  headerActions?: ReactNode;
  showEyebrow?: boolean;
  eyebrowText?: string;
  hideTitle?: boolean;
  onClose: () => void;
}>;

export function PurchaseRecoModal({
  title,
  subtitle,
  width = "normal",
  className = "",
  backdropClassName = "",
  actions,
  headerActions,
  children,
  showEyebrow = true,
  eyebrowText = "GSTR 2B vs Books",
  hideTitle = false,
  onClose,
}: PurchaseRecoModalProps) {
  const { error, suspended } = useContext(ReviewPresentationContext);
  const modalRef = useModalAccessibility<HTMLElement>({ onClose, enabled: !suspended });

  return (
    <div
      className={`purchase-modal-backdrop ${backdropClassName}`.trim()}
      role="presentation"
      onClick={onClose}
    >
      <section
        ref={modalRef}
        className={`purchase-modal purchase-modal--${width} ${className}`.trim()}
        role="dialog"
        aria-modal="true"
        aria-label={title}
        tabIndex={-1}
        onClick={(event) => event.stopPropagation()}
      >
        <div className="purchase-modal__shine" />
        <header className="purchase-modal__header">
          <div className="purchase-modal__copy">
            {showEyebrow ? <p className="purchase-modal__eyebrow">{eyebrowText}</p> : null}
            <div className="purchase-modal__title-row">
              <h2 className={hideTitle ? "purchase-modal__title--visually-hidden" : ""} title={hideTitle ? undefined : title}>{title}</h2>
              {headerActions ? <div className="purchase-modal__title-actions">{headerActions}</div> : null}
            </div>
            <WorkflowWaitingStatus />
            {subtitle ? <p>{subtitle}</p> : null}
          </div>
          <button type="button" className="purchase-modal__close" onClick={onClose} aria-label="Close dialog">
            x
          </button>
        </header>
        <div className="purchase-modal__body">
          {error ? <p className="purchase-inline-error" role="alert">{error}</p> : null}
          {children}
        </div>
        {actions ? <footer className="purchase-modal__footer">{actions}</footer> : null}
      </section>
    </div>
  );
}
