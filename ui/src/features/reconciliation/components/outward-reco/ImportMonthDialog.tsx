import { useEffect, useState } from "react";
import { useModalAccessibility } from "../../../../shared/hooks/useModalAccessibility";

export type ImportMonthRequest = {
  fileName: string;
  suggestedPeriod: string;
  sampledDates: number;
  mixedMonths: boolean;
  resolve: (period: string | null) => void;
};

export function ImportMonthDialog({ request, onClose }: {
  request: ImportMonthRequest | null;
  onClose: () => void;
}) {
  const [month, setMonth] = useState("");
  useEffect(() => {
    const period = request?.suggestedPeriod || "";
    setMonth(period ? `${period.slice(2)}-${period.slice(0, 2)}` : "");
  }, [request]);
  const cancel = () => { request?.resolve(null); onClose(); };
  const ref = useModalAccessibility<HTMLDivElement>({ enabled: Boolean(request), onClose: cancel });
  if (!request) return null;
  return <div className="client-modal-backdrop">
    <div ref={ref} role="dialog" aria-modal="true" aria-labelledby="import-month-title" tabIndex={-1}
      className="client-modal glass-panel overview-modal">
      <h2 id="import-month-title">Confirm GST import month</h2>
      <p>{request.fileName}</p>
      <p>{request.sampledDates ? `Suggested from ${request.sampledDates} sampled document dates.` : "No usable document dates were found. Choose the return month."}
        {request.mixedMonths ? " The sample contains different months; please check your selection." : ""}</p>
      <label htmlFor="gst-import-month">Import month</label>
      <input id="gst-import-month" type="month" value={month} onChange={(event) => setMonth(event.target.value)} />
      <div className="overview-modal__actions">
        <button className="pill-button pill-button--ghost" type="button" onClick={cancel}>Cancel</button>
        <button className="pill-button" type="button" disabled={!/^20\d{2}-(0[1-9]|1[0-2])$/.test(month)}
          onClick={() => { request.resolve(`${month.slice(5)}${month.slice(0, 4)}`); onClose(); }}>Import</button>
      </div>
    </div>
  </div>;
}
