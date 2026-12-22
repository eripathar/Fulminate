import { ArrowLeft, Copy } from "lucide-react";
import { useState } from "react";
import { TaxpayerIdentitySummary } from "../../shared/components/TaxpayerIdentitySummary";
import type { SearchTpResult } from "./api";

export function SearchTpResultPreview({ result, onBack }: { result: SearchTpResult; onBack: () => void }) {
  return <div className="search-tp-preview">
    <div className="search-tp-preview__header">
      <button className="search-tp-preview__back" type="button" onClick={onBack}><ArrowLeft size={16} /> Back to completion</button>
    </div>
    <section className="search-tp-preview__identity">
      <div><h3>{result.legalName || result.tradeName}</h3><CopyValue value={result.gstin} /></div>
      <TaxpayerIdentitySummary constitution={result.constitution} status={result.status} registrationDate={result.registrationDate} />
    </section>
    <div className="search-tp-preview__grid">
      <Jurisdiction title="Centre jurisdiction" value={result.centreJurisdiction} />
      <Jurisdiction title="State jurisdiction" value={result.stateJurisdiction} />
      <section className="search-tp-preview__card">
        <h4>Business details</h4>
        <dl>
          <Detail label="Taxpayer type" value={result.taxpayerType} />
          <Detail label="Constitution" value={result.constitution} />
          <Detail label="Registered" value={result.registrationDate} />
          <Detail label="Principal place" value={result.principalAddress} />
        </dl>
      </section>
      <section className="search-tp-preview__card">
        <h4>Business activities</h4>
        {result.coreBusinessActivity ? <p><strong>Core:</strong> {result.coreBusinessActivity}</p> : null}
        {result.businessActivities ? <p className="search-tp-preview__activities">{result.businessActivities}</p> : <p>Not captured</p>}
      </section>
    </div>
    {result.filingRows.length ? <section className="search-tp-preview__filing">
      <h4>Filing status</h4>
      <div className="search-tp-preview__table-wrap"><table><thead><tr><th>Return</th><th>FY</th><th>Period</th><th>Filed on</th><th>Status</th></tr></thead>
        <tbody>{result.filingRows.map((row, index) => <tr key={`${row.return_type}-${row.tax_period}-${index}`}><td>{row.return_type || "—"}</td><td>{row.financial_year || "—"}</td><td>{row.tax_period || "—"}</td><td>{row.date_of_filing || "—"}</td><td>{row.status || "—"}</td></tr>)}</tbody>
      </table></div>
    </section> : null}
  </div>;
}

function Jurisdiction({ title, value }: { title: string; value: string }) {
  const displayValue = value.replace(/\s*\(Jurisdictional Office\)\s*/gi, " ").trim();
  return <section className="search-tp-preview__card"><h4>{title}</h4><p className="search-tp-preview__jurisdiction">{displayValue || "Not captured"}</p></section>;
}

function Detail({ label, value }: { label: string; value: string }) {
  return value ? <><dt>{label}</dt><dd>{value}</dd></> : null;
}

function CopyValue({ value }: { value: string }) {
  const [copied, setCopied] = useState(false);
  async function copy() {
    await navigator.clipboard?.writeText(value).catch(() => undefined);
    setCopied(true);
    window.setTimeout(() => setCopied(false), 1200);
  }
  return <span className="search-tp-preview__gstin">{value}<button type="button" onClick={() => void copy()} aria-label="Copy GSTIN" title="Copy GSTIN"><Copy size={14} /></button>{copied ? <small>Copied</small> : null}</span>;
}
