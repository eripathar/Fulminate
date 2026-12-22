import { FileSelector } from "../../../../shared/components/FileSelector";
import { isRemoteBrowser } from "../../../../api/runtimeMode";
import type { UploadedInputFile } from "../../purchaseRecoRecords";

const ALLOWED_EXTENSIONS = [".xlsx", ".xls", ".csv"] as const;

type RandomRecoSourceSectionProps = {
  labelValue: string;
  file: UploadedInputFile | null;
  isBusy: boolean;
  disabled: boolean;
  note: string;
  onLabelChange: (value: string) => void;
  onBrowse: () => Promise<boolean>;
  onSelectExistingPath: (path: string) => Promise<void>;
  onUploadFile: (file: File) => Promise<void>;
  onCreateTemplate: () => Promise<void>;
  onClear: () => void;
  onError: (message: string) => void;
};

export function RandomRecoSourceSection({
  labelValue,
  file,
  isBusy,
  disabled,
  note,
  onLabelChange,
  onBrowse,
  onSelectExistingPath,
  onUploadFile,
  onCreateTemplate,
  onClear,
  onError,
}: RandomRecoSourceSectionProps) {
  const heading = labelValue.trim() || "Dataset";
  function runAction(action: () => Promise<unknown>, fallback: string) {
    onError("");
    void Promise.resolve(action()).catch((error) => {
      onError(error instanceof Error ? error.message : fallback);
    });
  }

  return (
    <section className="preco-basic__section ui-section-card" style={disabled ? { opacity: 0.55 } : undefined}>
      <div className="preco-basic__section-header ui-section-header">
        <input
          type="text"
          className="preco-basic__title-input"
          value={labelValue}
          maxLength={12}
          disabled={disabled || isBusy}
          aria-label={`${heading} output label`}
          onChange={(event) => onLabelChange(event.target.value)}
        />
      </div>
      <span className="preco-basic__status" title={file ? "Ready" : note}>{file ? "Ready" : note}</span>
      <div className="preco-basic__stack">
        <div className="preco-basic__field random-reco-source-box">
          <span>{heading} file</span>
          {disabled ? (
            <>
              <div className="file-selector random-reco-source-box__selector">
                <div className="file-selector__dropzone file-selector__dropzone--empty">
                  <span className="file-selector__placeholder" title={note}>{note}</span>
                </div>
              </div>
              <div className="random-reco-source-box__actions">
                <button type="button" className="purchase-button purchase-button--ghost purchase-button--small" disabled>
                  Browse
                </button>
                <button type="button" className="purchase-button purchase-button--ghost purchase-button--small" disabled>
                  Template
                </button>
              </div>
            </>
          ) : (
            <>
              <FileSelector
                ariaLabel={`${heading} file`}
                accept=".xlsx,.xls,.csv"
                allowedExtensions={Array.from(ALLOWED_EXTENSIONS)}
                files={file ? [{ id: file.storedPath || file.fileName, label: file.fileName }] : []}
                placeholder={`Paste/drop ${heading} file here`}
                disabled={isBusy}
                multiline
                maxVisibleRows={4}
                showBrowseButton={isRemoteBrowser()}
                onBrowse={onBrowse}
                onUploadFiles={async (files) => {
                  const nextFile = files[0];
                  if (!nextFile) {
                    return;
                  }
                  await onUploadFile(nextFile);
                }}
                onSelectExistingPath={onSelectExistingPath}
                onRemoveFile={onClear}
                onError={onError}
              />
              <div className="random-reco-source-box__actions">
                {!isRemoteBrowser() ? <button
                  type="button"
                  className="purchase-button purchase-button--ghost purchase-button--small"
                  disabled={isBusy}
                  onClick={() => runAction(onBrowse, `Failed to browse ${heading.toLowerCase()} file.`)}
                >
                  Browse
                </button> : null}
                <button
                  type="button"
                  className="purchase-button purchase-button--ghost purchase-button--small"
                  disabled={isBusy}
                  onClick={() => runAction(onCreateTemplate, `Failed to create ${heading.toLowerCase()} template.`)}
                >
                  Template
                </button>
              </div>
            </>
          )}
        </div>
      </div>
    </section>
  );
}

type CompactCheckboxProps = {
  checked: boolean;
  label: string;
  disabled?: boolean;
  onChange?: (checked: boolean) => void;
};

export function RandomRecoCompactCheckbox({ checked, label, disabled = false, onChange }: CompactCheckboxProps) {
    return (
      <label className={`purchase-check preco-basic__check${disabled ? " purchase-check--disabled" : ""}`}>
        <input className="ui-check__input" type="checkbox" checked={checked} disabled={disabled} onChange={onChange ? (event) => onChange(event.target.checked) : undefined} />
        <span>{label}</span>
      </label>
    );
}
