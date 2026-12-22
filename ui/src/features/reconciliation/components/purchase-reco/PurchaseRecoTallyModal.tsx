import { useMemo, useState } from "react";
import { FileSelector } from "../../../../shared/components/FileSelector";
import { PurchaseRecoModal } from "./PurchaseRecoModal";
import type { TallyState } from "./purchaseRecoFlowTypes";

type PurchaseRecoTallyModalProps = {
  tallyState: TallyState;
  isBusy: boolean;
  onClose: () => void;
  onBrowseTallyFile: (kind: "b2b" | "cdn") => Promise<boolean>;
  onSelectExistingTallyPath?: (kind: "b2b" | "cdn", path: string) => Promise<void>;
  onUploadTallyFile: (kind: "b2b" | "cdn", file: File) => Promise<void>;
  onSetTallySheet: (kind: "b2b" | "cdn", sheet: string) => void;
  onClearTallyFile: (kind: "b2b" | "cdn") => void;
  onSetIgnoreReverseCharge: (value: boolean) => void;
  onImportTally: () => Promise<void>;
  onFileError?: (message: string) => void;
};

export function PurchaseRecoTallyModal({
  tallyState,
  isBusy,
  onClose,
  onBrowseTallyFile,
  onSelectExistingTallyPath,
  onUploadTallyFile,
  onSetTallySheet,
  onClearTallyFile,
  onSetIgnoreReverseCharge,
  onImportTally,
  onFileError,
}: PurchaseRecoTallyModalProps) {
  const [error, setError] = useState("");
  const [isImportingTally, setIsImportingTally] = useState(false);
  const modalBusy = isBusy || isImportingTally;

  const statusText = useMemo(() => {
    if (isImportingTally) {
      return "Importing Tally data...";
    }
    if (tallyState.rowCount > 0 && tallyState.summary) {
      return tallyState.summary;
    }
    if (tallyState.b2bFile && tallyState.cdnFile) {
      return "B2B and CDN files loaded. Click Import when ready.";
    }
    if (tallyState.b2bFile) {
      return "B2B file loaded. Click Import when ready.";
    }
    if (tallyState.cdnFile) {
      return "CDN file loaded. Select B2B file to continue.";
    }
    return "Select the B2B Purchases file to continue.";
  }, [isImportingTally, tallyState.b2bFile, tallyState.cdnFile, tallyState.rowCount, tallyState.summary]);

  return (
    <PurchaseRecoModal
      title="Import Tally 2A file"
      width="compact"
      showEyebrow={false}
      onClose={onClose}
      actions={
        <>
          <button type="button" className="purchase-button purchase-button--ghost" onClick={onClose}>
            Cancel
          </button>
          <button
            type="button"
            className="purchase-button purchase-button--primary"
            disabled={modalBusy || !tallyState.b2bFile || !tallyState.b2bSheet}
            onClick={() => {
              setError("");
              setIsImportingTally(true);
              void onImportTally()
                .catch((importError) => {
                  const message = importError instanceof Error ? importError.message : "Tally import failed.";
                  setError(message);
                  onFileError?.(message);
                })
                .finally(() => {
                  setIsImportingTally(false);
                });
            }}
          >
            {modalBusy ? "Importing..." : tallyState.rowCount > 0 ? "Re-import" : "Import"}
          </button>
        </>
      }
    >
      <div className="preco-tally">
        {error ? <div className="purchase-inline-error">{error}</div> : null}
        {isImportingTally ? <div className="purchase-inline-note">Importing Tally data...</div> : null}
        {tallyState.warning ? <div className="purchase-inline-note">{tallyState.warning}</div> : null}

        <div className="preco-tally__stack">
          <div className="preco-basic__field">
            <span>B2B Purchases file</span>
            <FileSelector
              ariaLabel="B2B Purchases file"
              accept=".xlsx,.xls"
              allowedExtensions={[".xlsx", ".xls"]}
              files={tallyState.b2bFile ? [{ id: tallyState.b2bFile.storedPath || tallyState.b2bFile.fileName, label: tallyState.b2bFile.fileName }] : []}
              placeholder="Paste Path/file"
              disabled={modalBusy}
              onBrowse={() => onBrowseTallyFile("b2b")}
              onUploadFiles={async (files) => {
                const nextFile = files[0];
                if (!nextFile) {
                  return;
                }
                setError("");
                await onUploadTallyFile("b2b", nextFile);
              }}
              onSelectExistingPath={onSelectExistingTallyPath ? async (path) => {
                setError("");
                await onSelectExistingTallyPath("b2b", path);
              } : undefined}
              onRemoveFile={() => onClearTallyFile("b2b")}
              onError={(message) => { setError(message); onFileError?.(message); }}
            />
          </div>

          {tallyState.b2bFile && tallyState.b2bFile.sheetNames.length > 1 ? (
            <label className="preco-basic__field">
              <span>B2B sheet</span>
              <select
                className="preco-basic__select"
                value={tallyState.b2bSheet}
                onChange={(event) => onSetTallySheet("b2b", event.target.value)}
              >
                {tallyState.b2bFile.sheetNames.map((sheet) => (
                  <option key={sheet} value={sheet}>
                    {sheet}
                  </option>
                ))}
              </select>
            </label>
          ) : null}

          <div className="preco-basic__field">
            <span>Credit/Debit Notes file</span>
            <FileSelector
              ariaLabel="Credit/Debit Notes file"
              accept=".xlsx,.xls"
              allowedExtensions={[".xlsx", ".xls"]}
              files={tallyState.cdnFile ? [{ id: tallyState.cdnFile.storedPath || tallyState.cdnFile.fileName, label: tallyState.cdnFile.fileName }] : []}
              placeholder="Optional"
              disabled={modalBusy}
              onBrowse={() => onBrowseTallyFile("cdn")}
              onUploadFiles={async (files) => {
                const nextFile = files[0];
                if (!nextFile) {
                  return;
                }
                setError("");
                await onUploadTallyFile("cdn", nextFile);
              }}
              onSelectExistingPath={onSelectExistingTallyPath ? async (path) => {
                setError("");
                await onSelectExistingTallyPath("cdn", path);
              } : undefined}
              onRemoveFile={() => onClearTallyFile("cdn")}
              onError={(message) => { setError(message); onFileError?.(message); }}
            />
          </div>

          {tallyState.cdnFile && tallyState.cdnFile.sheetNames.length > 1 ? (
            <label className="preco-basic__field">
              <span>CDN sheet</span>
              <select
                className="preco-basic__select"
                value={tallyState.cdnSheet}
                onChange={(event) => onSetTallySheet("cdn", event.target.value)}
              >
                {tallyState.cdnFile.sheetNames.map((sheet) => (
                  <option key={sheet} value={sheet}>
                    {sheet}
                  </option>
                ))}
              </select>
            </label>
          ) : null}

            <label className="purchase-check preco-basic__check">
              <input
                className="ui-check__input"
                type="checkbox"
                checked={tallyState.ignoreReverseCharge}
                onChange={(event) => onSetIgnoreReverseCharge(event.target.checked)}
            />
            <span>Ignore Reverse Charge rows</span>
          </label>

          <p className="preco-tally__status">{statusText}</p>
        </div>
      </div>
    </PurchaseRecoModal>
  );
}
