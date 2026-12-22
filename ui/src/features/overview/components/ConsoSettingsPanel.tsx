import { useEffect, useState } from "react";
import { useModalAccessibility } from "../../../shared/hooks/useModalAccessibility";
import type { ConsoKey, Gstr1ConsoValidationMode, TwoBConsoAmendmentMode } from "../consoRecords";
import { fetchTwoBConsoOptions, saveConsoFirstRowSubtotals, saveGstr1ConsoValidationMode, saveGstr1ZeroDisplay, saveTwoBConsoAmendmentMode, saveTwoBConsoHideEmptyAmendmentColumns, saveTwoBConsoTypeSlicer } from "../consoApi";
import type { ZeroDisplayMode } from "../consoApi";
function AdvancedConsoSettingsModal({ consoKey, includeFirstRowSubtotals, includeTypeSlicer, hideEmptyAmendmentColumns, gstr1ValidationMode, isBusy, onClose, onIncludeFirstRowSubtotalsChange, onIncludeTypeSlicerChange, onHideEmptyAmendmentColumnsChange, onGstr1ValidationModeChange }: {
  consoKey: ConsoKey;
  includeFirstRowSubtotals: boolean;
  includeTypeSlicer: boolean;
  hideEmptyAmendmentColumns: boolean;
  gstr1ValidationMode: Gstr1ConsoValidationMode;
  isBusy: boolean;
  onClose: () => void;
  onIncludeFirstRowSubtotalsChange: (enabled: boolean) => void;
  onHideEmptyAmendmentColumnsChange: (enabled: boolean) => void;
  onIncludeTypeSlicerChange: (enabled: boolean) => void;
  onGstr1ValidationModeChange: (mode: Gstr1ConsoValidationMode) => void;
}) {
  const modalRef = useModalAccessibility<HTMLElement>({ onClose, closeOnEscape: !isBusy });

  return (
    <div className="purchase-modal-backdrop" role="presentation" onClick={isBusy ? undefined : onClose}>
      <section className="purchase-modal conso-advanced-modal" ref={modalRef} role="dialog" aria-modal="true" aria-label="Advanced Conso Settings" tabIndex={-1} onClick={(event) => event.stopPropagation()}>
        <header className="conso-advanced-modal__header">
          <div />
          <span className="conso-advanced-modal__eyebrow">Advanced Conso Settings</span>
          <div className="conso-advanced-modal__header-actions">
            <button type="button" className="conso-advanced-modal__close" onClick={onClose} aria-label="Close dialog" disabled={isBusy}>
              <svg width="12" height="12" viewBox="0 0 12 12" fill="none" aria-hidden><path d="M3 3l6 6M9 3l-6 6" stroke="currentColor" strokeWidth="1.6" strokeLinecap="round" /></svg>
            </button>
          </div>
        </header>
        <div className="conso-advanced-modal__body">
          <div className="conso-advanced-modal__checks">
            <label className="conso-advanced-modal__check" htmlFor={`${consoKey}-first-row-subtotals`}><input id={`${consoKey}-first-row-subtotals`} type="checkbox" checked={includeFirstRowSubtotals} disabled={isBusy} onChange={(event) => onIncludeFirstRowSubtotalsChange(event.target.checked)} /><span>Include subtotals in first row</span></label>
            {consoKey === "gstr2b" ? <label className="conso-advanced-modal__check" htmlFor={`${consoKey}-type-slicer`}><input id={`${consoKey}-type-slicer`} type="checkbox" checked={includeTypeSlicer} disabled={isBusy} onChange={(event) => onIncludeTypeSlicerChange(event.target.checked)} /><span>Include type slicer</span></label> : null}
            {consoKey === "gstr2b" ? <label className="conso-advanced-modal__check" htmlFor={`${consoKey}-hide-empty-amendments`}><input id={`${consoKey}-hide-empty-amendments`} type="checkbox" checked={hideEmptyAmendmentColumns} disabled={isBusy} onChange={(event) => onHideEmptyAmendmentColumnsChange(event.target.checked)} /><span>Hide amendment columns when none are present</span></label> : null}
            {consoKey === "gstr1" ? <label className="preco-basic__field" htmlFor="gstr1-conso-validation-mode"><span>Validation calculation</span><select className="preco-basic__select" id="gstr1-conso-validation-mode" value={gstr1ValidationMode} disabled={isBusy} onChange={(event) => onGstr1ValidationModeChange(event.target.value as Gstr1ConsoValidationMode)}><option value="live_formulas">Live formulas</option><option value="calculated_export">Calculated during export</option></select></label> : null}
          </div>
          <div className="conso-advanced-modal__actions"><button type="button" className="purchase-button purchase-button--ghost" onClick={onClose} disabled={isBusy}>Close</button></div>
        </div>
      </section>
    </div>
  );
}

