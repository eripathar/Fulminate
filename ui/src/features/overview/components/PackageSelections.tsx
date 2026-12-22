import { useCallback, useId, useState } from "react";
import { ChevronDown, Download, Info, Settings2, X } from "lucide-react";
import { useModalAccessibility } from "../../../shared/hooks/useModalAccessibility";
import { formatGstPeriodDisplay } from "../../../shared/utils/monthPeriodParser";
import type { PackageOutput } from "../annualPackageApi";
import type { ConsoKey } from "../consoRecords";
import { ConsoSettingsPanel } from "./ConsoSettingsPanel";

const CONSO_KEYS = ["GSTR1", "GSTR2B", "GSTR3B"] as const;
// "TDS / TCS" is temporarily excluded from the preparation-package catalog.
const RAW_FAMILY_ORDER = ["GSTR1", "GSTR 2B", "GSTR 2A", "GSTR 3B", "Ledgers"];

type SelectionProps = {
  outputs: PackageOutput[];
  selected: string[];
  disabled: boolean;
  onChange: (value: string[]) => void;
  onSettingsChange: (kind: string, validate?: boolean, loading?: boolean) => void;
  onDownloadGstr9: () => void;
  onDownloadComparison: () => void;
  onExportWorkings: () => void;
};

function selectedCount(items: PackageOutput[], selected: string[]) {
  return items.filter(item => selected.includes(item.key)).length;
}

function toggleItems(items: PackageOutput[], selected: string[], onChange: SelectionProps["onChange"]) {
  const keys = items.map(item => item.key);
  onChange(keys.every(key => selected.includes(key)) ? selected.filter(key => !keys.includes(key)) : [...new Set([...selected, ...keys])]);
}

function GroupToggle({ label, items, selected, disabled, onChange }: { label: string; items: PackageOutput[]; selected: string[]; disabled: boolean; onChange: SelectionProps["onChange"] }) {
  const count = selectedCount(items, selected);
  return <label className="package-group-toggle">
    <input type="checkbox" checked={items.length > 0 && count === items.length} ref={input => { if (input) input.indeterminate = count > 0 && count < items.length; }} disabled={disabled || !items.length} onChange={() => toggleItems(items, selected, onChange)} />
    <span>{label}</span>
  </label>;
}

function OutputToggle({ item, selected, disabled, onChange }: { item: PackageOutput; selected: string[]; disabled: boolean; onChange: SelectionProps["onChange"] }) {
  return <button type="button" className="package-output-toggle" aria-pressed={selected.includes(item.key)} disabled={disabled} onClick={() => toggleItems([item], selected, onChange)}>{item.label}</button>;
}

function SettingsDialog({ kind, active, busy, onChange, onClose }: { kind: string; active: boolean; busy: boolean; onChange: SelectionProps["onSettingsChange"]; onClose: () => void }) {
  const modalRef = useModalAccessibility<HTMLElement>({ onClose, enabled: active });
  const consoKey = kind.toLowerCase() as ConsoKey;
  const validation = useCallback((value: boolean) => onChange(kind, value), [kind, onChange]);
  const loading = useCallback((value: boolean) => onChange(kind, undefined, value), [kind, onChange]);
  return <div className="purchase-modal-backdrop package-settings-backdrop" hidden={!active} role="presentation" onClick={onClose}>
    <section ref={modalRef} className="preco-basic__section ui-section-card package-settings-dialog" role="dialog" aria-modal="true" aria-labelledby={`${consoKey}-package-settings-title`} tabIndex={-1} onClick={event => event.stopPropagation()}>
      <header className="package-settings-dialog__header">
        <h2 id={`${consoKey}-package-settings-title`}>{kind === "GSTR2B" ? "GSTR-2B" : kind.replace("GSTR", "GSTR-")} Conso settings</h2>
        <button type="button" className="package-settings-dialog__close" aria-label="Close settings" disabled={busy} onClick={onClose}><X size={18} aria-hidden="true" /></button>
      </header>
      <ConsoSettingsPanel consoKey={consoKey} busy={busy} onValidationChange={validation} onBusyChange={loading} />
    </section>
  </div>;
}

