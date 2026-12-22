import { useEffect } from "react";
import { AlertTriangle, Check, Info, LoaderCircle } from "lucide-react";
import { FileSelector } from "../../shared/components/FileSelector";
import type { SelectedClient } from "../clients/records";
import { SourceDataDecisionModal } from "./SourceDataDecisionModal";
import { useSourceDataImport } from "./useSourceDataImport";
import type { RecoReturnSourceType } from "./useSourceDataImport";
import "../../styles/source-data-card.css";

type Props = {
  returnType: RecoReturnSourceType;
  selectedClient: SelectedClient;
  baseDir: string;
  periods: string[];
  preferSysgenPdf?: boolean;
  allowGstr1Json?: boolean;
  gstr3bPdfOnly?: boolean;
  disabled?: boolean;
  onTemporaryPathsChange?: (paths: string[]) => void;
  onCleanupReady?: (cleanup: () => Promise<void>) => void;
  onError: (message: string) => void;
};

function periodLabel(period: string): string {
  const month = Number(period.slice(0, 2));
  const year = period.slice(2);
  return `${["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"][month - 1] ?? period} ${year}`;
}

export function ReturnSourceDataPanel(props: Props) {
  const flow = useSourceDataImport(props);
  useEffect(() => { props.onCleanupReady?.(flow.clearNow); }, [flow.clearNow, props.onCleanupReady]);
  const coverage = flow.coverage;
  const missing = coverage?.missingPeriods ?? [];
  const unverified = coverage?.unverifiedPeriods ?? [];
  const complete = Boolean(coverage?.total && coverage.available === coverage.total);
  const sourceLabel = { GSTR1: "GSTR 1 ZIP", GSTR1_PDF: "GSTR 1 PDF", GSTR2B: "GSTR 2B", GSTR3B: "GSTR 3B" }[props.returnType];
  const accept = props.returnType === "GSTR1"
    ? (props.allowGstr1Json === false ? ".zip" : ".zip,.json")
    : props.returnType === "GSTR1_PDF" ? ".pdf" : props.returnType === "GSTR3B" ? (props.gstr3bPdfOnly ? ".pdf" : ".pdf,.json") : ".json";
  const extensions = accept.split(",");

  return (
    <>
      <div className="source-data-tabs" role="tablist" aria-label={`${sourceLabel} source mode`}>
        <button type="button" role="tab" aria-selected={flow.mode === "import"} className={flow.mode === "import" ? "is-active" : ""} onClick={() => flow.setMode("import")}>
          Import
        </button>
        <button type="button" role="tab" aria-selected={flow.mode === "existing"} className={flow.mode === "existing" ? "is-active" : ""} onClick={() => flow.setMode("existing")}>Existing</button>
      </div>

      <div className="source-data-body">
        {flow.mode === "existing" ? (
          <div className="source-data-status" role="status">
            {flow.checking ? (
              <><LoaderCircle className="source-data-spin" aria-hidden="true" /><strong>Checking existing downloads...</strong></>
            ) : complete ? (
              <><Check aria-hidden="true" /><strong>Existing downloads available</strong><span>{periodLabel(props.periods[0])} – {periodLabel(props.periods[props.periods.length - 1])}</span></>
            ) : coverage && (coverage.available > 0 || unverified.length > 0) ? (
              <><AlertTriangle aria-hidden="true" /><strong>{coverage.available} of {coverage.total} periods available</strong>
                {unverified.length ? <span><strong>Needs verification</strong> · {unverified.map(periodLabel).join(", ")}. Rescan files in Downloads or import a verified PDF.</span> : null}
                {missing.length === 0 ? null : missing.length <= 2 ? <span>Missing: {missing.map(periodLabel).join(", ")}</span> : (
                  <span className="source-data-missing-tooltip" tabIndex={0}>{missing.length} periods missing <Info size={14} aria-label={`Missing periods: ${missing.map(periodLabel).join(", ")}`} /><span role="tooltip"><b>Missing periods</b>{missing.map((period) => <em key={period}>{periodLabel(period)}</em>)}</span></span>
                )}
              </>
            ) : (
              <><Info aria-hidden="true" /><strong>No existing downloads found</strong><span>Switch to Import to add files</span></>
            )}
          </div>
        ) : flow.processing ? (
          <div className="source-data-status" role="status"><LoaderCircle className="source-data-spin" aria-hidden="true" /><strong>Importing...</strong></div>
        ) : (
          <div className="source-data-import">
            <FileSelector
              ariaLabel={`${sourceLabel} return files`}
              accept={accept}
              allowedExtensions={extensions}
              files={flow.acceptedNames.map((name, index) => ({ id: `${index}-${name}`, label: name }))}
              placeholder={`Paste/drop ${props.returnType === "GSTR1" ? (props.allowGstr1Json === false ? "ZIP" : "ZIP/JSON") : props.returnType === "GSTR1_PDF" ? "PDF" : props.returnType === "GSTR3B" ? (props.gstr3bPdfOnly ? "PDF" : "PDF/JSON") : "JSON"} files here to import`}
              multiple
              maxVisibleRows={4}
              allowRemove={false}
              actionButton={{
                label: "Clear",
                disabled: flow.acceptedNames.length === 0,
                onClick: flow.requestClear,
              }}
              disabled={props.disabled}
              loading={flow.processing}
              onBrowse={flow.browse}
              onUploadFiles={flow.reviewFiles}
              onSelectExistingPath={async (path) => { await flow.reviewPaths([path]); }}
              onRemoveFile={() => flow.requestClear()}
              onError={props.onError}
            />
            <label className="purchase-check source-data-save"><input className="ui-check__input" type="checkbox" checked={flow.save} onChange={(event) => flow.setSave(event.target.checked)} /> <span>Save imports in-app for future use</span></label>
          </div>
        )}
      </div>

      <SourceDataDecisionModal flow={flow} returnType={props.returnType} />
    </>
  );
}
