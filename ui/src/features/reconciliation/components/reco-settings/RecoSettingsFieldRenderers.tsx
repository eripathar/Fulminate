import { useEffect, useId, useRef, useState, type ReactNode } from "react";
import type { RecoSettingsField, RecoSettingsOption, RecoSettingsSection } from "../../recoSettingsRecords";
import {
  CheckboxField,
  InlineTableInput,
} from "../purchase-reco/purchaseRecoAdvancedParts";

export function RightPanel({ title, children, position }: { title: ReactNode; children: ReactNode; position: "first" | "middle" | "last" | "only" }) {
  return (
    <section className={`reco-side-panel reco-side-panel--${position}`}>
      <header className="reco-side-panel__head">{title}</header>
      <div className="reco-side-panel__body">{children}</div>
    </section>
  );
}

export type OptionLabelOverrides = Record<string, Record<string, string>>;

function optionLabel(fieldId: string, option: { value: string; label: string }, overrides?: OptionLabelOverrides) {
  return overrides?.[fieldId]?.[option.value] ?? option.label;
}

function optionText(
  fieldId: string,
  option: RecoSettingsOption,
  overrides?: OptionLabelOverrides,
) {
  const label = optionLabel(fieldId, option, overrides);
  return option.disabled && option.description ? `${label} (${option.description})` : label;
}

export function isValueField(
  field: RecoSettingsField,
): field is Extract<RecoSettingsField, { kind: "number" | "integer" | "boolean" | "select_field" }> {
  return field.kind !== "checkbox_group" && field.kind !== "exclude_inline";
}

export function renderRightPanel(
  section: RecoSettingsSection,
  draft: Record<string, string | boolean>,
  onUpdateDraft: (fieldId: string, value: string | boolean) => void,
  position: "first" | "middle" | "last" | "only",
  optionLabelOverrides?: OptionLabelOverrides,
) {
  if (section.kind === "checkbox_group") {
    return (
      <RightPanel key={section.id} title={section.title} position={position}>
        {section.fields.map((field) => (
          <CheckboxField key={field.id} label={field.label} checked={Boolean(draft[field.id])} onChange={(value) => onUpdateDraft(field.id, value)} />
        ))}
      </RightPanel>
    );
  }
  if (section.kind !== "field_group") {
    return null;
  }
  return (
      <RightPanel key={section.id} title={section.title} position={position}>
      {section.fields.map((field) => renderRightField(field, draft, onUpdateDraft, optionLabelOverrides))}
      </RightPanel>
  );
}

export function renderRightField(
  field: RecoSettingsField,
  draft: Record<string, string | boolean>,
  onUpdateDraft: (fieldId: string, value: string | boolean) => void,
  optionLabelOverrides?: OptionLabelOverrides,
) {
  if (field.kind === "checkbox_group") return null;
  if (field.kind === "exclude_inline") {
    return (
      <div key={field.id} className="reco-side-inline-row reco-side-inline-row--exclude">
        <span className="reco-side-field__label">{field.label}</span>
        <div className="reco-side-exclude-checks">
          {field.items.map((item) => {
            const checked = item.binding.every((fid) => Boolean(draft[fid]));
            return (
              <label key={item.id} className="reco-side-exclude-check">
                <input
                  type="checkbox"
                  checked={checked}
                  onChange={(event) => item.binding.forEach((fid) => onUpdateDraft(fid, event.target.checked))}
                />
                <span>{item.label}</span>
              </label>
            );
          })}
        </div>
      </div>
    );
  }
  if (field.kind === "boolean") {
    return <CheckboxField key={field.id} label={field.label} checked={Boolean(draft[field.id])} onChange={(value) => onUpdateDraft(field.id, value)} />;
  }
  if (field.kind === "select_field") {
    return (
      <label key={field.id} className="reco-side-field">
        <span className="reco-side-field__label">{field.label}</span>
        <div className="reco-side-field__select-wrap">
          <select value={String(draft[field.id] ?? "")} disabled={field.disabled} onChange={(event) => onUpdateDraft(field.id, event.target.value)}>
            {field.options?.map((option) => <option key={option.value} value={option.value} disabled={option.disabled}>{optionText(field.id, option, optionLabelOverrides)}</option>)}
          </select>
          <svg className="reco-side-field__chev" width="10" height="10" viewBox="0 0 10 10" aria-hidden>
            <path d="M2 4l3 3 3-3" fill="none" stroke="currentColor" strokeWidth="1.6" strokeLinecap="round" strokeLinejoin="round" />
          </svg>
        </div>
      </label>
    );
  }
  if (field.width === "short_inline") {
    return (
      <div key={field.id} className="reco-side-inline-row">
        <span className="reco-side-field__label">
          {field.label}
          <span className="reco-help-tip" title="Needs GSTIN/amount to confirm" aria-label="Needs GSTIN/amount to confirm">?</span>
        </span>
        <div className="reco-side-inline-row__input">
          <input type="text" inputMode="numeric" maxLength={2} aria-label={field.label} value={String(draft[field.id] ?? "")} onChange={(event) => onUpdateDraft(field.id, event.target.value)} />
        </div>
      </div>
    );
  }
  return null;
}