export function PackageSelections({ outputs, selected, disabled, onChange, onSettingsChange, onDownloadGstr9, onDownloadComparison, onExportWorkings }: SelectionProps) {
  const [pinned, setPinned] = useState(false);
  const [portalExpanded, setPortalExpanded] = useState(false);
  const [settingsKind, setSettingsKind] = useState<string | null>(null);
  const tooltipId = useId();
  const portalFilesId = useId();
  const closeSettings = useCallback(() => setSettingsKind(null), []);
  const rawItems = outputs.filter(item => item.group === "Raw Returns");
  const consoItems = outputs.filter(item => item.group === "Conso");
  const annualReco = outputs.find(item => item.key === "reco:8a_vs_2b");
  const portalItems = outputs.filter(item => item.group === "Portal Generated" && item.family === "GSTR-9 Package");
  const comparisonItems = outputs.filter(item => item.key === "comparison:tax_itc");
  const workingsItems = outputs.filter(item => item.key === "workings:gstr9");
  const noticeItems = outputs.filter(item => item.group === "Notices");
  const rawFamilies = [...new Set(rawItems.map(item => item.family))].sort((a, b) => RAW_FAMILY_ORDER.indexOf(a) - RAW_FAMILY_ORDER.indexOf(b));
  const consoByKind = new Map(consoItems.map(item => [item.key.split(":")[1], item]));

  return <>
      <section className="preco-basic__section ui-section-card package-group" aria-labelledby="package-raw-title">
        <div className="preco-basic__section-header ui-section-header package-group-heading"><h3 id="package-raw-title">Raw Returns</h3><GroupToggle label="Select all" items={rawItems} selected={selected} disabled={disabled} onChange={onChange} /></div>
        <div className="package-raw-grid">{rawFamilies.map(family => {
          const items = rawItems.filter(item => item.family === family);
          return <div className="package-raw-family" key={family}><strong>{family}</strong><div className="package-chips">{items.map(item => <OutputToggle key={item.key} item={item} selected={selected} disabled={disabled} onChange={onChange} />)}</div></div>;
        })}</div>
      </section>

      <section className="preco-basic__section ui-section-card package-group package-group--conso" aria-label="Consolidations and reconciliation">
        <div className="package-conso-rows">{CONSO_KEYS.map(kind => {
          const item = consoByKind.get(kind);
          if (!item) return null;
          return <div className="package-conso-row" key={item.key}>
            <span>{kind.replace("GSTR", "GSTR ")} Conso</span>
            <button type="button" className="package-output-toggle package-output-toggle--included" aria-pressed={selected.includes(item.key)} disabled={disabled} onClick={() => toggleItems([item], selected, onChange)}>Included</button>
            <button type="button" className="package-settings-button" aria-label={`${item.label} settings`} disabled={disabled} onClick={() => setSettingsKind(kind)}><Settings2 size={18} aria-hidden="true" /></button>
          </div>;
        })}
        {annualReco?.periods?.length ? <div className="package-conso-row">
          <span>{annualReco.label}<small className="package-reco-period">{formatGstPeriodDisplay(annualReco.periods[0])} – {formatGstPeriodDisplay(annualReco.periods[annualReco.periods.length - 1])} · {annualReco.periods.length} months</small></span>
          <button type="button" className="package-output-toggle package-output-toggle--included" aria-pressed={selected.includes(annualReco.key)} disabled={disabled} onClick={() => toggleItems([annualReco], selected, onChange)}>Included</button>
        </div> : null}</div>
      </section>

      <section className="preco-basic__section ui-section-card package-group" aria-labelledby="package-portal-title">
        <div className="preco-basic__section-header ui-section-header"><h3 id="package-portal-title">Portal Generated &amp; Notices</h3></div>
        {portalItems.length ? <div className="package-portal-section">
          <div className="package-group-heading">
            <span className="package-portal-label"><GroupToggle label="GSTR-9 Package" items={portalItems} selected={selected} disabled={disabled} onChange={onChange} />
            <button type="button" className="package-portal-expand" aria-label="GSTR-9 package files" aria-expanded={portalExpanded} aria-controls={portalFilesId} onClick={() => setPortalExpanded(value => !value)}><ChevronDown size={18} aria-hidden="true" /></button>
            <span className={`package-info${pinned ? " is-pinned" : ""}`} onKeyDown={event => { if (event.key === "Escape") setPinned(false); }}>
              <button type="button" aria-label="GSTR-9 package contents" aria-describedby={tooltipId} aria-pressed={pinned} onClick={() => setPinned(value => !value)}><Info size={18} aria-hidden="true" /></button>
              <span role="tooltip" id={tooltipId}>{portalItems.map(item => <span key={item.key}>{item.label}</span>)}</span>
            </span></span>
            <button type="button" className="package-settings-button" aria-label="Download all GSTR-9 files" title="Download all GSTR-9 files" disabled={disabled} onClick={onDownloadGstr9}><Download size={18} aria-hidden="true" /></button>
          </div>
          <div id={portalFilesId} className="package-file-picker" hidden={!portalExpanded}><div className="package-file-picker__count">{selectedCount(portalItems, selected)} selected</div><div className="package-chips">{portalItems.map(item => <OutputToggle key={item.key} item={item} selected={selected} disabled={disabled} onChange={onChange} />)}</div></div>
        </div> : null}
        {comparisonItems.length ? <div className="package-portal-section package-group-heading">
          <GroupToggle label="Tax liabilities and ITC comparison" items={comparisonItems} selected={selected} disabled={disabled} onChange={onChange} />
          <button type="button" className="package-settings-button" aria-label="Download tax liabilities and ITC comparison" title="Download tax liabilities and ITC comparison" disabled={disabled} onClick={onDownloadComparison}><Download size={18} aria-hidden="true" /></button>
        </div> : null}
        {workingsItems.length ? <div className="package-portal-section package-group-heading">
          <GroupToggle label="GSTR-9 Draft Excel Workings" items={workingsItems} selected={selected} disabled={disabled} onChange={onChange} />
          <button type="button" className="package-settings-button" aria-label="Export GSTR-9 Draft Excel Workings" title="Export GSTR-9 Draft Excel Workings" disabled={disabled} onClick={onExportWorkings}><Download size={18} aria-hidden="true" /></button>
        </div> : null}
        {noticeItems.length ? <div className="package-notices-section">
          <div className="package-group-heading"><h3>Notices</h3><span className="package-notice-period">All Years</span></div>
          <div className="package-chips">{noticeItems.map(item => <OutputToggle key={item.key} item={item} selected={selected} disabled={disabled} onChange={onChange} />)}</div>
        </div> : null}
      </section>
    {CONSO_KEYS.map(kind => <SettingsDialog key={kind} kind={kind} active={settingsKind === kind} busy={disabled} onChange={onSettingsChange} onClose={closeSettings} />)}
  </>;
}
