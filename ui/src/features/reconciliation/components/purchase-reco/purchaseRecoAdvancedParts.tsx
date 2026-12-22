import type { CSSProperties } from "react";

export function CheckboxField({ label, checked, onChange }: { label: string; checked: boolean; onChange: (value: boolean) => void }) {
  return (
    <label className="purchase-check">
      <input className="ui-check__input" type="checkbox" checked={checked} onChange={(event) => onChange(event.target.checked)} />
      {label ? <span>{label}</span> : null}
    </label>
  );
}

export function InlineTableInput({
  ariaLabel,
  value,
  onChange,
  suffix,
  prefix,
  inputMode,
  style,
}: {
  ariaLabel: string;
  value: string;
  onChange: (value: string) => void;
  suffix?: string;
  prefix?: string;
  inputMode?: "decimal" | "numeric";
  style?: CSSProperties;
}) {
  return (
    <div className="purchase-field__input-shell purchase-field__input-shell--percent purchase-field__input-shell--inline-table" style={style}>
      {prefix ? <span className="purchase-field__suffix purchase-field__suffix--prefix">{prefix}</span> : null}
      <input aria-label={ariaLabel} type="text" inputMode={inputMode ?? "decimal"} value={value} onChange={(event) => onChange(event.target.value)} />
      {suffix ? <span className="purchase-field__suffix">{suffix}</span> : null}
    </div>
  );
}