export function renderBasicField(
  field: RecoSettingsField,
  draft: Record<string, string | boolean>,
  onUpdateDraft: (fieldId: string, value: string | boolean) => void,
  onUpdateBinding?: (fieldIds: string[], value: boolean) => void,
  optionLabelOverrides?: OptionLabelOverrides,
  onCommitSettings?: () => void,
) {
  if (field.kind === "checkbox_group") {
    return (
      <div key={field.id} className="preco-basic__exclude-group">
        <span className="preco-basic__exclude-label">{field.label}</span>
        <div className="preco-basic__exclude-items">
          {field.items.map((item) => {
            const checked = item.binding.every((fid) => Boolean(draft[fid]));
            return (
              <label key={item.id} className="purchase-check preco-basic__check">
                <input
                  className="ui-check__input"
                  type="checkbox"
                  checked={checked}
                  onChange={(event) => onUpdateBinding?.(item.binding, event.target.checked)}
                />
                <span>{item.label}</span>
              </label>
            );
          })}
        </div>
      </div>
    );
  }
  if (field.kind === "boolean") {
    return (
      <label key={field.id} className="purchase-check preco-basic__check">
        <input
          className="ui-check__input"
          type="checkbox"
          checked={Boolean(draft[field.id])}
          disabled={field.disabled}
          onChange={(event) => onUpdateDraft(field.id, event.target.checked)}
        />
        <span>{field.label}</span>
      </label>
    );
  }
  if (field.kind === "exclude_inline") {
    return <ExcludeDropdownField key={field.id} field={field} draft={draft} onUpdateDraft={onUpdateDraft} onCommitSettings={onCommitSettings} />;
  }
  if (field.kind === "select_field") {
    if (field.presentation === "segmented") {
      return <SegmentedSettingsField key={field.id} field={field} value={draft[field.id]} onChange={onUpdateDraft} />;
    }
    return (
      <label key={field.id} className="preco-basic__field">
        <span>{field.label}</span>
        <select className="preco-basic__select" style={{ textOverflow: "ellipsis" }} value={String(draft[field.id] ?? "")} disabled={field.disabled} onChange={(event) => onUpdateDraft(field.id, event.target.value)}>
          {field.options?.map((option) => <option key={option.value} value={option.value} disabled={option.disabled}>{optionText(field.id, option, optionLabelOverrides)}</option>)}
        </select>
      </label>
    );
  }
  return (
    <label key={field.id} className="preco-basic__field">
      <span>{field.label}</span>
      <div className="preco-basic__input-shell">
        <input
          type="text"
          inputMode={field.kind === "integer" ? "numeric" : "decimal"}
          className="preco-basic__text-input"
          value={String(draft[field.id] ?? "")}
          onChange={(event) => onUpdateDraft(field.id, event.target.value)}
        />
      </div>
    </label>
  );
}

