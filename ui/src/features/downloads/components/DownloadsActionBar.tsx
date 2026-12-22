import type { Ref } from "react";

type DownloadsActionBarProps = {
  downloadButtonRef?: Ref<HTMLButtonElement>;
  selectedCount: number;
  isBusy: boolean;
  canOpenFolder: boolean;
  validate: boolean;
  canValidate: boolean;
  onClear: () => void;
  onDownload: () => void;
  onExport: () => void;
  onOpenFolder: () => void;
  onValidateChange: (checked: boolean) => void;
  isRescanning?: boolean;
  needsRebuild?: boolean;
  onRescan?: () => void;
};

export function DownloadsActionBar({
  downloadButtonRef,
  selectedCount,
  isBusy,
  canOpenFolder,
  validate,
  canValidate,
  onClear,
  onDownload,
  onExport,
  onOpenFolder,
  onValidateChange,
  isRescanning,
  needsRebuild,
  onRescan,
}: DownloadsActionBarProps) {
  return (
    <div className="downloads-action-bar">
      <p className="downloads-action-bar__count">
        <strong>{selectedCount}</strong> selected
      </p>
      <div className="downloads-action-bar__buttons">
        {onRescan ? <button className="ghost-button downloads-action-button" disabled={isRescanning || isBusy} type="button" onClick={onRescan}>
          {isRescanning ? "Rescanning..." : needsRebuild ? "Rebuild index" : "Rescan files"}
        </button> : null}
        <button className="ghost-button downloads-action-button" disabled={!selectedCount || isBusy} type="button" onClick={onClear}>
          Clear selection
        </button>
        <div className="downloads-action-button-wrap">
          <button className="ghost-button downloads-action-button downloads-action-button--toggle" disabled={!selectedCount || isBusy} type="button" onClick={onExport}>
            Export
          </button>
          <label
            className="downloads-action-inline-toggle"
            title={canValidate ? "With validation" : "Validation not available for current selection"}
          >
            <input
              checked={validate}
              disabled={!canValidate || isBusy}
              type="checkbox"
              aria-label="With validation"
              onChange={(event) => onValidateChange(event.target.checked)}
            />
          </label>
        </div>
        <button className="ghost-button downloads-action-button downloads-action-button--open-folder" disabled={!canOpenFolder} type="button" onClick={onOpenFolder}>
          Open Folder
        </button>
        <button ref={downloadButtonRef} className="downloads-primary-button downloads-action-button" aria-disabled={!selectedCount || isBusy} type="button" onClick={() => { if (selectedCount && !isBusy) onDownload(); }}>
          {isBusy ? "Downloading..." : "Download"}
        </button>
      </div>
    </div>
  );
}
