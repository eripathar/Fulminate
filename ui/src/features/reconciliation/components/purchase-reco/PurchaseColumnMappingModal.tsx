import { Eye, Sparkles, Table2, X } from "lucide-react";
import { useEffect, useState } from "react";
import { useModalAccessibility } from "../../../../shared/hooks/useModalAccessibility";
import type { PurchaseMappingInspection } from "../../purchaseColumnMappingApi";

type Props = {
  inspection: PurchaseMappingInspection | null; error: string; loading: boolean; onClose: () => void;
  onClearError: () => void;
  onPreview: (headerRow: number, mapping: Record<string, number>) => Promise<PurchaseMappingInspection | null>;
  onRefreshHeaderRow: (headerRow: number) => Promise<PurchaseMappingInspection | null>;
  onRefreshSheet: (sheetName: string) => Promise<PurchaseMappingInspection | null>;
  onApply: (inspection: PurchaseMappingInspection) => void;
};

const requiredFields = [["Supplier GSTIN", "Required"], ["Invoice number", "Required"], ["Invoice Date", "Required"], ["Document type", "Optional"], ["Taxable value", "Required"]] as const;
const individualTaxHeads = ["IGST", "CGST", "SGST", "Cess"];

export function PurchaseColumnMappingModal({ inspection, error, loading, onClose, onClearError, onPreview, onRefreshHeaderRow, onRefreshSheet, onApply }: Props) {
  const modalRef = useModalAccessibility<HTMLElement>({ onClose });
  const [screen, setScreen] = useState<"mapping" | "headers" | "preview">("mapping");
  const [mapping, setMapping] = useState<Record<string, number>>({});
  const [pendingHeaderRow, setPendingHeaderRow] = useState(1);
  useEffect(() => {
    if (inspection) {
      setMapping(inspection.column_mapping);
      setPendingHeaderRow(inspection.header_row);
    }
  }, [inspection]);

  const columns = inspection?.source_columns ?? [];
  const change = (field: string, value: string) => setMapping((current) => {
    const next = { ...current };
    const index = Number(value);
    if (index) next[field] = index;
    else delete next[field];
    return next;
  });
  const preview = async () => {
    const result = await onPreview(inspection?.header_row ?? 1, mapping);
    if (result) setScreen("preview");
  };
  const openHeaderPicker = () => {
    setPendingHeaderRow(inspection?.header_row ?? 1);
    setScreen("headers");
  };
  const continueMapping = async () => {
    if (!inspection) return;
    if (pendingHeaderRow === inspection.header_row) {
      setScreen("mapping");
      return;
    }
    const result = await onRefreshHeaderRow(pendingHeaderRow);
    if (result) {
      setMapping(result.column_mapping);
      setPendingHeaderRow(result.header_row);
      setScreen("mapping");
    }
  };
  const changeSheet = async (sheetName: string) => {
    const result = await onRefreshSheet(sheetName);
    if (result) {
      setMapping(result.column_mapping);
      setPendingHeaderRow(result.header_row);
    }
  };
  const fields: [string, string][] = [
    ...requiredFields.map(([field, priority]) => [field, priority] as [string, string]),
    ...individualTaxHeads.map((field) => [field, "Recommended"] as [string, string]),
    ["Supplier name", "Recommended"], ["Invoice Value", "Optional"],
    ["Total Tax", individualTaxHeads.some((field) => !mapping[field]) ? "Recommended" : "Optional"],
    ["Books S.No.", "Optional"],
  ];

  return <div className="column-stitch-backdrop" onMouseDown={loading ? undefined : onClose}>
    <section ref={modalRef} className="column-stitch-modal" role="dialog" aria-modal="true" aria-label={screen === "headers" ? "Define Header Row" : "Map Workbook Columns"} tabIndex={-1} onMouseDown={(event) => event.stopPropagation()}>
      <header className="column-stitch-header">
        <h2>{screen === "headers" ? "Define Header Row" : "Map Workbook Columns"}</h2>
        <button type="button" className="column-stitch-close" onClick={onClose} aria-label="Close" disabled={loading}><X size={22} /></button>
        {screen === "mapping" ? <div className="column-stitch-toolbar">
          {inspection && inspection.sheet_names.length > 1 ? <label className="column-stitch-token">SHEET:
            <select value={inspection.sheet_name} disabled={loading} onChange={(event) => void changeSheet(event.target.value)}>
              {inspection.sheet_names.map((sheet) => <option key={sheet} value={sheet}>{sheet}</option>)}
            </select>
          </label> : <span className="column-stitch-token">SHEET: <strong>{inspection?.sheet_name || "Purchase workbook"}</strong></span>}
          <button type="button" className="column-stitch-token" onClick={openHeaderPicker}>HEADER ROW: <strong>Row {inspection?.header_row ?? 1}</strong><Eye size={16} /></button>
          <button type="button" className="column-stitch-automap" onClick={() => inspection && setMapping(inspection.column_mapping)}><Sparkles size={16} /> AUTO-MAP FIELDS</button>
        </div> : null}
        {screen === "mapping" ? <div className="column-stitch-headings"><span>REQUIRED COLUMNS</span><span>WORKBOOK COLUMN</span></div> : null}
      </header>
      <main className="column-stitch-body">
        {error ? <p className="column-stitch-error">{error}</p> : null}
        {!inspection ? <p className="column-stitch-empty">{loading ? "Inspecting workbook…" : error ? "Workbook inspection failed. Close this dialog and select the workbook again." : "Select a supported workbook to inspect its columns."}</p> : screen === "headers" ? <HeaderScreen inspection={inspection} headerRow={pendingHeaderRow} disabled={loading} onSelect={setPendingHeaderRow} /> : screen === "preview" ? <PreviewScreen inspection={inspection} /> : <MappingScreen inspection={inspection} fields={fields} mapping={mapping} columns={columns} onChange={change} />}
      </main>
      <footer className="column-stitch-footer">
        {screen === "headers" ? <><button type="button" className="column-stitch-reset" disabled={loading} onClick={() => { onClearError(); setScreen("mapping"); }}>BACK</button><span /><button type="button" className="column-stitch-primary" disabled={loading} onClick={() => void continueMapping()}>CONTINUE MAPPING</button></> : screen === "preview" ? <><button type="button" className="column-stitch-reset" onClick={() => setScreen("mapping")}>BACK</button><span /><button type="button" className="column-stitch-primary" disabled={inspection?.import_mode === "incomplete"} onClick={() => inspection && onApply(inspection)}>APPLY MAPPING</button></> : <><span /><button type="button" className="column-stitch-secondary" onClick={onClose}>CANCEL</button><button type="button" className="column-stitch-primary" disabled={loading || !inspection} onClick={() => void preview()}>PREVIEW</button></>}
      </footer>
    </section>
  </div>;
}

