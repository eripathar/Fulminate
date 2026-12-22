import { WorkflowWaitingStatus } from "../../../shared/components/WorkflowWaitingStatus";
import type { ConsoMissingPayload } from "../consoRecords";
import { useModalAccessibility } from "../../../shared/hooks/useModalAccessibility";
import { useModuleRegistry } from "../../../app/modules/useModuleRegistry";
import { formatGstPeriodDisplay } from "../../../shared/utils/monthPeriodParser";

type ConsoMissingModalProps = {
  missingPayload: ConsoMissingPayload;
  message?: string;
  isBusy?: boolean;
  onAction: (action: string) => void;
  onImportFolder?: () => void;
  onClose: () => void;
  availableActions?: string[];
};

const labelOrder = ["GSTR3B SysGen PDF", "GSTR3B PDF", "GSTR2B JSON", "GSTR1 ZIP", "GSTR1 PDF", "GSTR3B JSON", "ECL CSV", "ECrL CSV", "ECRR CSV"] as const;

export function ConsoMissingModal({ missingPayload, message, isBusy = false, onAction, onImportFolder, onClose, availableActions }: ConsoMissingModalProps) {
  const { hasModule } = useModuleRegistry();
  const modalRef = useModalAccessibility<HTMLDivElement>({ onClose });
  const activeLabels = labelOrder
    .map((label) => [label, missingPayload[label]] as const)
    .filter(([, periods]) => Array.isArray(periods) && periods.length > 0);
  const isDownloadFailurePrompt = /download failed/i.test(String(message || ""));
  const hasLedgerOnlyLabels = activeLabels.every(([label]) => label === "ECL CSV" || label === "ECrL CSV" || label === "ECRR CSV");

  const legacyActions = isDownloadFailurePrompt
    ? [
        { value: "proceed", label: "Continue with available periods" },
        { value: "cancel", label: "Close" },
      ]
    : hasLedgerOnlyLabels
      ? [
          { value: "proceed", label: "Export available periods" },
          { value: "cancel", label: "Cancel" },
        ]
    : [
        { value: "proceed", label: "Proceed with available periods" },
        ...(missingPayload["GSTR1 ZIP"]?.length ? [{ value: "download_gstr1", label: "Download missing GSTR1" }] : []),
        ...(missingPayload["GSTR2B JSON"]?.length ? [{ value: "download_2b", label: "Download missing GSTR2B" }] : []),
        ...(missingPayload["GSTR3B JSON"]?.length ? [{ value: "download_3b", label: "Download missing GSTR3B" }] : []),
        ...(missingPayload["GSTR1 PDF"]?.length ? [{ value: "download_gstr1_pdf", label: "Download missing GSTR1 PDFs" }] : []),
        ...(missingPayload["GSTR3B PDF"]?.length ? [{ value: "download_3b_pdf", label: "Download missing GSTR3B PDFs" }] : []),
        ...(missingPayload["GSTR3B SysGen PDF"]?.length ? [{ value: "download_3b_sysgen", label: "Download missing GSTR3B SysGen" }] : []),
        ...(activeLabels.length > 1 ? [{ value: "download_all", label: "Download all missing returns" }] : []),
        { value: "cancel", label: "Cancel" },
      ];
  const actionLabels = new Map(legacyActions.map((action) => [action.value, action.label]));
  const permittedActions = availableActions ?? (
    hasModule("download-pw")
      ? legacyActions.map((action) => action.value)
      : legacyActions.filter((action) => !action.value.startsWith("download_")).map((action) => action.value)
  );
  const explainUnavailableJson = availableActions != null && !isDownloadFailurePrompt
    && !hasModule("download-api") && !permittedActions.includes("download_3b");
  const actions = permittedActions
    .filter((action) => action !== "import_folder")
    .map((action) => ({ value: action, label: actionLabels.get(action) ?? action }))
    .filter((action) => actionLabels.has(action.value));

  return (
    <div className="client-modal-backdrop overview-modal-backdrop" role="presentation" onClick={onClose}>
      <div
        ref={modalRef}
        className="client-modal glass-panel overview-modal overview-modal--compact"
        role="dialog"
        aria-modal="true"
        aria-label="Download Required"
        tabIndex={-1}
        onClick={(event) => event.stopPropagation()}
      >
        <div className="glass-panel__shine" />
        <div className="overview-modal__header">
          <h2>Download Required</h2>
          <button className="icon-button" type="button" aria-label="Close" onClick={onClose}>
            x
          </button>
        </div>
        <WorkflowWaitingStatus />
        <p className="overview-modal__copy">
          {message?.trim() || "We&apos;re missing something."}
        </p>
        <div className="overview-modal__stack">
          {activeLabels.map(([label, periods]) => (
            <div key={label} className="overview-modal__section">
              <h3>{label}</h3>
              <p>{(periods ?? []).map(formatGstPeriodDisplay).join(", ")}</p>
              {label === "GSTR3B JSON" && explainUnavailableJson ? <p>Downloads require Direct API.</p> : null}
            </div>
          ))}
        </div>
        <div className="overview-modal__actions overview-modal__actions--stack">
          {onImportFolder && permittedActions.includes("import_folder") && !isDownloadFailurePrompt ? (
            <button
              className="pill-button pill-button--ghost"
              disabled={isBusy}
              type="button"
              onClick={onImportFolder}
            >
              Import missing returns from folder
            </button>
          ) : null}
          {actions.map((action) => (
            <button
              key={action.value}
              className="pill-button pill-button--ghost"
              disabled={isBusy}
              type="button"
              onClick={() => onAction(action.value)}
            >
              {action.label}
            </button>
          ))}
        </div>
      </div>
    </div>
  );
}
