import type { OutwardFileChoice, OutwardSourceFile } from "../../outwardRecoApi";
import { formatCompactPeriodDisplay } from "../../../../shared/utils/monthPeriodParser";

export function OutwardFileChoices({ choices, files, selected, disabled, onChange }: {
  choices: OutwardFileChoice[];
  files: OutwardSourceFile[];
  selected: OutwardSourceFile[];
  disabled: boolean;
  onChange: (file: OutwardSourceFile, checked: boolean) => void;
}) {
  if (!choices.length) return null;
  const paths = new Set(choices.flatMap((choice) => choice.paths));
  return <fieldset className="purchase-inline-note">
    <legend>Choose overlapping files</legend>
    <p>Several files cover the same month and section. Choose one, or both if they contain separate batches. Saved originals stay available.</p>
    {files.filter((file) => paths.has(file.path)).map((file) => <label key={file.path} title={file.path} className="purchase-check preco-basic__check">
      <input type="checkbox" disabled={disabled} checked={selected.some((item) => item.path === file.path)} onChange={(event) => onChange(file, event.target.checked)} />
      <span>{file.fileName}{file.period ? ` (${formatCompactPeriodDisplay(file.period)})` : ""}</span>
    </label>)}
  </fieldset>;
}
