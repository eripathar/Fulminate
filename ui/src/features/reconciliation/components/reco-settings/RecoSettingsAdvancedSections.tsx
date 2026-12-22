import { Podium } from "lucide-react";
import type { RecoSettingsField, RecoSettingsSection } from "../../recoSettingsRecords";
import { InlineTableInput } from "../purchase-reco/purchaseRecoAdvancedParts";
import { isValueField, renderMatrixField, renderRightPanel, type OptionLabelOverrides } from "./RecoSettingsFieldRenderers";

const PASS2_EXACT_SCORE_FIELD = "pass2_exact_score";
const PASS2_STRONG_SCORE_FIELD = "pass2_strong_score";
const PASS2_PROBABLE_SCORE_FIELD = "pass2_probable_score";
const PASS2_TAX_DIFF_CUTOFF_FIELD = "pass2_mismatch_tax_diff_cutoff";
const PASS2_IMPORT_DATE_TOLERANCE_FIELD = "pass2_import_date_tolerance_days";
const PASS2_SCORE_FIELD_IDS = [PASS2_EXACT_SCORE_FIELD, PASS2_STRONG_SCORE_FIELD, PASS2_PROBABLE_SCORE_FIELD];

function TierDot({ tier }: { tier: string }) {
  const known = ["Exact", "Strong", "Probable", "Mismatch"].includes(tier);
  return (
    <span className="ui-tier-dot-label">
      {known && <span className="ui-tier-dot" data-tier={tier} aria-hidden />}
      {tier}
    </span>
  );
}

function TextCell({ value }: { value: string }) {
  if (value === "Beyond" || value === "-") {
    return <span className="ui-text-cell--muted">{value}</span>;
  }
  const muted = value === "No match";
  return <span className={muted ? "method-chip method-chip--muted" : "method-chip"}>{value}</span>;
}

export function RecoSettingsAdvancedSections({
  sections,
  draft,
  onUpdateDraft,
  onOpenScoreWeights,
  optionLabelOverrides,
}: {
  sections: RecoSettingsSection[];
  draft: Record<string, string | boolean>;
  onUpdateDraft: (fieldId: string, value: string | boolean) => void;
  onOpenScoreWeights?: () => void;
  optionLabelOverrides?: OptionLabelOverrides;
}) {
  const leftSections = sections.filter((s) => s.id === "pass1_matrix" || s.id === "pass2_matrix" || s.id === "pass3");
  const rightSections = sections.filter((s) => s.id === "cleanup" || s.id === "amendment_export");
  const panelCount = rightSections.length;

  return (
    <div className="reco-advanced-body">
      <div className="reco-advanced-main">
        {leftSections.map((section) => {
          if (section.kind === "tier_matrix") {
            return renderTierMatrix(section, draft, onUpdateDraft);
          }
          if (section.kind === "compact_pass2") {
            return renderCompactPass2(section, draft, onUpdateDraft, onOpenScoreWeights);
          }
          if (section.kind === "checkbox_group" && section.id === "pass3") {
            return renderPass3Row(section, draft, onUpdateDraft);
          }
          return null;
        })}
      </div>
      <div className="reco-advanced-side">
        {rightSections.map((section, i) => {
          const position = panelCount === 1 ? "only" : i === 0 ? "first" : i === panelCount - 1 ? "last" : "middle";
          return renderRightPanel(section, draft, onUpdateDraft, position, optionLabelOverrides);
        })}
      </div>
    </div>
  );
}

function renderTierMatrix(
  section: Extract<RecoSettingsSection, { kind: "tier_matrix" }>,
  draft: Record<string, string | boolean>,
  onUpdateDraft: (fieldId: string, value: string | boolean) => void,
) {
  return (
    <div key={section.id} className="reco-tier-table">
      <div className="reco-tier-row reco-tier-row--head">
        <div className="reco-tier-cell reco-tier-cell--label reco-tier-cell--step">{section.title}</div>
        {section.columns.map((column) => (
          <div key={column} className="reco-tier-cell reco-tier-cell--center">
            <TierDot tier={column} />
          </div>
        ))}
      </div>
      {section.rows.map((row) => (
        <div key={row.label} className="reco-tier-row">
          <div className="reco-tier-cell reco-tier-cell--label">{row.label}</div>
          {row.cells.map((cell, index) => (
            <div key={`${row.label}-${index}`} className="reco-tier-cell reco-tier-cell--center">
              {cell.kind === "text" ? <TextCell value={cell.value} /> : renderMatrixField(cell, draft, onUpdateDraft)}
            </div>
          ))}
        </div>
      ))}
    </div>
  );
}

