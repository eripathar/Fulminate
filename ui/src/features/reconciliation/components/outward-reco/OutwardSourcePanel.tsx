import { Trash2 } from "lucide-react";
import { FileSelector } from "../../../../shared/components/FileSelector";
import type { OutwardSourceFile } from "../../outwardRecoApi";

type Props = {
  ewbEnabled: boolean;
  einvEnabled: boolean;
  ewbSourceKind: "gst_portal" | "ewaybill_portal";
  gstPortalFiles: OutwardSourceFile[];
  ewaybillPortalFiles: OutwardSourceFile[];
  einvoiceFiles: OutwardSourceFile[];
  disabled: boolean;
  onToggleEwb: (checked: boolean) => void;
  onToggleEinvoice: (checked: boolean) => void;
  onSourceKindChange: (kind: "gst_portal" | "ewaybill_portal") => void;
  onBrowse: (kind: "ewb" | "einv") => Promise<boolean>;
  onUpload: (kind: "ewb" | "einv", files: File[]) => Promise<void>;
  onSelectPath: (kind: "ewb" | "einv", path: string) => Promise<void>;
  onRemove: (kind: "ewb" | "einv", id: string) => void;
  onClear: (kind: "ewb" | "einv") => void;
  onCreateEwbTemplate: () => Promise<void>;
  onError: (message: string) => void;
};

export function OutwardSourcePanel(props: Props) {
  const ewbFiles = props.ewbSourceKind === "gst_portal" ? props.gstPortalFiles : props.ewaybillPortalFiles;
  return (
    <section className="preco-basic__section ui-section-card outward-source-panel">
      <div className="preco-basic__section-header ui-section-header">
        <h3>Reconcile With</h3>
      </div>

      <SourceHeading
        label="E-Way Bill"
        checked={props.ewbEnabled}
        disabled={props.disabled}
        onChange={props.onToggleEwb}
        onClear={() => props.onClear("ewb")}
      />
      {props.ewbEnabled ? (
        <div className="outward-ewb-box">
          <div className="outward-source-tabs" role="group" aria-label="E-Way Bill source">
            <button
              type="button"
              className={`outward-source-tabs__option${props.ewbSourceKind === "gst_portal" ? " outward-source-tabs__option--active" : ""}`}
              aria-pressed={props.ewbSourceKind === "gst_portal"}
              onClick={() => props.onSourceKindChange("gst_portal")}
              disabled={props.disabled}
            >
              GST Portal
            </button>
            <button
              type="button"
              className={`outward-source-tabs__option${props.ewbSourceKind === "ewaybill_portal" ? " outward-source-tabs__option--active" : ""}`}
              aria-pressed={props.ewbSourceKind === "ewaybill_portal"}
              onClick={() => props.onSourceKindChange("ewaybill_portal")}
              disabled={props.disabled}
            >
              EWB Portal
            </button>
          </div>
          <FileSelector
            ariaLabel="E-Way Bill files"
            accept=".csv,.xls,.xlsx,.zip"
            allowedExtensions={[".csv", ".xls", ".xlsx", ".zip"]}
            files={ewbFiles.map((file) => ({ id: file.path, label: `${file.fileName}${file.detected ? " - Auto-detected" : ""}` }))}
            placeholder="Paste/drop one or more EWB files here"
            multiple
            maxVisibleRows={3}
            disabled={props.disabled}
            showBrowseButton={false}
            onBrowse={() => props.onBrowse("ewb")}
            onUploadFiles={(files) => props.onUpload("ewb", files)}
            onSelectExistingPath={(path) => props.onSelectPath("ewb", path)}
            onRemoveFile={(id) => props.onRemove("ewb", id)}
            onError={props.onError}
          />
          <div className="outward-source-actions">
            <button
              type="button"
              className="purchase-button purchase-button--ghost purchase-button--small"
              onClick={() => void props.onBrowse("ewb")}
              disabled={props.disabled}
            >
              Browse
            </button>
            <button
              type="button"
              className="purchase-button purchase-button--ghost purchase-button--small"
              disabled={props.disabled}
              onClick={() => void props.onCreateEwbTemplate()}
            >
              Template
            </button>
          </div>
        </div>
      ) : null}

      <SourceHeading
        label="E-Invoice"
        checked={false}
        disabled
        onChange={props.onToggleEinvoice}
        onClear={() => props.onClear("einv")}
        note="Phase 2"
      />
      {false ? (
        <div className="outward-einv-box">
          <FileSelector
            ariaLabel="E-Invoice files"
            accept=".xls,.xlsx"
            allowedExtensions={[".xls", ".xlsx"]}
            files={props.einvoiceFiles.map((file) => ({ id: file.path, label: `${file.fileName}${file.detected ? " - Auto-detected" : ""}` }))}
            placeholder="Paste/drop one or more E-Invoice files here"
            multiple
            maxVisibleRows={3}
            disabled={props.disabled}
            showBrowseButton={false}
            onBrowse={() => props.onBrowse("einv")}
            onUploadFiles={(files) => props.onUpload("einv", files)}
            onSelectExistingPath={(path) => props.onSelectPath("einv", path)}
            onRemoveFile={(id) => props.onRemove("einv", id)}
            onError={props.onError}
          />
          <div className="outward-source-actions">
            <button
              type="button"
              className="purchase-button purchase-button--ghost purchase-button--small"
              onClick={() => void props.onBrowse("einv")}
              disabled={props.disabled}
            >
              Browse
            </button>
            <button
              type="button"
              className="purchase-button purchase-button--ghost purchase-button--small"
              disabled={props.disabled}
              title="Pending"
            >
              Template
            </button>
          </div>
        </div>
      ) : null}
    </section>
  );
}

function SourceHeading({
  label,
  checked,
  disabled,
  onChange,
  onClear,
  note,
}: {
  label: string;
  checked: boolean;
  disabled: boolean;
  onChange: (checked: boolean) => void;
  onClear: () => void;
  note?: string;
}) {
  return (
    <div className="outward-source-heading">
      <label className="purchase-check preco-basic__check">
        <input type="checkbox" checked={checked} disabled={disabled} onChange={(event) => onChange(event.target.checked)} />
        <span>{label}{note ? ` (${note})` : ""}</span>
      </label>
      <button type="button" className="outward-clear-icon" title={`Clear all ${label} files`} aria-label={`Clear all ${label} files`} disabled={disabled} onClick={onClear}>
        <Trash2 size={14} aria-hidden="true" />
      </button>
    </div>
  );
}
