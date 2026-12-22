import { useMemo } from "react";
import { TopbarPeriodRangeController } from "../../../../shared/components/TopbarPeriodRangeController";
import type { PurchaseRecoPeriodRow } from "../../purchaseRecoRecords";
import {
  buildRangeSelection,
  comparePeriods,
  getSelectedRange,
  isPeriodWithinRows,
  listFyRanges,
  sortPeriodsDesc,
} from "./purchaseRecoPeriodRange";
import { compactPeriodFromInput, formatCompactPeriodDisplay } from "../../../../shared/utils/monthPeriodParser";

type PurchaseRecoTopbarRangeProps = {
  hostId?: string;
  periodRows: PurchaseRecoPeriodRow[];
  selectedPeriods: Record<string, boolean>;
  onSelectionChange: (next: Record<string, boolean>) => void;
  onErrorChange: (message: string) => void;
};

const MONTH_CHIP_COUNT = 3;
const FY_CHIP_COUNT = 3;
export function PurchaseRecoTopbarRange({
  hostId,
  periodRows,
  selectedPeriods,
  onSelectionChange,
  onErrorChange,
}: PurchaseRecoTopbarRangeProps) {
  const sortedRows = useMemo(() => sortPeriodsDesc(periodRows), [periodRows]);
  const fyRanges = useMemo(() => listFyRanges(periodRows), [periodRows]);
  const selectedRange = useMemo(() => getSelectedRange(periodRows, selectedPeriods), [periodRows, selectedPeriods]);
  const currentFromPeriod = selectedRange?.fromPeriod ?? "";
  const currentToPeriod = selectedRange?.toPeriod ?? "";

  function applyRange(fromPeriod: string, toPeriod: string): boolean {
    if (!isPeriodWithinRows(periodRows, fromPeriod) || !isPeriodWithinRows(periodRows, toPeriod)) {
      onErrorChange("Selected period is outside the available GST download range.");
      return false;
    }
    if (comparePeriods(fromPeriod, toPeriod) > 0) {
      onErrorChange("From period cannot be later than To period.");
      return false;
    }
    onSelectionChange(buildRangeSelection(periodRows, fromPeriod, toPeriod));
    onErrorChange("");
    return true;
  }

  return (
    <TopbarPeriodRangeController
      hostId={hostId}
      currentFromValue={currentFromPeriod}
      currentToValue={currentToPeriod}
      formatDisplay={formatCompactPeriodDisplay}
      parseInput={compactPeriodFromInput}
      onApplyRange={applyRange}
      onDismissRange={() => onErrorChange("")}
      monthChipCount={MONTH_CHIP_COUNT}
      yearChipCount={FY_CHIP_COUNT}
      monthChips={sortedRows.map((row) => ({
        key: row.period,
        label: formatCompactPeriodDisplay(row.period),
        muted: row.status.toLowerCase() !== "available",
        ariaLabel: `${formatCompactPeriodDisplay(row.period)} ${row.status}`,
        onSelect: () => {
          applyRange(row.period, row.period);
        },
      }))}
      yearChips={fyRanges.map((fy) => ({
        key: fy.fy,
        label: fy.fy,
        fromValue: fy.fromPeriod,
        toValue: fy.toPeriod,
      }))}
      yearLabel="Fin. Yr"
    />
  );
}
