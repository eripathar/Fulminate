import { ChevronDown, X } from "lucide-react";
import { isRemoteBrowser } from "../../api/runtimeMode";
import { useEffect, useMemo, useRef, useState, type CSSProperties, type DragEvent, type KeyboardEvent, type MouseEvent, type ReactNode } from "react";
import "../../styles/file-selector.css";
import { extractFilesFromClipboard, extractPathFromClipboard, isAcceptedFileName } from "./fileSelectorUtils";

export type FileSelectorItem = {
  id: string;
  label: string;
};

type FileSelectorProps = {
  ariaLabel: string;
  accept: string;
  allowedExtensions: readonly string[];
  files: readonly FileSelectorItem[];
  placeholder: string;
  disabled?: boolean;
  multiple?: boolean;
  multiline?: boolean;
  maxVisibleRows?: number;
  browseLabel?: string;
  /** Shows this icon instead of the Browse text; the text remains the accessible name. */
  browseIcon?: ReactNode;
  required?: boolean;
  /** From this many files, one "N files" button replaces the chips and calls onOpenSummary. */
  summaryFrom?: number;
  summaryExpanded?: boolean;
  onOpenSummary?: () => void;
  renderFileLabel?: (file: FileSelectorItem) => ReactNode;
  browseLoadingLabel?: string;
  showBrowseButton?: boolean;
  browseOnDropzoneKeyboard?: boolean;
  compactTabOrder?: boolean;
  autoFocus?: boolean;
  showTooltips?: boolean;
  loading?: boolean;
  onBrowse?: () => Promise<boolean | void>;
  onUploadFiles: (files: File[]) => Promise<void>;
  onSelectExistingPath?: (path: string) => Promise<void>;
  onRemoveFile: (id: string) => void;
  onError: (message: string) => void;
  actionButton?: {
    label: string;
    icon?: ReactNode;
    onClick: () => Promise<void> | void;
    disabled?: boolean;
  };
  allowRemove?: boolean;
};

function formatExtensionList(allowedExtensions: readonly string[]): string {
  return allowedExtensions.length ? allowedExtensions.join(", ") : "supported";
}

