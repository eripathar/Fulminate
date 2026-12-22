import { useMemo } from "react";
import { useModalAccessibility } from "../../../shared/hooks/useModalAccessibility";
import type { DownloadSelectionItem } from "../records";

type DownloadsConflictModalProps = {
  existingItems: DownloadSelectionItem[];
  directItemsCount: number;
  onClose: () => void;
  onSkipExisting: () => void;
  onOverwriteExisting: () => void;
};

function formatFileLabel(item: DownloadSelectionItem, fileName: string): string {
  return `${item.periodLabel} | ${item.columnLabel} | ${fileName}`;
}

export function DownloadsConflictModal({
  existingItems,
  directItemsCount,
  onClose,
  onSkipExisting,
  onOverwriteExisting,
}: DownloadsConflictModalProps) {
  const modalRef = useModalAccessibility<HTMLElement>({ onClose, closeOnEscape: true });
  const fileRows = useMemo(
    () =>
      existingItems.flatMap((item) => item.existingFiles.length
        ? item.existingFiles.map((file) => ({ key: `${item.key}:${file.filePath}:${file.fileName}`, label: formatFileLabel(item, file.fileName) }))
        : [{ key: item.key, label: `${item.periodLabel} | ${item.groupLabel} | ${item.columnLabel}` }]),
    [existingItems],
  );

  return (
    <div className="downloads-modal-shell" role="presentation">
      <section
        ref={modalRef}
        aria-labelledby="downloads-conflict-title"
        aria-modal="true"
        className="downloads-modal downloads-modal--conflicts"
        role="dialog"
        tabIndex={-1}
      >
        <header className="downloads-modal__header">
          <div>
            <p className="downloads-modal__eyebrow">Existing Files</p>
            <h2 id="downloads-conflict-title">Selected downloads already exist</h2>
          </div>
          <button className="ghost-button" type="button" onClick={onClose}>
            Cancel
          </button>
        </header>
        <div className="downloads-modal__body">
          <p className="downloads-modal__message">
            {directItemsCount
              ? `${directItemsCount} missing or corrupt selection(s) will continue directly. Choose how to handle the existing files below.`
              : "Choose how to handle the existing files below."}
          </p>
          <div className="downloads-modal__stats">
            <div>
              <span>Existing selections</span>
              <strong>{existingItems.length}</strong>
            </div>
            <div>
              <span>Files in conflict</span>
              <strong>{fileRows.length}</strong>
            </div>
          </div>
          <div className="downloads-conflicts-list">
            {fileRows.map((row) => (
              <p key={row.key}>{row.label}</p>
            ))}
          </div>
          <div className="downloads-modal__actions">
            <button className="ghost-button" type="button" onClick={onSkipExisting}>
              Skip Existing
            </button>
            <button className="downloads-primary-button" type="button" onClick={onOverwriteExisting}>
              Overwrite Existing
            </button>
          </div>
        </div>
      </section>
    </div>
  );
}
