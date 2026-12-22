import type { RecoSettingsSection } from "../../recoSettingsRecords";
import { isValueField, renderBasicField, type OptionLabelOverrides } from "./RecoSettingsFieldRenderers";
export { RecoSettingsAdvancedSections } from "./RecoSettingsAdvancedSections";

export function RecoSettingsBasicSections({
  sections,
  draft,
  isBusy,
  onUpdateDraft,
  onUpdateBinding,
  onOpenAdvanced,
  onOpenGeneral,
  onCommitSettings,
  optionLabelOverrides,
}: {
  sections: RecoSettingsSection[];
  draft: Record<string, string | boolean>;
  isBusy: boolean;
  onUpdateDraft: (fieldId: string, value: string | boolean) => void;
  onUpdateBinding: (fieldIds: string[], value: boolean) => void;
  onOpenAdvanced: () => void;
  onOpenGeneral: () => void;
  onCommitSettings?: () => void;
  optionLabelOverrides?: OptionLabelOverrides;
}) {
  return (
    <>
      {sections.map((section) => {
        if (section.kind !== "field_group") {
          return null;
        }
        return (
          <div key={section.id} className="preco-basic__column">
            <section className="preco-basic__section ui-section-card">
              <div className="preco-basic__section-header ui-section-header">
                <h3>
                  {section.title}
                  {section.id === "probable_tolerances" ? (
                    <span className="preco-basic__tolerances-suffix"></span>
                  ) : null}
                </h3>
                {section.id === "probable_tolerances" || section.id === "export_settings" ? (
                  <button type="button" className="purchase-button purchase-button--ghost purchase-button--small preco-basic__action-button" onClick={section.id === "export_settings" ? onOpenGeneral : onOpenAdvanced} disabled={isBusy}>
                    {section.id === "export_settings" ? "More" : "Advanced"}
                  </button>
                ) : null}
              </div>
              <div className={section.id === "export_settings" || section.layout === "grid_2" ? "preco-basic__grid" : "preco-basic__stack"} style={section.id === "export_settings" ? { gridTemplateColumns: "repeat(auto-fit, minmax(min(100%, max(170px, calc((100% - 0.8rem) / 2))), 1fr))" } : undefined}>
                {section.fields.filter((field) => (!isValueField(field) || field.presentation !== "segmented") && (section.id !== "export_settings" || (field.id !== "show_export_columns" && field.id !== "include_group" && field.id !== "variance_color_mode"))).map((field) => renderBasicField(field, draft, onUpdateDraft, onUpdateBinding, optionLabelOverrides, onCommitSettings))}
                {section.checkboxes?.filter((checkbox) => checkbox.id === "cleanup_doc_number").map((checkbox) => renderBasicField({ id: checkbox.id, kind: "exclude_inline", label: "Document No.", items: [
                  { id: "cleanup_doc_ignore_leading_zeros", label: "Ignore leading zeros", binding: ["cleanup_doc_ignore_leading_zeros"] },
                  { id: "cleanup_doc_ignore_fy_suffix", label: "Ignore FY patterns", binding: ["cleanup_doc_ignore_fy_suffix"] },
                ] }, draft, onUpdateDraft))}
              </div>
              {section.checkboxes?.length ? (
                <div className="preco-basic__cleanup">
                  {section.checkboxes.filter((checkbox) => checkbox.id !== "purchase_reco_preserve_original_books_import" && checkbox.id !== "cleanup_doc_number").map((checkbox) => {
                    const checked = checkbox.binding.every((fieldId) => Boolean(draft[fieldId]));
                    return (
                      <label key={checkbox.id} className="purchase-check preco-basic__check">
                        <input className="ui-check__input" type="checkbox" checked={checked} onChange={(event) => onUpdateBinding(checkbox.binding, event.target.checked)} />
                        <span>{checkbox.label}</span>
                      </label>
                    );
                  })}
                </div>
              ) : null}
            </section>
          </div>
        );
      })}
    </>
  );
}
