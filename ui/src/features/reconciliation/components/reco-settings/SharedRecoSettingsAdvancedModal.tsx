import { useEffect, useState } from "react";
import { useModalAccessibility } from "../../../../shared/hooks/useModalAccessibility";
import type { RecoSettingsSection } from "../../recoSettingsRecords";
import type { OptionLabelOverrides } from "./RecoSettingsFieldRenderers";
import { RecoSettingsAdvancedSections } from "./RecoSettingsRenderer";
import { isValueField, renderBasicField } from "./RecoSettingsFieldRenderers";
import type { RecoSettingsDraft } from "./recoSettingsState";

function ExcelFormatPreview({ fieldId, value, flash }: {
  fieldId: string;
  value: string | boolean | undefined;
  flash: boolean;
}) {
  const previews = fieldId === "match_status_color_scope"
    ? [{ label: "Column", kind: "column" }, { label: "Entire row", kind: "row" }]
    : fieldId === "negative_amount_format"
      ? [{ label: "− Symbol", kind: "minus" }, { label: "(Brackets)", kind: "brackets" }]
      : fieldId === "negative_amounts_in_red"
        ? [{ label: "Off", kind: "off" }, { label: "On", kind: "on" }]
        : [];

  if (!previews.length) return null;
  return (
    <div className="preco-basic__format-previews" aria-hidden="true">
      {previews.map(({ label, kind }) => (
        <div
          className="preco-basic__format-preview"
          key={kind}
          data-selected={kind === value || undefined}
          data-flash={(kind === value && flash) || undefined}
        >
          {kind === "column" || kind === "row" ? (
            <div className={`preco-basic__preview-sheet preco-basic__preview-sheet--${kind}`}>
              <span>A</span><span>B</span><span>C</span>
              <span>—</span><span>✓</span><span>—</span>
              <span>—</span><span>×</span><span>—</span>
            </div>
          ) : (
            <div className="preco-basic__preview-sheet preco-basic__preview-sheet--amount">
              <span>A</span><span>B</span><span>100.00</span>
              <span className={kind === "on" ? "preco-basic__preview-negative" : undefined}>{kind === "brackets" ? "(25.00)" : "−25.00"}</span>
            </div>
          )}
          <span>{label}</span>
        </div>
      ))}
    </div>
  );
}

