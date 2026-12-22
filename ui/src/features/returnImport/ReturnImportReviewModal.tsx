import { PurchaseRecoModal } from "../reconciliation/components/purchase-reco/PurchaseRecoModal";
import type { ReturnImportReview } from "./records";
import "../../styles/purchase-modal-shell.css";
import "../../styles/purchase-preview-tables.css";
import "../../styles/purchase-reco-prologue.css";
import "../../styles/return-import.css";

type ReturnImportReviewModalProps = {
  review: ReturnImportReview;
  selectedIds: string[];
  conflictAction: "skip" | "replace";
  isBusy: boolean;
  message: string;
  onSelectedIdsChange: (ids: string[]) => void;
  onConflictActionChange: (action: "skip" | "replace") => void;
  onChooseAnotherFolder: () => void;
  onImport: () => void;
  onClose: () => void;
};

export function ReturnImportReviewModal({
  review,
  selectedIds,
  conflictAction,
  isBusy,
  message,
  onSelectedIdsChange,
  onConflictActionChange,
  onChooseAnotherFolder,
  onImport,
  onClose,
}: ReturnImportReviewModalProps) {
  const selectableIds = review.items.filter((item) => item.selectable).map((item) => item.itemId);
  const allSelected = selectableIds.length > 0 && selectableIds.every((id) => selectedIds.includes(id));
  const hasDifferentConflict = review.items.some(
    (item) => item.selectable && item.conflictKind === "different_existing",
  );

  const toggleItem = (itemId: string) => {
    onSelectedIdsChange(
      selectedIds.includes(itemId)
        ? selectedIds.filter((id) => id !== itemId)
        : [...selectedIds, itemId],
    );
  };

  return (
    <PurchaseRecoModal
      title="Review Return Import"
      subtitle={`${review.scannedFiles} root-level file(s) scanned`}
      width="wide"
      backdropClassName="return-import-backdrop"
      showEyebrow={false}
      onClose={onClose}
      actions={(
        <>
          <button type="button" className="purchase-button purchase-button--ghost" disabled={isBusy} onClick={onChooseAnotherFolder}>
            Choose another folder
          </button>
          <button type="button" className="purchase-button purchase-button--ghost" disabled={isBusy} onClick={onClose}>
            Cancel
          </button>
          <button type="button" className="purchase-button purchase-button--primary" disabled={isBusy || selectedIds.length === 0} onClick={onImport}>
            Import selected ({selectedIds.length})
          </button>
        </>
      )}
    >
      <div className="return-import-review">
        <div className="return-import-summary">
          <span>Missing matches: {review.summary.requestedMissing}</span>
          <span>Other valid: {review.summary.otherValid}</span>
          <span>Invalid/incomplete: {review.summary.invalid}</span>
          <span>Already imported: {review.summary.alreadyImported}</span>
        </div>
        {message ? <p className="purchase-review-note return-import-message">{message}</p> : null}
        <div className="purchase-prologue-toggle-row purchase-prologue-toggle-row--compact">
          <button
            type="button"
            className="purchase-button purchase-button--ghost purchase-button--small"
            disabled={isBusy || selectableIds.length === 0}
            onClick={() => onSelectedIdsChange(allSelected ? [] : selectableIds)}
          >
            {allSelected ? "Clear all" : "Select all valid files"}
          </button>
          <span className="purchase-review-note">Missing returns are selected automatically. Other valid returns are optional.</span>
        </div>
        {hasDifferentConflict ? (
          <section className="purchase-section-card return-import-conflicts">
            <strong>Different destination files already exist</strong>
            <label className="purchase-radio">
              <input type="radio" name="returnImportConflict" checked={conflictAction === "skip"} onChange={() => onConflictActionChange("skip")} />
              <span>Skip existing files</span>
            </label>
            <label className="purchase-radio">
              <input type="radio" name="returnImportConflict" checked={conflictAction === "replace"} onChange={() => onConflictActionChange("replace")} />
              <span>Replace existing files</span>
            </label>
          </section>
        ) : null}
        <div className="purchase-table-wrap purchase-prologue-table-wrap return-import-table-wrap">
          <table className="purchase-table purchase-prologue-table">
            <thead>
              <tr>
                <th />
                <th>Return</th>
                <th>Period</th>
                <th>Source file</th>
                <th>Import name</th>
                <th>Status</th>
                <th>SHA-256</th>
              </tr>
            </thead>
            <tbody>
              {review.items.map((item) => (
                <tr key={item.itemId} className={!item.selectable ? "return-import-row--blocked" : ""}>
                  <td>
                    <input
                      type="checkbox"
                      className="ui-check__input"
                      checked={selectedIds.includes(item.itemId)}
                      disabled={!item.selectable || isBusy}
                      aria-label={`Select ${item.label} ${item.periodLabel}`}
                      onChange={() => toggleItem(item.itemId)}
                    />
                  </td>
                  <td>{item.label}</td>
                  <td>{item.periodLabel || "-"}</td>
                  <td title={item.sourceNames.join(", ")}>{item.sourceNames.join(", ")}</td>
                  <td>{item.destinationName || "-"}</td>
                  <td>
                    <strong>{item.requestedMissing ? "Missing return" : item.status.replace(/_/g, " ")}</strong>
                    {item.reason ? <small>{item.reason}</small> : null}
                  </td>
                  <td className="u-mono-code" title={item.sourceSha256}>{item.sourceSha256.slice(0, 12) || "-"}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </div>
    </PurchaseRecoModal>
  );
}
