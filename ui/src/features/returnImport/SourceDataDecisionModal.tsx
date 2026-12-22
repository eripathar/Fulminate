import { PurchaseRecoModal } from "../reconciliation/components/purchase-reco/PurchaseRecoModal";
import type { RecoReturnSourceType, useSourceDataImport } from "./useSourceDataImport";

type Flow = ReturnType<typeof useSourceDataImport>;

function detailLabel(size: number, modified: string): string {
  const bytes = Number(size || 0);
  const amount = bytes >= 1024 * 1024 ? `${(bytes / 1024 / 1024).toFixed(1)} MB` : `${Math.max(1, Math.round(bytes / 1024))} KB`;
  const date = modified ? new Date(modified).toLocaleString() : "";
  return [amount, date].filter(Boolean).join(" · ");
}

export function SourceDataDecisionModal({ flow, returnType }: { flow: Flow; returnType: RecoReturnSourceType }) {
  if (!flow.phase) return null;

  if (flow.phase === "clear") {
    return <PurchaseRecoModal title="Clear Imported Files?" showEyebrow={false} onClose={flow.closeModal} actions={<><button type="button" className="purchase-button purchase-button--ghost" onClick={flow.closeModal}>Cancel</button><button type="button" className="purchase-button purchase-button--primary" onClick={() => void flow.clearNow()}>Clear All</button></>}>
      <p>This will remove all files currently added to this import.</p><p>Files already saved in the app will not be deleted.</p>
    </PurchaseRecoModal>;
  }

  if (flow.phase === "rejected") {
    const noValid = flow.review?.items.every((item) => !item.selectable);
    return <PurchaseRecoModal title={noValid ? "No Valid Files Found" : "Files Could Not Be Added"} showEyebrow={false} onClose={() => void flow.clearNow()} actions={<button type="button" className="purchase-button purchase-button--primary" onClick={noValid ? () => void flow.clearNow() : flow.continueRejected}>{noValid ? "Close" : "Continue"}</button>}>
      <p>{noValid ? "None of the selected files could be used:" : "Some selected files could not be used:"}</p>
      <div className="source-data-modal-list">{flow.rejected.map((item) => <div key={item.itemId}><strong>{item.sourceNames.join(", ")}</strong><span>{item.reason}</span></div>)}</div>
      <p>{noValid ? "Review the files and try again." : "The remaining valid files can still be imported."}</p>
    </PurchaseRecoModal>;
  }

  if (flow.phase === "duplicates") {
    const ready = flow.conflictGroups.every(([period]) => Boolean(flow.choices[period]));
    return <PurchaseRecoModal title={flow.conflictGroups.length === 1 ? "Multiple Files for the Same Period" : "Choose Files for Duplicate Periods"} showEyebrow={false} width="wide" onClose={flow.cancelConflicts} actions={<><button type="button" className="purchase-button purchase-button--ghost" onClick={flow.cancelConflicts}>Cancel</button><button type="button" className="purchase-button purchase-button--primary" disabled={!ready} onClick={flow.confirmChoices}>Use Selected {flow.conflictGroups.length === 1 ? "File" : "Files"}</button></>}>
      <p>Different {returnType} files were found for {flow.conflictGroups.length === 1 ? flow.conflictGroups[0][1][0].periodLabel : `${flow.conflictGroups.length} periods`}. Choose one file for each period.</p>
      <div className="source-data-modal-list">{flow.conflictGroups.map(([period, items]) => <fieldset key={period}><legend>{items[0].periodLabel}</legend>{items.map((item) => <label key={item.itemId} className="purchase-radio"><input type="radio" name={`source-${period}`} checked={flow.choices[period] === item.itemId} onChange={() => flow.setChoices({ ...flow.choices, [period]: item.itemId })} /><span><strong>{item.sourceNames.join(" + ")}</strong><small>{item.sourceDetails.map((detail) => detailLabel(detail.size, detail.modified)).join(" + ")}</small></span></label>)}</fieldset>)}</div>
    </PurchaseRecoModal>;
  }

  return <PurchaseRecoModal title="Replace Existing Imports?" showEyebrow={false} onClose={flow.keepExisting} actions={<><button type="button" className="purchase-button purchase-button--ghost" onClick={flow.keepExisting}>Cancel</button><button type="button" className="purchase-button purchase-button--primary" onClick={flow.confirmReplace}>Replace</button></>}>
    <p>The following periods already exist:</p>
    <div className="source-data-modal-list">{[...new Map(flow.replacementItems.map((item) => [item.period, item])).values()].map((item) => <div key={item.period}><strong>{item.periodLabel}</strong></div>)}</div>
    <p>Do you want to replace them with the newly imported files?</p>
  </PurchaseRecoModal>;
}
