import { useCallback, useEffect, useMemo, useState } from "react";
import { TopbarRangeSelector, type TopbarRangeChip } from "./TopbarRangeSelector";
import { isFiscalYearRangeInput, parseFiscalYearRangeInput } from "../utils/monthPeriodParser";

type TopbarPeriodYearChip = {
  key: string;
  label: string;
  fromValue: string;
  toValue: string;
};

type TopbarPeriodRangeControllerProps = {
  hostId?: string;
  currentFromValue: string;
  currentToValue: string;
  formatDisplay: (value: string) => string;
  parseInput: (value: string, fallbackValue?: string | null) => string | null;
  onApplyRange: (fromValue: string, toValue: string) => boolean | void;
  onDismissRange?: () => void;
  monthChips: TopbarRangeChip[];
  yearChips: TopbarPeriodYearChip[];
  fromPlaceholder?: string;
  toPlaceholder?: string;
  fromLabel?: string;
  toLabel?: string;
  monthLabel?: string;
  yearLabel?: string;
  monthChipCount?: number;
  yearChipCount?: number;
};

export function TopbarPeriodRangeController({
  hostId,
  currentFromValue,
  currentToValue,
  formatDisplay,
  parseInput,
  onApplyRange,
  onDismissRange,
  monthChips,
  yearChips,
  fromPlaceholder = "Feb-2026",
  toPlaceholder = "Mar-2026",
  fromLabel = "From",
  toLabel = "To",
  monthLabel = "Month",
  yearLabel = "Year",
  monthChipCount = 3,
  yearChipCount = 3,
}: TopbarPeriodRangeControllerProps) {
  const [fromInput, setFromInput] = useState("");
  const [toInput, setToInput] = useState("");
  const [monthOffset, setMonthOffset] = useState(0);
  const [yearOffset, setYearOffset] = useState(0);

  useEffect(() => {
    setFromInput(formatDisplay(currentFromValue));
    setToInput(formatDisplay(currentToValue));
  }, [currentFromValue, currentToValue, formatDisplay]);

  const visibleMonths = useMemo(
    () => monthChips.slice(monthOffset, monthOffset + monthChipCount),
    [monthChipCount, monthChips, monthOffset],
  );
  const visibleYears = useMemo(
    () => yearChips.slice(yearOffset, yearOffset + yearChipCount),
    [yearChipCount, yearChips, yearOffset],
  );

  const applyAndFormatRange = useCallback(
    (fromValue: string, toValue: string) => {
      const applied = onApplyRange(fromValue, toValue);
      if (applied === false) {
        return false;
      }
      setFromInput(formatDisplay(fromValue));
      setToInput(formatDisplay(toValue));
      return true;
    },
    [formatDisplay, onApplyRange],
  );

  const restoreCurrentRange = useCallback(() => {
    setFromInput(formatDisplay(currentFromValue));
    setToInput(formatDisplay(currentToValue));
  }, [currentFromValue, currentToValue, formatDisplay]);

  const commitRange = useCallback(
    (closePanel: boolean, nextValues?: { fromValue?: string; toValue?: string }) => {
      const nextFromValue = nextValues?.fromValue ?? fromInput;
      const nextToValue = nextValues?.toValue ?? toInput;
      const parsedFrom = parseInput(nextFromValue, currentFromValue);
      const parsedTo = parseInput(nextToValue, parsedFrom ?? currentToValue);
      if (!parsedFrom || !parsedTo) {
        if (closePanel) {
          restoreCurrentRange();
        }
        return false;
      }
      const applied = applyAndFormatRange(parsedFrom, parsedTo);
      if (!applied && closePanel) {
        restoreCurrentRange();
      }
      return applied;
    },
    [applyAndFormatRange, currentFromValue, currentToValue, fromInput, parseInput, restoreCurrentRange, toInput],
  );

  const commitFromFiscalRange = useCallback(() => {
    if (!isFiscalYearRangeInput(fromInput)) {
      return false;
    }
    const fiscalRange = parseFiscalYearRangeInput(fromInput);
    if (!fiscalRange) {
      restoreCurrentRange();
      return true;
    }
    commitRange(true, fiscalRange);
    return true;
  }, [commitRange, fromInput, restoreCurrentRange]);

  const dismissRange = useCallback(() => {
    setFromInput(formatDisplay(currentFromValue));
    setToInput(formatDisplay(currentToValue));
    onDismissRange?.();
  }, [currentFromValue, currentToValue, formatDisplay, onDismissRange]);

  return (
    <TopbarRangeSelector
      hostId={hostId}
      fromValue={fromInput}
      toValue={toInput}
      fromPlaceholder={fromPlaceholder}
      toPlaceholder={toPlaceholder}
      fromLabel={fromLabel}
      toLabel={toLabel}
      monthLabel={monthLabel}
      yearLabel={yearLabel}
      monthChips={visibleMonths}
      yearChips={visibleYears.map((chip) => ({
        key: chip.key,
        label: chip.label,
        onSelect: () => {
          applyAndFormatRange(chip.fromValue, chip.toValue);
        },
      }))}
      onFromChange={setFromInput}
      onToChange={setToInput}
      onCommit={commitRange}
      onFromCommit={commitFromFiscalRange}
      onDismiss={dismissRange}
      onMonthBack={() => setMonthOffset((current) => Math.max(0, current - 1))}
      onMonthForward={() =>
        setMonthOffset((current) => Math.min(Math.max(monthChips.length - monthChipCount, 0), current + 1))
      }
      onYearBack={() => setYearOffset((current) => Math.max(0, current - 1))}
      onYearForward={() =>
        setYearOffset((current) => Math.min(Math.max(yearChips.length - yearChipCount, 0), current + 1))
      }
      disableMonthBack={monthOffset === 0}
      disableMonthForward={monthOffset + monthChipCount >= monthChips.length}
      disableYearBack={yearOffset === 0}
      disableYearForward={yearOffset + yearChipCount >= yearChips.length}
    />
  );
}