function renderCompactPass2(
  section: Extract<RecoSettingsSection, { kind: "compact_pass2" }>,
  draft: Record<string, string | boolean>,
  onUpdateDraft: (fieldId: string, value: string | boolean) => void,
  onOpenScoreWeights?: () => void,
) {
  const valueFields = section.fields.filter(
    (f): f is Extract<RecoSettingsField, { kind: "number" | "integer" | "boolean" | "select_field" }> => isValueField(f),
  );
  const scoreFields = PASS2_SCORE_FIELD_IDS
    .map((fieldId) => valueFields.find((field) => field.id === fieldId))
    .filter((field): field is Extract<RecoSettingsField, { kind: "number" | "integer" | "boolean" | "select_field" }> => Boolean(field));
  const taxDiffField = valueFields.find((field) => field.id === PASS2_TAX_DIFF_CUTOFF_FIELD);
  const importDateField = valueFields.find((field) => field.id === PASS2_IMPORT_DATE_TOLERANCE_FIELD);

  return (
    <div key={section.id} className="reco-pass2-section">
      <div className="reco-tier-table">
        <div className="reco-tier-row--head reco-tier-row--merged-head">
          <div className="reco-tier-cell reco-tier-cell--step reco-tier-cell--merged">
            <span className="reco-tier-cell--step">2nd Pass</span>
            <span className="reco-pass2-merged-title">{section.title}</span>
            {section.action?.kind === "score_weights_action" && onOpenScoreWeights ? (
              <button
                type="button"
                className="reco-score-weights-btn"
                onClick={onOpenScoreWeights}
                aria-label={section.action.label}
                title={section.action.label}
              >
                <Podium size={15} strokeWidth={2} aria-hidden />
              </button>
            ) : null}
          </div>
        </div>
        <div className="reco-tier-row">
          <div className="reco-tier-cell reco-tier-cell--label">Score</div>
          {scoreFields.map((field) => (
            <div key={field.id} className="reco-tier-cell reco-tier-cell--center">
              <InlineTableInput
                ariaLabel={field.id}
                value={String(draft[field.id] ?? "")}
                onChange={(value) => onUpdateDraft(field.id, value)}
                suffix={field.suffix}
                prefix={field.prefix}
                inputMode="decimal"
              />
            </div>
          ))}
          <div className="reco-tier-cell reco-tier-cell--center">
            <TextCell value="Beyond" />
          </div>
        </div>
        {taxDiffField ? (
          <div className="reco-tier-row reco-tier-row--taxdiff">
            <div className="reco-tier-cell reco-tier-cell--label">
              <span className="reco-tier-cell__label-main">Tax diff</span>
              <span className="reco-tier-cell__label-sub">&gt; cutoff</span>
            </div>
            <div className="reco-tier-cell reco-tier-cell--center reco-tier-cell--taxinput">
              <InlineTableInput
                ariaLabel={taxDiffField.id}
                value={String(draft[taxDiffField.id] ?? "")}
                onChange={(value) => onUpdateDraft(taxDiffField.id, value)}
                suffix={taxDiffField.suffix}
                inputMode="decimal"
              />
            </div>
            <div className="reco-tier-cell reco-tier-cell--taxspan">
              <span className="reco-taxdiff-note">Beyond this -&gt; kept as <strong>Mismatch</strong>, any score</span>
            </div>
          </div>
        ) : null}
        {importDateField ? (
          <div className="reco-tier-row reco-tier-row--taxdiff">
            <div className="reco-tier-cell reco-tier-cell--label">
              <span className="reco-tier-cell__label-main">Imports</span>
              <span className="reco-tier-cell__label-sub">Date</span>
            </div>
            <div className="reco-tier-cell reco-tier-cell--center reco-tier-cell--taxinput">
              <InlineTableInput
                ariaLabel={importDateField.id}
                value={String(draft[importDateField.id] ?? "")}
                onChange={(value) => onUpdateDraft(importDateField.id, value)}
                suffix={importDateField.suffix}
                inputMode="numeric"
              />
            </div>
            <div className="reco-tier-cell reco-tier-cell--taxspan">
              <span className="reco-taxdiff-note">Within this -&gt; consider import BOE date</span>
            </div>
          </div>
        ) : null}
      </div>
    </div>
  );
}

function renderPass3Row(
  section: Extract<RecoSettingsSection, { kind: "checkbox_group" }>,
  draft: Record<string, string | boolean>,
  onUpdateDraft: (fieldId: string, value: string | boolean) => void,
) {
  return (
    <div key={section.id} className="reco-pass3-row">
      <span className="reco-pass3-label">{section.title}</span>
      {section.fields.map((field) => {
        if (field.kind !== "boolean") return null;
        const isDisabled = field.disabled === true;
        return (
          <label key={field.id} className={`reco-pass3-check${isDisabled ? " reco-pass3-check--wip" : ""}`}>
            <input
              type="checkbox"
              checked={isDisabled ? false : Boolean(draft[field.id])}
              disabled={isDisabled}
              onChange={isDisabled ? undefined : (e) => onUpdateDraft(field.id, e.target.checked)}
            />
            <span>{field.label}</span>
            {isDisabled ? <span className="reco-pass3-wip">WIP</span> : null}
          </label>
        );
      })}
    </div>
  );
}