type ValidationSource = "none" | "gstr1-pdfs" | "sysgen-gstr3b";

function defaultValidationSource(consoKey: ConsoKey): ValidationSource {
  return consoKey === "gstr1" ? "gstr1-pdfs" : "sysgen-gstr3b";
}

export function ConsoSettingsPanel({ consoKey, busy, onValidationChange, onBusyChange }: { consoKey: ConsoKey; busy: boolean; onValidationChange: (validate: boolean) => void; onBusyChange: (busy: boolean) => void }) {
  const [error, setError] = useState("");
  const [amendmentMode, setAmendmentMode] = useState<TwoBConsoAmendmentMode>("final");
  const [validationSource, setValidationSource] = useState<ValidationSource>(() => defaultValidationSource(consoKey));
  const [amendmentModeBusy, setAmendmentModeBusy] = useState(consoKey === "gstr2b");
  const [includeFirstRowSubtotals, setIncludeFirstRowSubtotals] = useState(true);
  const [hideEmptyAmendmentColumns, setHideEmptyAmendmentColumns] = useState(true);
  const [includeTypeSlicer, setIncludeTypeSlicer] = useState(false);
  const [gstr1ValidationMode, setGstr1ValidationMode] = useState<Gstr1ConsoValidationMode>("live_formulas");
  const [zeroRows, setZeroRows] = useState<ZeroDisplayMode>("show");
  const [zeroColumns, setZeroColumns] = useState<ZeroDisplayMode>("show");
  const [consoSettingsBusy, setConsoSettingsBusy] = useState(true);
  const [advancedSettingsOpen, setAdvancedSettingsOpen] = useState(false);
  useEffect(() => {
    let disposed = false;
    setValidationSource(defaultValidationSource(consoKey));
    const load = () => {
      setConsoSettingsBusy(true);
      setError("");
      void fetchTwoBConsoOptions()
      .then(({ amendmentMode: savedAmendmentMode, includeFirstRowSubtotals: savedIncludeFirstRowSubtotals, includeTypeSlicer: savedIncludeTypeSlicer, hideEmptyAmendmentColumns: savedHideEmptyAmendmentColumns, gstr1ValidationMode: savedGstr1ValidationMode, zeroRows: savedZeroRows, zeroColumns: savedZeroColumns }) => {
        if (disposed) return;
        if (consoKey === "gstr2b") setAmendmentMode(savedAmendmentMode);
        setIncludeFirstRowSubtotals(savedIncludeFirstRowSubtotals);
        setIncludeTypeSlicer(savedIncludeTypeSlicer);
        setHideEmptyAmendmentColumns(savedHideEmptyAmendmentColumns);
        setGstr1ValidationMode(savedGstr1ValidationMode);
        setZeroRows(savedZeroRows);
        setZeroColumns(savedZeroColumns);
      })
      .catch(() => { if (!disposed) setError("Failed to load Conso options."); })
      .finally(() => { if (!disposed) { setAmendmentModeBusy(false); setConsoSettingsBusy(false); } });
    };
    load();
    window.addEventListener("fulminate:conso-settings-changed", load);
    return () => { disposed = true; window.removeEventListener("fulminate:conso-settings-changed", load); };
  }, [consoKey]);
  const selectAmendmentMode = async (mode: TwoBConsoAmendmentMode) => {
    setAmendmentMode(mode);
    setAmendmentModeBusy(true);
    try {
      setAmendmentMode(await saveTwoBConsoAmendmentMode(mode));
      window.dispatchEvent(new Event("fulminate:conso-settings-changed"));
    } catch (saveError) {
      setError(saveError instanceof Error ? saveError.message : "Failed to save 2B Conso options.");
    } finally {
      setAmendmentModeBusy(false);
    }
  };
  const changeGstr1ValidationMode = async (mode: Gstr1ConsoValidationMode) => {
    const previous = gstr1ValidationMode;
    setGstr1ValidationMode(mode);
    setConsoSettingsBusy(true);
    try {
      setGstr1ValidationMode(await saveGstr1ConsoValidationMode(mode));
      window.dispatchEvent(new Event("fulminate:conso-settings-changed"));
    } catch (saveError) {
      setGstr1ValidationMode(previous);
      setError(saveError instanceof Error ? saveError.message : "Failed to save GSTR-1 validation mode.");
    } finally {
      setConsoSettingsBusy(false);
    }
  };
  const changeZeroDisplay = async (kind: "rows" | "columns", mode: ZeroDisplayMode) => {
    const setValue = kind === "rows" ? setZeroRows : setZeroColumns;
    const previous = kind === "rows" ? zeroRows : zeroColumns;
    setValue(mode);
    setConsoSettingsBusy(true);
    try {
      setValue(await saveGstr1ZeroDisplay(kind, mode));
      window.dispatchEvent(new Event("fulminate:conso-settings-changed"));
    } catch (saveError) {
      setValue(previous);
      setError(saveError instanceof Error ? saveError.message : "Failed to save GSTR-1 options.");
    } finally {
      setConsoSettingsBusy(false);
    }
  };
  const changeTypeSlicer = async (enabled: boolean) => {
    setIncludeTypeSlicer(enabled);
    setConsoSettingsBusy(true);
    try {
      setIncludeTypeSlicer(await saveTwoBConsoTypeSlicer(enabled));
      window.dispatchEvent(new Event("fulminate:conso-settings-changed"));
    } catch (saveError) {
      setIncludeTypeSlicer(!enabled);
      setError(saveError instanceof Error ? saveError.message : "Failed to save 2B Conso options.");
    } finally {
      setConsoSettingsBusy(false);
    }
  };
  const changeHideEmptyAmendmentColumns = async (enabled: boolean) => {
    setHideEmptyAmendmentColumns(enabled);
    setConsoSettingsBusy(true);
    try {
      setHideEmptyAmendmentColumns(await saveTwoBConsoHideEmptyAmendmentColumns(enabled));
      window.dispatchEvent(new Event("fulminate:conso-settings-changed"));
    } catch (saveError) {
      setHideEmptyAmendmentColumns(!enabled);
      setError(saveError instanceof Error ? saveError.message : "Failed to save 2B Conso options.");
    } finally {
      setConsoSettingsBusy(false);
    }
  };
  const changeFirstRowSubtotals = async (enabled: boolean) => {
    setIncludeFirstRowSubtotals(enabled);
    setConsoSettingsBusy(true);
    try {
      setIncludeFirstRowSubtotals(await saveConsoFirstRowSubtotals(enabled));
      window.dispatchEvent(new Event("fulminate:conso-settings-changed"));
    } catch (saveError) {
      setIncludeFirstRowSubtotals(!enabled);
      setError(saveError instanceof Error ? saveError.message : "Failed to save Conso options.");
    } finally {
      setConsoSettingsBusy(false);
    }
  };

  useEffect(() => { onValidationChange(validationSource !== "none"); }, [validationSource, onValidationChange]);
  useEffect(() => { onBusyChange(consoSettingsBusy || amendmentModeBusy || Boolean(error)); }, [consoSettingsBusy, amendmentModeBusy, error, onBusyChange]);
  return <>
<section className="preco-basic__section ui-section-card" aria-labelledby={`${consoKey}-settings-heading`}>
            <div className="preco-basic__section-header ui-section-header conso-settings__header">
              <h3 id={`${consoKey}-settings-heading`}>Settings</h3>
              <button type="button" className="purchase-button purchase-button--ghost" disabled={busy || consoSettingsBusy} onClick={() => setAdvancedSettingsOpen(true)}>Advanced</button>
            </div>
            <div className="preco-basic__stack">
              {consoKey === "gstr1" ? (["rows", "columns"] as const).map((kind) => (
                <label className="preco-basic__field" htmlFor={`gstr1-zero-${kind}`} key={kind}>
                  <span>Zero-only {kind}</span>
                  <select className="preco-basic__select" id={`gstr1-zero-${kind}`} value={kind === "rows" ? zeroRows : zeroColumns} disabled={busy || consoSettingsBusy} onChange={(event) => void changeZeroDisplay(kind, event.target.value as ZeroDisplayMode)}>
                    <option value="show">Show</option><option value="hide">Hide</option><option value="omit">Omit</option>
                  </select>
                </label>
              )) : null}
              {consoKey === "gstr2b" ? (
              <label className="preco-basic__field" htmlFor="two-b-amendment-mode">
                <span>Amendments</span>
                <select className="preco-basic__select" id="two-b-amendment-mode" value={amendmentMode} disabled={busy || amendmentModeBusy} onChange={(event) => void selectAmendmentMode(event.target.value as TwoBConsoAmendmentMode)}>
                  <option value="final">Final — Latest invoice value</option>
                  <option value="differential">Differential — Change only in amended month</option>
                  <option value="raw">Raw values — Portal values unchanged</option>
                </select>
              </label>
              ) : null}
              <label className="preco-basic__field" htmlFor={`${consoKey}-validation-source`}>
                <span>Validate with</span>
                {consoKey === "gstr1" ? (
                  <select className="preco-basic__select" id="gstr1-validation-source" value={validationSource} disabled={busy} onChange={(event) => setValidationSource(event.target.value as ValidationSource)}>
                    <option value="gstr1-pdfs">GSTR 1 PDFs</option>
                    <option value="none">None</option>
                    <option value="sysgen-gstr3b" disabled>SysGen GSTR 3B (Coming soon)</option>
                  </select>
                ) : consoKey === "gstr2b" ? (
                  <select className="preco-basic__select" id="gstr2b-validation-source" value={validationSource} disabled={busy || amendmentModeBusy} onChange={(event) => setValidationSource(event.target.value as ValidationSource)}>
                    <option value="sysgen-gstr3b">SysGen GSTR 3B</option>
                    <option value="none">None</option>
                    <option value="gstr2b-pdf" disabled>GSTR 2B PDF (Coming soon)</option>
                  </select>
                ) : (
                  <select className="preco-basic__select" id="gstr3b-validation-source" value={validationSource} disabled={busy} onChange={(event) => setValidationSource(event.target.value as ValidationSource)}>
                    <option value="sysgen-gstr3b">SysGen GSTR 3B (WIP)</option>
                    <option value="none">None</option>
                    <option value="ledgers" disabled>ECL, ECrL, ECRR — single line (Coming soon)</option>
                  </select>
                )}
              </label>
              <label className="preco-basic__field" htmlFor={`${consoKey}-export-theme`}>
                <span>Export Theme (Coming soon)</span>
                <select className="preco-basic__select" id={`${consoKey}-export-theme`} value="default" disabled>
                  <option value="default">Default (Cobalt)</option>
                  <option value="copper">Copper</option>
                  <option value="pure-bw">Pure BW (for printing)</option>
                </select>
              </label>
            </div>
          </section>
      {advancedSettingsOpen ? <AdvancedConsoSettingsModal consoKey={consoKey} includeFirstRowSubtotals={includeFirstRowSubtotals} includeTypeSlicer={includeTypeSlicer} hideEmptyAmendmentColumns={hideEmptyAmendmentColumns} gstr1ValidationMode={gstr1ValidationMode} isBusy={busy || consoSettingsBusy} onClose={() => setAdvancedSettingsOpen(false)} onIncludeFirstRowSubtotalsChange={(enabled) => void changeFirstRowSubtotals(enabled)} onHideEmptyAmendmentColumnsChange={(enabled) => void changeHideEmptyAmendmentColumns(enabled)} onIncludeTypeSlicerChange={(enabled) => void changeTypeSlicer(enabled)} onGstr1ValidationModeChange={(mode) => void changeGstr1ValidationMode(mode)} /> : null}
{error ? <p role="alert">{error} <button type="button" onClick={() => window.dispatchEvent(new Event("fulminate:conso-settings-changed"))}>Reload settings</button></p> : null}
</>;
}