function SegmentedSettingsField({
  field, value, onChange,
}: {
  field: Extract<RecoSettingsField, { kind: "number" | "integer" | "boolean" | "select_field" }>;
  value: string | boolean;
  onChange: (fieldId: string, value: string) => void;
}) {
  const id = useId();
  return (
    <div className="preco-basic__segmented-field" role="radiogroup" aria-labelledby={id}>
      <span id={id}>{field.label}</span>
      <div className="preco-basic__segments">
        {field.options?.map((option) => (
          <label key={option.value}>
            <input type="radio" name={id} value={option.value} checked={value === option.value}
              disabled={field.disabled || option.disabled} onChange={() => onChange(field.id, option.value)} />
            <span>{option.label}</span>
          </label>
        ))}
      </div>
    </div>
  );
}

function ExcludeDropdownField({
  field,
  draft,
  onUpdateDraft,
  onCommitSettings,
}: {
  field: Extract<RecoSettingsField, { kind: "exclude_inline" }>;
  draft: Record<string, string | boolean>;
  onUpdateDraft: (fieldId: string, value: string | boolean) => void;
  onCommitSettings?: () => void;
}) {
  const [open, setOpen] = useState(false);
  const [changed, setChanged] = useState(false);
  const rootRef = useRef<HTMLDivElement>(null);
  const selected = field.items.filter((item) => item.binding.every((fieldId) => Boolean(draft[fieldId]))).map((item) => item.label);

  function closeAndSave() {
    if (!open) return;
    setOpen(false);
    if (changed) {
      setChanged(false);
      onCommitSettings?.();
    }
  }

  useEffect(() => {
    function onPointerDown(event: MouseEvent) {
      if (rootRef.current && !rootRef.current.contains(event.target as Node)) closeAndSave();
    }
    function onKeyDown(event: KeyboardEvent) {
      if (event.key === "Escape") closeAndSave();
    }
    document.addEventListener("mousedown", onPointerDown);
    document.addEventListener("keydown", onKeyDown);
    return () => {
      document.removeEventListener("mousedown", onPointerDown);
      document.removeEventListener("keydown", onKeyDown);
    };
  });

  return (
    <div ref={rootRef} className="preco-basic__field preco-basic__exclude-select">
      <span>{field.label}</span>
      <button type="button" className="preco-basic__select preco-basic__multi-select" aria-expanded={open} onClick={() => open ? closeAndSave() : setOpen(true)}>
        <span title={selected.join(", ") || "None"} style={{ overflow: "hidden", textOverflow: "ellipsis", whiteSpace: "nowrap" }}>{selected.join(", ") || "None"}</span>
      </button>
      {open ? (
        <div className="preco-basic__exclude-menu">
          {field.items.map((item) => {
            const checked = item.binding.every((fieldId) => Boolean(draft[fieldId]));
            return <label key={item.id} className="purchase-check preco-basic__exclude-option"><input className="ui-check__input" type="checkbox" checked={checked} onChange={(event) => { item.binding.forEach((fieldId) => onUpdateDraft(fieldId, event.target.checked)); setChanged(true); }} /><span>{item.label}</span></label>;
          })}
        </div>
      ) : null}
    </div>
  );
}

export function renderMatrixField(
  cell: Extract<Extract<RecoSettingsSection, { kind: "tier_matrix" }>["rows"][number]["cells"][number], { kind: "field" }>,
  draft: Record<string, string | boolean>,
  onUpdateDraft: (fieldId: string, value: string | boolean) => void,
) {
  if (cell.fieldKind === "boolean") {
    return <CheckboxField label="" checked={Boolean(draft[cell.fieldId])} onChange={(value) => onUpdateDraft(cell.fieldId, value)} />;
  }
  return (
    <InlineTableInput
      ariaLabel={cell.fieldId}
      value={String(draft[cell.fieldId] ?? "")}
      onChange={(value) => onUpdateDraft(cell.fieldId, value)}
      suffix={cell.suffix}
      prefix={cell.prefix || undefined}
      inputMode={cell.fieldKind === "integer" ? "numeric" : "decimal"}
    />
  );
}
