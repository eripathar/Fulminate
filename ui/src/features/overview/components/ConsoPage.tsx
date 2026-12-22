import { useRef, useState } from "react";
import { FileText } from "lucide-react";
import { ConsoSettingsPanel } from "./ConsoSettingsPanel";
import { WorkspacePageHeader } from "../../../app/shell/WorkspacePageHeader";
import type { SelectedClient } from "../../clients/records";
import { ReturnSourceCard } from "../../returnImport/ReturnSourceCard";
import { ReturnSourceDataPanel } from "../../returnImport/ReturnSourceDataPanel";
import { SharedRecoWorkspace } from "../../reconciliation/components/reco-settings/SharedRecoWorkspace";
import type { ConsoKey, ConsoSourceOverrides } from "../consoRecords";
import "../../../styles/purchase-reco-page.css";
import "../../../styles/purchase-reco-basic.css";
import "../../../styles/purchase-reco-buttons.css";

type Props = {
  consoKey: ConsoKey;
  selectedClient: SelectedClient;
  defaultDownloadDir: string;
  selectedPeriods: string[];
  busy: boolean;
  onNavigateBack: () => void;
  onRun: (key: ConsoKey, validate: boolean, sourceOverrides: ConsoSourceOverrides) => Promise<unknown>;
  onMergePdfs: (key: "gstr1" | "gstr3b") => Promise<unknown>;
};

export function ConsoPage(props: Props) {
  const [gstr1Paths, setGstr1Paths] = useState<string[]>([]);
  const [gstr1PdfPaths, setGstr1PdfPaths] = useState<string[]>([]);
  const [gstr2bPaths, setGstr2bPaths] = useState<string[]>([]);
  const [gstr3bPaths, setGstr3bPaths] = useState<string[]>([]);
  const [error, setError] = useState("");
  const [validate, setValidate] = useState(true);
  const [settingsBusy, setSettingsBusy] = useState(true);
  const cleanupRefs = useRef<Array<(() => Promise<void>) | null>>([]);
  const cleanup = async () => { for (const clear of cleanupRefs.current) await clear?.(); };
  const run = async () => {
    setError("");
    try {
      await props.onRun(props.consoKey, validate, { gstr1Paths, gstr1PdfPaths, gstr2bPaths, gstr3bPaths });
    } catch (runError) {
      setError(runError instanceof Error ? runError.message : "Conso export failed.");
    } finally {
      await cleanup();
    }
  };
  const mergePdfs = async () => {
    if (props.consoKey === "gstr2b") return;
    setError("");
    try {
      await props.onMergePdfs(props.consoKey);
    } catch (mergeError) {
      setError(mergeError instanceof Error ? mergeError.message : "PDF merge failed.");
    }
  };

  return (
    <section className="purchase-page" data-testid="conso-page">
      <WorkspacePageHeader sectionLabel="CONSOLIDATION" onNavigateBack={props.onNavigateBack} />
      <SharedRecoWorkspace
        ariaLabel="Conso source workspace"
        downloadIndexClient={props.selectedClient}
        footerAfterCard={props.consoKey === "gstr1" ? 3 : 2}
        banners={error ? <div className="purchase-inline-error">{error}</div> : null}
        footer={(
          <>
            {props.consoKey !== "gstr2b" ? (
              <button type="button" className="purchase-button purchase-button--ghost" disabled={props.busy} onClick={() => void mergePdfs()}>
                <FileText size={16} aria-hidden="true" /> Merge PDFs
              </button>
            ) : null}
            <button type="button" className="purchase-button purchase-button--primary" disabled={props.busy || settingsBusy} onClick={() => void run()}>
              {props.busy ? "Running..." : "Run Conso"}
            </button>
          </>
        )}
      >
        {props.consoKey === "gstr1" ? (
          <>
            <ReturnSourceCard title="GSTR 1 ZIP/JSON">
              <ReturnSourceDataPanel returnType="GSTR1" selectedClient={props.selectedClient} baseDir={props.defaultDownloadDir} periods={props.selectedPeriods} disabled={props.busy} onTemporaryPathsChange={setGstr1Paths} onCleanupReady={(clear) => { cleanupRefs.current[0] = clear; }} onError={setError} />
            </ReturnSourceCard>
            <ReturnSourceCard title="GSTR 1 PDF" status="Validation source (optional)">
              <ReturnSourceDataPanel returnType="GSTR1_PDF" selectedClient={props.selectedClient} baseDir={props.defaultDownloadDir} periods={props.selectedPeriods} disabled={props.busy} onTemporaryPathsChange={setGstr1PdfPaths} onCleanupReady={(clear) => { cleanupRefs.current[1] = clear; }} onError={setError} />
            </ReturnSourceCard>
          </>
        ) : props.consoKey === "gstr2b" ? (
          <>
            <ReturnSourceCard title="GSTR 2B">
              <ReturnSourceDataPanel returnType="GSTR2B" selectedClient={props.selectedClient} baseDir={props.defaultDownloadDir} periods={props.selectedPeriods} disabled={props.busy} onTemporaryPathsChange={setGstr2bPaths} onCleanupReady={(clear) => { cleanupRefs.current[0] = clear; }} onError={setError} />
            </ReturnSourceCard>
            <ReturnSourceCard title="SysGen GSTR 3B PDF" status="Validation source">
              <ReturnSourceDataPanel returnType="GSTR3B" preferSysgenPdf gstr3bPdfOnly selectedClient={props.selectedClient} baseDir={props.defaultDownloadDir} periods={props.selectedPeriods} disabled={props.busy} onTemporaryPathsChange={setGstr3bPaths} onCleanupReady={(clear) => { cleanupRefs.current[1] = clear; }} onError={setError} />
            </ReturnSourceCard>
          </>
        ) : (
          <ReturnSourceCard title="GSTR 3B">
            <ReturnSourceDataPanel returnType="GSTR3B" selectedClient={props.selectedClient} baseDir={props.defaultDownloadDir} periods={props.selectedPeriods} disabled={props.busy} onTemporaryPathsChange={setGstr3bPaths} onCleanupReady={(clear) => { cleanupRefs.current[0] = clear; }} onError={setError} />
          </ReturnSourceCard>
        )}
        <ConsoSettingsPanel key={props.consoKey} consoKey={props.consoKey} busy={props.busy} onValidationChange={setValidate} onBusyChange={setSettingsBusy} />
      </SharedRecoWorkspace>
    </section>
  );
}
