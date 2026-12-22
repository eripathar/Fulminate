import type { PurchaseRecoPeriodRow } from "../../purchaseRecoRecords";

function periodRank(period: string): number {
  const month = Number(period.slice(0, 2));
  const year = Number(period.slice(2, 6));
  if (!Number.isFinite(month) || !Number.isFinite(year)) {
    return Number.NEGATIVE_INFINITY;
  }
  return year * 100 + month;
}

export function getFyFromPeriod(period: string): string {
  const month = Number(period.slice(0, 2));
  const year = Number(period.slice(2, 6));
  if (!Number.isFinite(month) || !Number.isFinite(year)) {
    return "";
  }
  if (month >= 4) {
    return `${year}-${String(year + 1).slice(2)}`;
  }
  return `${year - 1}-${String(year).slice(2)}`;
}

export function buildRangeSelection(
  rows: PurchaseRecoPeriodRow[],
  fromPeriod: string,
  toPeriod: string,
): Record<string, boolean> {
  const fromRank = periodRank(fromPeriod);
  const toRank = periodRank(toPeriod);
  return Object.fromEntries(
    rows.map((row) => {
      const rank = periodRank(row.period);
      return [row.period, rank >= fromRank && rank <= toRank];
    }),
  );
}

export function getSelectedRange(
  rows: PurchaseRecoPeriodRow[],
  selectedPeriods: Record<string, boolean>,
): { fromPeriod: string; toPeriod: string } | null {
  const selected = rows
    .filter((row) => Boolean(selectedPeriods[row.period]))
    .map((row) => row.period)
    .sort((left, right) => periodRank(left) - periodRank(right));
  if (!selected.length) {
    return null;
  }
  return {
    fromPeriod: selected[0],
    toPeriod: selected[selected.length - 1],
  };
}

export function isPeriodWithinRows(rows: PurchaseRecoPeriodRow[], period: string): boolean {
  return rows.some((row) => row.period === period);
}

export function sortPeriodsDesc(rows: PurchaseRecoPeriodRow[]): PurchaseRecoPeriodRow[] {
  return [...rows].sort((left, right) => periodRank(right.period) - periodRank(left.period));
}

export function listFyRanges(rows: PurchaseRecoPeriodRow[]): Array<{ fy: string; fromPeriod: string; toPeriod: string }> {
  const grouped = new Map<string, string[]>();
  for (const row of rows) {
    const fy = getFyFromPeriod(row.period);
    const list = grouped.get(fy) ?? [];
    list.push(row.period);
    grouped.set(fy, list);
  }
  return Array.from(grouped.entries())
    .map(([fy, periods]) => {
      const sorted = [...periods].sort((left, right) => periodRank(left) - periodRank(right));
      return {
        fy,
        fromPeriod: sorted[0],
        toPeriod: sorted[sorted.length - 1],
      };
    })
    .sort((left, right) => periodRank(right.toPeriod) - periodRank(left.toPeriod));
}

export function comparePeriods(left: string, right: string): number {
  return periodRank(left) - periodRank(right);
}