function MappingScreen({ inspection, fields, mapping, columns, onChange }: { inspection: PurchaseMappingInspection; fields: readonly (readonly [string, string])[]; mapping: Record<string, number>; columns: { index: number; label: string }[]; onChange: (field: string, value: string) => void }) {
  return <div className="column-stitch-mapping">
    <div className="column-stitch-rows">{fields.map(([field, priority]) => <label key={field} className="column-stitch-row">
      <span>{field}<em className={"is-" + priority.toLowerCase()}>{priority}</em></span>
      <span className="column-stitch-select"><select value={mapping[field] ?? ""} onChange={(event) => onChange(field, event.target.value)}><option value="">Select Column…</option>{columns.map((column) => <option key={column.index} value={column.index}>{column.index}. {column.label || "Blank column"}</option>)}</select>{inspection.match_kinds[field] === "suggested" ? <b><Sparkles size={12} /> SUGGESTED</b> : null}</span>
    </label>)}{inspection.requires_mapping_review ? <p className="column-stitch-note">Review the suggested worksheet, header row and columns before applying the mapping.</p> : null}</div>
  </div>;
}

function HeaderScreen({ inspection, headerRow, disabled, onSelect }: { inspection: PurchaseMappingInspection; headerRow: number; disabled: boolean; onSelect: (row: number) => void }) {
  return <div className="column-stitch-headers"><p>Select the row that contains your column titles.</p><div className="column-stitch-preview-label"><Table2 size={17} /> Workbook preview <span>Rows 1–{inspection.scan_end_row}</span></div><div className="column-stitch-table-wrap" tabIndex={0} role="region" aria-label="Workbook preview"><table className="column-stitch-table"><tbody>{inspection.header_candidates.map((row) => <tr key={row.row} className={row.row === headerRow ? "is-header" : ""} onClick={() => { if (!disabled) onSelect(row.row); }}><th scope="row"><button type="button" aria-label={`Select row ${row.row} as header`} aria-pressed={row.row === headerRow} disabled={disabled} onClick={(event) => { event.stopPropagation(); onSelect(row.row); }}>{row.row === headerRow ? "✓" : row.row}</button></th>{row.cells.map((cell, index) => <td key={index}>{cell}</td>)}</tr>)}</tbody></table></div><p className="column-stitch-note">Row {headerRow} set as header. Data starts on row {headerRow + 1}.</p></div>;
}

function PreviewScreen({ inspection }: { inspection: PurchaseMappingInspection }) {
  const headings = Object.keys(inspection.preview_rows[0] ?? {});
  return <div className="column-stitch-headers column-stitch-parsed-preview"><p>{inspection.import_mode === "minimal" ? "Minimal Matching Mode" : "Review the first five parsed rows."}</p><div className="column-stitch-table-wrap" tabIndex={0} role="region" aria-label="Parsed rows preview"><table className="column-stitch-table"><thead><tr>{headings.map((heading) => <th key={heading}>{heading}</th>)}</tr></thead><tbody>{inspection.preview_rows.map((row, index) => <tr key={index}>{headings.map((heading) => <td key={heading}>{String(row[heading] ?? "")}</td>)}</tr>)}</tbody></table></div></div>;
}
