import { Columns3Cog } from "lucide-react";
import { FileSelector } from "../../../../shared/components/FileSelector";
import type { BooksRecoUiConfig } from "../../booksRecoConfig";
import type { UploadedInputFile } from "../../purchaseRecoRecords";

type PurchaseRecoInputSectionProps = {
  config: BooksRecoUiConfig;
  purchaseFile: UploadedInputFile | null;
  isBusy: boolean;
  statusText: string;
  onBrowsePurchaseFile: () => Promise<boolean>;
  onSelectExistingPurchasePath?: (path: string) => Promise<void>;
  onUploadPurchaseFile: (file: File) => Promise<void>;
  onCreateTemplate: () => Promise<unknown>;
  onClearPurchaseFile: () => void;
  onOpenTally: () => void;
  onError: (message: string) => void;
  tallyButtonLabel: string;
  columnMapping?: { openModal: () => void; enabled: boolean; };
};

export function PurchaseRecoInputSection({
  config,
  purchaseFile,
  isBusy,
  statusText,
  onBrowsePurchaseFile,
  onSelectExistingPurchasePath,
  onUploadPurchaseFile,
  onCreateTemplate,
  onClearPurchaseFile,
  onOpenTally,
  onError,
  tallyButtonLabel, columnMapping,
}: PurchaseRecoInputSectionProps) {

  return (
    <section className="preco-basic__section ui-section-card">
      <div className="preco-basic__section-header ui-section-header">
        <h3>{config.workbookSectionTitle}</h3>
        <span className="preco-basic__status" title={statusText}>{statusText}</span>
      </div>
      <div className="preco-basic__stack">
        <div className="preco-basic__field">
          <span>{config.workbookLabel}</span>
          <div className="purchase-input-stack">
            <FileSelector
              ariaLabel={config.workbookLabel}
              accept={config.workbookExtensions.join(",")}
              allowedExtensions={[...config.workbookExtensions]}
              files={purchaseFile ? [{ id: purchaseFile.storedPath || purchaseFile.fileName, label: purchaseFile.fileName }] : []}
              placeholder="Paste/Drop here"
              disabled={isBusy}
              onBrowse={onBrowsePurchaseFile}
              onUploadFiles={async (files) => {
                const nextFile = files[0];
                if (!nextFile) {
                  return;
                }
                await onUploadPurchaseFile(nextFile);
              }}
              onSelectExistingPath={onSelectExistingPurchasePath}
              onRemoveFile={() => onClearPurchaseFile()}
              onError={onError}
            />
            <div className="purchase-input-actions purchase-input-actions--with-column-mappings">
              {config.templateEnabled ? <button
                type="button"
                className="purchase-button purchase-button--ghost purchase-button--small"
                onClick={async () => {
                  await onCreateTemplate();
                }}
                disabled={isBusy}
              >
                Template
              </button> : null}
              {config.tallyEnabled ? (
                <>
                  <button
                    type="button"
                    className="purchase-button purchase-button--ghost purchase-button--small"
                    onClick={onOpenTally}
                    disabled={isBusy}
                  >
                    {tallyButtonLabel}
                  </button>
                  <button
                    type="button"
                    className="purchase-button purchase-button--ghost purchase-button--small purchase-button--icon-only"
                    onClick={() => columnMapping?.openModal()}
                    disabled={isBusy || !columnMapping?.enabled}
                    aria-label="Column Mappings"
                    title="Column Mappings"
                  >
                    <Columns3Cog size={16} aria-hidden="true" />
                  </button>
                </>
              ) : null}
            </div>
          </div>
        </div>
      </div>
    </section>
  );
}
