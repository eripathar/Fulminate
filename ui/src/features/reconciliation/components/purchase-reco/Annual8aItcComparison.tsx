import { AlertTriangle, CheckCircle2 } from "lucide-react";
import { formatMoney } from "../../../../shared/utils/formatting";

/** Backend-owned 8A vs 2B ITC result (portal Table 8A filters, IMS adjusted); this component only renders it. */
type Annual8aItcComparisonDetails = {
  status: string;
  eight_a_itc: number | null;
  two_b_itc: number | null;
  difference: number | null;
};

const STATUS_MATCH = "MATCH";

function readComparison(details: Record<string, unknown> | undefined): Annual8aItcComparisonDetails | null {
  const value = details?.annual_itc_comparison;
  if (!value || typeof value !== "object") return null;
  const record = value as Record<string, unknown>;
  const amount = (key: string) => (typeof record[key] === "number" ? record[key] as number : null);
  return typeof record.status === "string"
    ? { status: record.status, eight_a_itc: amount("eight_a_itc"), two_b_itc: amount("two_b_itc"), difference: amount("difference") }
    : null;
}

const formatRupees = (value: number | null) => (value === null ? "—" : `₹${formatMoney(value)}`);

export function Annual8aItcComparison({ details }: { details: Record<string, unknown> | undefined }) {
  const comparison = readComparison(details);
  if (!comparison) return null;
  const matched = comparison.status === STATUS_MATCH;
  const rows = [
    { label: "8A ITC (portal)", value: comparison.eight_a_itc },
    { label: "2B ITC (8A filters, IMS adjusted)", value: comparison.two_b_itc },
    { label: "Difference", value: comparison.difference },
  ];
  return (
    <section className="purchase-status-summary__group annual-itc-comparison" aria-label="8A vs 2B ITC">
      <h3>ITC: 8A vs 2B (portal filters)</h3>
      <div className="purchase-status-summary__list">
        {rows.map((row) => (
          <div key={row.label} className="purchase-status-summary__row">
            <span>{row.label}</span>
            <strong className="u-tabular-nums annual-itc-comparison__amount">{formatRupees(row.value)}</strong>
          </div>
        ))}
        <div className={`purchase-status-summary__row annual-itc-comparison__status annual-itc-comparison__status--${matched ? "match" : "mismatch"}`}>
          <span>Result</span>
          <strong>
            {matched ? <CheckCircle2 aria-hidden="true" /> : <AlertTriangle aria-hidden="true" />}
            {comparison.status}
          </strong>
        </div>
      </div>
    </section>
  );
}