export function SharedRecoSettingsAdvancedModal({
  draft,
  sections,
  generalSections,
  mode,
  isBusy,
  onClose,
  onUpdateDraft,
  onOpenScoreWeights,
  onSaveAndClose,
  onSaveAndRun,
  onRun,
  optionLabelOverrides,
}: {
  draft: RecoSettingsDraft;
  sections: RecoSettingsSection[];
  generalSections: RecoSettingsSection[];
  mode: "general" | "algo";
  isBusy: boolean;
  onClose: () => void;
  onUpdateDraft: (fieldId: string, value: string | boolean) => void;
  onOpenScoreWeights?: () => void;
  onSaveAndClose: () => Promise<void>;
  onSaveAndRun: () => Promise<void>;
  onRun: () => Promise<void>;
  optionLabelOverrides?: OptionLabelOverrides;
}) {
  const [error, setError] = useState("");
  const [lastExcelSelection, setLastExcelSelection] = useState<{ fieldId: string; value: string | boolean }>();
  const title = mode === "general" ? "Advanced Reco Settings" : "Advanced Algo Settings";
  const modalRef = useModalAccessibility<HTMLElement>({ onClose, closeOnEscape: !isBusy });
  const exportSection = generalSections.find((section) => section.id === "export_settings");
  const exportFields = exportSection?.kind === "field_group" ? exportSection.fields : [];
  const excelFields = exportFields.filter((field) => isValueField(field) && field.presentation === "segmented");

  useEffect(() => {
    setError("");
  }, [draft]);

  function updateExcelFormat(fieldId: string, value: string | boolean) {
    setLastExcelSelection({ fieldId, value });
    onUpdateDraft(fieldId, value);
  }

  async function handle(action: () => Promise<void>, fallback: string) {
    try {
      setError("");
      await action();
    } catch (actionError) {
      setError(actionError instanceof Error ? actionError.message : fallback);
    }
  }

  return (
    <div className="purchase-modal-backdrop" role="presentation" onClick={onClose}>
      <section
        className={`purchase-modal reco-advanced-modal${mode === "general" ? " reco-advanced-modal--general" : ""}`}
        ref={modalRef}
        role="dialog"
        aria-modal="true"
        aria-label={title}
        tabIndex={-1}
        onClick={(e) => e.stopPropagation()}
      >
        <header className="reco-advanced-modal__head">
          <div className="reco-advanced-modal__head-spacer" />
          <span className="reco-advanced-modal__eyebrow">{title}</span>
          <div className="reco-advanced-modal__head-r">
            <button type="button" className="reco-icon-btn reco-icon-btn--close" onClick={onClose} aria-label="Close dialog">
              <svg width="12" height="12" viewBox="0 0 12 12" fill="none" aria-hidden>
                <path d="M3 3l6 6M9 3l-6 6" stroke="currentColor" strokeWidth="1.6" strokeLinecap="round" />
              </svg>
            </button>
          </div>
        </header>
        <div className="reco-advanced-modal__body">
          {error ? <div className="purchase-inline-error">{error}</div> : null}
          {mode === "algo" ? <RecoSettingsAdvancedSections sections={sections} draft={draft} onUpdateDraft={onUpdateDraft} onOpenScoreWeights={onOpenScoreWeights} optionLabelOverrides={optionLabelOverrides} /> : (
            <div className="reco-advanced-modal__general-grid">
              {exportFields.filter((field) => !excelFields.includes(field)).map((field) => renderBasicField(field, draft, onUpdateDraft, (ids, value) => ids.forEach((id) => onUpdateDraft(id, value)), optionLabelOverrides))}
              {generalSections.flatMap((section) => section.kind === "field_group" ? (section.checkboxes ?? []).filter((field) => field.id === "purchase_reco_preserve_original_books_import").map((field) => <label key={field.id} className="preco-basic__field"><span>Original Books data</span><select className="preco-basic__select" value={field.binding.every((id) => Boolean(draft[id])) ? "preserve" : "exclude"} onChange={(event) => field.binding.forEach((id) => onUpdateDraft(id, event.target.value === "preserve"))}><option value="preserve">Preserve</option><option value="exclude">Don't include</option></select></label>) : [])}
              {excelFields.length > 0 ? (
                <fieldset className="preco-basic__excel-formatting" disabled={isBusy}>
                  <legend>Output Formatting</legend>
                  <div className="preco-basic__format-rows">
                    {excelFields.map((field) => (
                      <div className="preco-basic__format-row" key={field.id}>
                        {renderBasicField(field, draft, updateExcelFormat)}
                        <ExcelFormatPreview
                          fieldId={field.id}
                          value={draft[field.id]}
                          flash={lastExcelSelection?.fieldId === field.id && lastExcelSelection.value === draft[field.id]}
                        />
                      </div>
                    ))}
                  </div>
                </fieldset>
              ) : null}
            </div>
          )}
          <div className="reco-advanced-modal__actions">
            <button type="button" className="purchase-button purchase-button--ghost" onClick={onClose} disabled={isBusy}>
              Close
            </button>
            <button type="button" className="purchase-button purchase-button--ghost" onClick={() => void handle(onSaveAndClose, "Failed to save settings.")} disabled={isBusy}>
              Save & Close
            </button>
            <button type="button" className="purchase-button purchase-button--ghost" onClick={() => void handle(onSaveAndRun, "Failed to run settings.")} disabled={isBusy}>
              Save & Run
            </button>
            <button type="button" className="purchase-button purchase-button--primary" onClick={() => void handle(onRun, "Failed to run settings.")} disabled={isBusy}>
              {isBusy ? "Running..." : "Run Reco"}
            </button>
          </div>
        </div>
      </section>
    </div>
  );
}
