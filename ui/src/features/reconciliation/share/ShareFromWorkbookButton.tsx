import { useRef } from "react";

/** Opens a finished Purchase Reco workbook for Share; the file is uploaded and read, never edited. */
export function ShareFromWorkbookButton({ disabled, onFile }: { disabled?: boolean; onFile: (file: File) => void }) {
  const inputRef = useRef<HTMLInputElement>(null);
  return <>
    <button type="button" className="purchase-button purchase-button--ghost" disabled={disabled} onClick={() => inputRef.current?.click()}>
      Share from workbook…
    </button>
    <input
      ref={inputRef}
      type="file"
      accept=".xlsx"
      hidden
      aria-label="Choose a Purchase Reco workbook to share"
      onChange={(event) => {
        const file = event.target.files?.[0];
        event.target.value = "";
        if (file) onFile(file);
      }}
    />
  </>;
}
