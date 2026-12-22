import { useMemo } from "react";
import { TopbarPeriodRangeController } from "../../shared/components/TopbarPeriodRangeController";
import {
  formatMonthDisplay,
  listMonthOptions,
  type FY,
} from "../../shared/hooks/useDateFilter";
import { parseNormalizedMonthInput } from "../../shared/utils/monthPeriodParser";

type PeriodSwitcherProps = {
  fromMonth: string;
  toMonth: string;
  maxMonth: string;
  fyOptions: FY[];
  onRangeChange: (fromMonth: string, toMonth: string) => void;
};

const MONTH_CHIP_COUNT = 3;
const FY_CHIP_COUNT = 3;
export function PeriodSwitcher({
  fromMonth,
  toMonth,
  maxMonth,
  fyOptions,
  onRangeChange,
}: PeriodSwitcherProps) {
  const availableMonths = useMemo(() => listMonthOptions(undefined, maxMonth), [maxMonth]);

  return (
    <TopbarPeriodRangeController
      currentFromValue={fromMonth}
      currentToValue={toMonth}
      formatDisplay={formatMonthDisplay}
      parseInput={parseNormalizedMonthInput}
      onApplyRange={(nextFromMonth, nextToMonth) => {
        onRangeChange(nextFromMonth, nextToMonth);
        window.dispatchEvent(new Event("fulminate:period-range-applied"));
        return true;
      }}
      monthChipCount={MONTH_CHIP_COUNT}
      yearChipCount={FY_CHIP_COUNT}
      monthChips={availableMonths.map((month) => ({
        key: month,
        label: formatMonthDisplay(month),
        onSelect: () => {
          onRangeChange(month, month);
        },
      }))}
      yearChips={fyOptions.map((fy) => ({
        key: fy.startMonth,
        label: fy.displayLabel,
        fromValue: fy.startMonth,
        toValue: fy.endMonth > maxMonth ? maxMonth : fy.endMonth,
      }))}
    />
  );
}
