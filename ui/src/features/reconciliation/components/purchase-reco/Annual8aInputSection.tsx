import { FileSelector } from "../../../../shared/components/FileSelector";
import type { useAnnual8aInput } from "./useAnnual8aInput";

type Props = { input: ReturnType<typeof useAnnual8aInput>; isBusy: boolean; onError: (message: string) => void };

export function Annual8aInputSection({ input, isBusy, onError }: Props) {
  return <section className="preco-basic__section ui-section-card">
    <div className="preco-basic__section-header ui-section-header"><h3>Annual GSTR 8A</h3><span className="preco-basic__status" title={input.files.length ? `${input.files.length} selected` : "Awaiting input..."}>{input.files.length ? `${input.files.length} selected` : "Awaiting input..."}</span></div>
    <div className="source-data-tabs" role="tablist" aria-label="Annual GSTR 8A source mode">
      <button type="button" role="tab" aria-selected={input.mode === "import"} className={input.mode === "import" ? "is-active" : ""} onClick={() => input.setMode("import")}>Import</button>
      <button type="button" role="tab" aria-selected={input.mode === "existing"} className={input.mode === "existing" ? "is-active" : ""} onClick={input.showExisting}>Existing</button>
    </div>
    <div className="source-data-body">
      {input.mode === "import" ? <div className="source-data-import">
        <FileSelector ariaLabel="Annual GSTR 8A files" accept=".xlsx,.xls,.zip" allowedExtensions={[".xlsx", ".xls", ".zip"]} files={input.files.map((file) => ({ id: file.path, label: file.name }))} placeholder="Paste/drop Excel or ZIP files here" multiple disabled={isBusy} onUploadFiles={input.upload} onRemoveFile={(path) => { void input.remove(path).catch((error) => onError(error instanceof Error ? error.message : "Could not remove file.")); }} onError={(message) => onError(message.startsWith("Only ") ? "Select an .xlsx or ZIP file. Convert legacy .xls files to .xlsx." : message)} />
        <label className="purchase-check source-data-save"><input className="ui-check__input" type="checkbox" checked={input.save} disabled={isBusy} onChange={(event) => input.setSave(event.target.checked)} /> <span>Save imports in-app for future use</span></label>
      </div> : <div className="source-data-status" role="status">
        {input.loading ? <strong>Checking existing files...</strong> : input.lookupError ? <strong>{input.lookupError}</strong> : input.existing.length ? input.existing.map((file) => <label key={file.path || file.name} className="purchase-check"><input className="ui-check__input" type="checkbox" disabled={isBusy || !file.path || Boolean(file.error)} checked={input.files.some((item) => item.path === file.path && Boolean(file.path))} onChange={() => input.toggleExisting(file)} /> <span>{file.name}{file.error ? ` — ${file.error}` : ""}</span></label>) : <><strong>No existing Table 8A files found</strong><span>Switch to Import to add files.</span></>}
      </div>}
      {input.files.length ? <label className="purchase-check source-data-save"><input className="ui-check__input" type="checkbox" checked={input.confirmed} disabled={isBusy} onChange={(event) => input.setConfirmed(event.target.checked)} /> <span>I have selected all parts of this Table 8A download.</span></label> : null}
    </div>
  </section>;
}