export function FileSelector({
  ariaLabel,
  accept,
  allowedExtensions,
  files,
  placeholder,
  disabled = false,
  multiple = false,
  multiline,
  maxVisibleRows = 5,
  browseLabel = "Browse",
  browseIcon,
  required = false,
  summaryFrom,
  summaryExpanded = false,
  onOpenSummary,
  renderFileLabel,
  browseLoadingLabel = "Loading...",
  showBrowseButton = true,
  browseOnDropzoneKeyboard = true,
  compactTabOrder = false,
  autoFocus = false,
  showTooltips = true,
  loading = false,
  onBrowse,
  onUploadFiles,
  onSelectExistingPath,
  onRemoveFile,
  onError,
  actionButton,
  allowRemove = true,
}: FileSelectorProps) {
  const inputRef = useRef<HTMLInputElement | null>(null);
  const dropzoneRef = useRef<HTMLDivElement | null>(null);
  useEffect(() => { if (autoFocus) dropzoneRef.current?.focus(); }, [autoFocus]);
  const [localBusy, setLocalBusy] = useState(false);
  const [dragActive, setDragActive] = useState(false);
  const isProcessing = loading || localBusy;
  const isBusy = disabled || isProcessing;
  const acceptsText = useMemo(() => formatExtensionList(allowedExtensions), [allowedExtensions]);
  const isFilled = files.length > 0;
  const isMultiLine = multiline ?? (multiple || files.length > 1);
  const hasBrowseButton = showBrowseButton;
  const hasActionButton = Boolean(actionButton);
  const rowColumnsClass = (hasBrowseButton && hasActionButton ? " file-selector__row--triple" : hasBrowseButton || hasActionButton ? " file-selector__row--dual" : " file-selector__row--single")
    + (hasBrowseButton && browseIcon ? " file-selector__row--icon" : "");
  const cssVars = { "--file-selector-max-rows": String(maxVisibleRows) } as CSSProperties;

  async function runBusyAction(action: () => Promise<void>) {
    setLocalBusy(true);
    try {
      await action();
    } finally {
      setLocalBusy(false);
    }
  }

  async function uploadSelectedFiles(nextFiles: File[]) {
    const validFiles = nextFiles.filter((file) => isAcceptedFileName(file.name, allowedExtensions));
    if (validFiles.length !== nextFiles.length) {
      onError(`Only ${acceptsText} files are supported for ${ariaLabel.toLowerCase()}.`);
      return;
    }
    if (validFiles.length === 0) {
      return;
    }
    onError("");
    await runBusyAction(async () => {
      await onUploadFiles(validFiles);
    });
  }

  async function handleBrowseClick() {
    if (isBusy) {
      return;
    }
    onError("");
    let handled = false;
    if (onBrowse) {
      handled = Boolean(await onBrowse());
    }
    if (!handled) {
      inputRef.current?.click();
    }
  }

  async function handleSelectExistingPath(path: string) {
    if (isRemoteBrowser()) {
      onError("Select a file on this PC to upload it. Host paths are unavailable remotely.");
      return;
    }
    if (!onSelectExistingPath) {
      onError("Choose the file with Browse or drop the file here.");
      return;
    }
    if (!isAcceptedFileName(path, allowedExtensions)) {
      onError(`Only ${acceptsText} files are supported for ${ariaLabel.toLowerCase()}.`);
      return;
    }
    onError("");
    await runBusyAction(async () => {
      await onSelectExistingPath(path);
    });
  }

  function focusDropzone(event: MouseEvent<HTMLDivElement>) {
    event.preventDefault();
    event.stopPropagation();
    if (!isBusy) {
      dropzoneRef.current?.focus();
    }
  }

  function handleKeyDown(event: KeyboardEvent<HTMLDivElement>) {
    if (isBusy) {
      return;
    }
    if (compactTabOrder && allowRemove && files.length === 1 && (event.key === "Delete" || event.key === "Backspace")) {
      event.preventDefault();
      onRemoveFile(files[0].id);
      return;
    }
    if (!browseOnDropzoneKeyboard) {
      return;
    }
    if (event.key === "Enter" || event.key === " ") {
      event.preventDefault();
      void handleBrowseClick().catch((error) => {
        onError(error instanceof Error ? error.message : `Failed to browse ${ariaLabel.toLowerCase()}.`);
      });
    }
  }

  function handleDrop(event: DragEvent<HTMLDivElement>) {
    event.preventDefault();
    setDragActive(false);
    if (isBusy) {
      return;
    }
    const droppedFiles = Array.from(event.dataTransfer.files ?? []);
    if (droppedFiles.length === 0) {
      onError(`Only ${acceptsText} files are supported for ${ariaLabel.toLowerCase()}.`);
      return;
    }
    void uploadSelectedFiles(droppedFiles).catch((error) => {
      onError(error instanceof Error ? error.message : `Failed to upload ${ariaLabel.toLowerCase()}.`);
    });
  }

  return (
    <div className={`file-selector${isMultiLine ? " file-selector--multi" : ""}`} style={cssVars}>
      <div className={`file-selector__row${rowColumnsClass}`}>
        <div
          ref={dropzoneRef}
          className={`file-selector__dropzone${isFilled ? " file-selector__dropzone--filled" : " file-selector__dropzone--empty"}${isMultiLine ? " file-selector__dropzone--multi" : ""}${dragActive ? " file-selector__dropzone--drag-active" : ""}`}
          tabIndex={isBusy ? -1 : 0}
          role="textbox"
          aria-label={ariaLabel}
          aria-readonly="true"
          aria-required={required || undefined}
          aria-keyshortcuts={compactTabOrder && allowRemove && files.length === 1 ? "Delete Backspace" : undefined}
          title={!showTooltips ? undefined : onSelectExistingPath ? `Paste a copied file path from Windows Explorer, or drop ${ariaLabel.toLowerCase()} here.` : `Drop ${ariaLabel.toLowerCase()} here or use Browse.`}
          onClick={focusDropzone}
          onKeyDown={handleKeyDown}
          onDragEnter={(event) => { event.preventDefault(); if (!isBusy) setDragActive(true); }}
          onDragLeave={() => setDragActive(false)}
          onDragOver={(event) => { event.preventDefault(); if (!isBusy) setDragActive(true); }}
          onDrop={handleDrop}
          onPaste={(event) => {
            if (isBusy) {
              return;
            }
            const clipboardFiles = extractFilesFromClipboard(event);
            if (clipboardFiles.length > 0) {
              event.preventDefault();
              void uploadSelectedFiles(clipboardFiles).catch((error) => {
                onError(error instanceof Error ? error.message : `Failed to upload ${ariaLabel.toLowerCase()}.`);
              });
              return;
            }
            const pastedPath = extractPathFromClipboard(event);
            if (!pastedPath) {
              onError(`Paste a copied ${acceptsText} file path from Windows Explorer for ${ariaLabel.toLowerCase()}.`);
              return;
            }
            event.preventDefault();
            void handleSelectExistingPath(pastedPath).catch((error) => {
              onError(error instanceof Error ? error.message : `Failed to select ${ariaLabel.toLowerCase()}.`);
            });
          }}
        >
          {isFilled && onOpenSummary && summaryFrom !== undefined && files.length >= summaryFrom ? (
            <div className="file-selector__files">
              <button
                type="button"
                className="file-selector__chip file-selector__summary"
                aria-haspopup="dialog"
                aria-expanded={summaryExpanded}
                aria-label={`${files.length} files in ${ariaLabel}. Show the list`}
                disabled={isBusy}
                onKeyDown={(event) => event.stopPropagation()}
                onClick={(event) => {
                  event.stopPropagation();
                  onOpenSummary();
                }}
              >
                <ChevronDown size={13} aria-hidden="true" />
                <span className="file-selector__chip-name">{files.length} files</span>
              </button>
            </div>
          ) : isFilled ? (
            <div className={`file-selector__files${isMultiLine ? " file-selector__files--multi" : ""}`}>
              {files.map((file) => (
                <div key={file.id} className="file-selector__chip">
                  <span className="file-selector__chip-name" title={showTooltips ? file.label : undefined}>
                    {renderFileLabel ? renderFileLabel(file) : file.label}
                  </span>
                  {allowRemove ? <button
                    type="button"
                    tabIndex={compactTabOrder ? -1 : undefined}
                    className="file-selector__chip-clear"
                    onClick={(event) => {
                      event.stopPropagation();
                      onRemoveFile(file.id);
                    }}
                    disabled={isBusy}
                    aria-label={`Remove ${file.label}`}
                  >
                    <X size={11} aria-hidden="true" />
                  </button> : null}
                </div>
              ))}
            </div>
          ) : (
            <span className="file-selector__placeholder" title={showTooltips ? placeholder : undefined}>{placeholder}</span>
          )}
          {isProcessing ? (
            <span
              className={`file-selector__spinner${isMultiLine ? " file-selector__spinner--multi" : ""}`}
              aria-hidden="true"
            />
          ) : null}
        </div>
        {showBrowseButton ? (
          <button
            type="button"
            tabIndex={compactTabOrder ? -1 : undefined}
            className={`purchase-button purchase-button--ghost purchase-button--small file-selector__browse${browseIcon ? " file-selector__browse--icon" : ""}`}
            aria-label={browseIcon ? `${browseLabel} ${ariaLabel}` : undefined}
            title={browseIcon ? browseLabel : undefined}
            onClick={() => {
              void handleBrowseClick().catch((error) => {
                onError(error instanceof Error ? error.message : `Failed to browse ${ariaLabel.toLowerCase()}.`);
              });
            }}
            disabled={isBusy}
          >
            {browseIcon ?? (isProcessing ? browseLoadingLabel : browseLabel)}
          </button>
        ) : null}
        {actionButton ? (
          <button
            type="button"
            className="purchase-button purchase-button--ghost purchase-button--small file-selector__action"
            onClick={() => {
              onError("");
              void Promise.resolve(actionButton.onClick()).catch((error) => {
                onError(error instanceof Error ? error.message : `Failed to run ${actionButton.label.toLowerCase()}.`);
              });
            }}
            disabled={isBusy || Boolean(actionButton.disabled)}
          >
            {actionButton.label}
            {actionButton.icon}
          </button>
        ) : null}
      </div>

      <input
        ref={inputRef}
        type="file"
        hidden
        accept={accept}
        multiple={multiple}
        onChange={(event) => {
          const selectedFiles = Array.from(event.target.files ?? []);
          if (selectedFiles.length > 0) {
            void uploadSelectedFiles(selectedFiles).catch((error) => {
              onError(error instanceof Error ? error.message : `Failed to upload ${ariaLabel.toLowerCase()}.`);
            });
          }
          event.target.value = "";
        }}
      />
    </div>
  );
}
