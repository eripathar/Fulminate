import { createPortal } from "react-dom";
import { useModalAccessibility } from "../../../shared/hooks/useModalAccessibility";
import type { ClientRecord } from "../records";
import { ClientSelectionPage } from "./ClientSelectionPage";

type Props = {
  open: boolean;
  clients: ClientRecord[];
  isLoading: boolean;
  loadError: string;
  selectedClientIds: string[];
  title?: string;
  onSelectedClientIdsChange: (clientIds: string[]) => void;
  onDone: () => void;
  onCancel: () => void;
  onRetryLoad: () => void;
};

export function ClientSelectionModal({
  clients,
  isLoading,
  loadError,
  onCancel,
  onDone,
  onRetryLoad,
  onSelectedClientIdsChange,
  open,
  selectedClientIds,
  title,
}: Props) {
  const modalRef = useModalAccessibility<HTMLElement>({ onClose: onCancel, enabled: open });
  if (!open) return null;

  return createPortal(
    <div
      className="client-modal-backdrop search-tp-client-picker-backdrop"
      role="presentation"
      onMouseDown={(event) => {
        if (event.target === event.currentTarget) onCancel();
      }}
    >
      <section
        ref={modalRef}
        className="search-tp-client-picker-panel"
        role="dialog"
        aria-modal="true"
        aria-label={title ?? "Choose clients"}
        tabIndex={-1}
        onMouseDown={(event) => event.stopPropagation()}
      >
        <ClientSelectionPage
          clients={clients}
          isLoading={isLoading}
          loadError={loadError}
          connectingClientKey={null}
          incomeTaxLoginKey={null}
          incomeTaxMessage=""
          pendingCredentialClient={null}
          onContinuePendingClient={() => undefined}
          onOpenAddClient={() => undefined}
          onEditClient={() => undefined}
          onLoginClient={() => undefined}
          onIncomeTaxLogin={() => undefined}
          onOpenIncomeTaxClient={() => undefined}
          onRetryLoad={onRetryLoad}
          onSelectClient={() => undefined}
          variant="search_tp"
          selectionMode={{
            selectedClientIds,
            onSelectedClientIdsChange,
            onDone,
            onCancel,
            title,
          }}
        />
      </section>
    </div>,
    document.body,
  );
}
