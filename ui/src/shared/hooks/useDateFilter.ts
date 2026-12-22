import { useMemo, useState } from "react";
import dayjs from "dayjs";
import { formatNormalizedMonthPeriod } from "../utils/monthPeriodParser";

export type FY = {
  label: string;
  labelShort: string;
  displayLabel: string;
  startMonth: string;
  endMonth: string;
  startYear: number;
  endYear: number;
};

export type DateFilter = {
  from: string;
  to: string;
  label: string;
};

export const GST_MIN_MONTH = "2017-07";

export function getCurrentMonth(): string {
  return dayjs().format("YYYY-MM");
}

export function getFYFromMonth(yyyyMM: string): FY {
  const d = dayjs(`${yyyyMM}-01`);
  const startYear = d.month() >= 3 ? d.year() : d.year() - 1;
  const endYear = startYear + 1;
  return {
    label: `FY ${startYear}-${String(endYear).slice(2)}`,
    labelShort: `FY${String(startYear).slice(2)}-${String(endYear).slice(2)}`,
    displayLabel: `${startYear}-${String(endYear).slice(2)}`,
    startMonth: `${startYear}-04`,
    endMonth: `${endYear}-03`,
    startYear,
    endYear,
  };
}

export function getCurrentFYStartYear(): number {
  const now = dayjs();
  return now.month() >= 3 ? now.year() : now.year() - 1;
}

export function listFYOptions(fromYear = 2017): FY[] {
  const toYear = getCurrentFYStartYear();
  const fys: FY[] = [];
  for (let y = fromYear; y <= toYear; y += 1) {
    fys.push(getFYFromMonth(`${y}-04`));
  }
  return fys.reverse();
}

export function formatMonthDisplay(yyyyMM: string): string {
  return formatNormalizedMonthPeriod(yyyyMM);
}

export function listMonthOptions(fromMonth = GST_MIN_MONTH, toMonth = getCurrentMonth()): string[] {
  const months: string[] = [];
  let cursor = dayjs(`${toMonth}-01`);
  const min = dayjs(`${fromMonth}-01`);
  while (cursor.isSame(min) || cursor.isAfter(min)) {
    months.push(cursor.format("YYYY-MM"));
    cursor = cursor.subtract(1, "month");
  }
  return months;
}

function clampAnchorMonth(value: string, maxMonth: string): string {
  if (!value || value < GST_MIN_MONTH) {
    return GST_MIN_MONTH;
  }
  if (value > maxMonth) {
    return maxMonth;
  }
  return value;
}

export function useDateFilter() {
  const maxMonth = getCurrentMonth();
  const [range, setRangeState] = useState(() => {
    const currentMonth = clampAnchorMonth(getCurrentMonth(), maxMonth);
    return { fromMonth: currentMonth, toMonth: currentMonth };
  });

  function setRange(fromMonth: string, toMonth: string) {
    const nextFrom = clampAnchorMonth(fromMonth, maxMonth);
    const nextTo = clampAnchorMonth(toMonth, maxMonth);
    if (nextFrom <= nextTo) {
      setRangeState({ fromMonth: nextFrom, toMonth: nextTo });
      return;
    }
    setRangeState({ fromMonth: nextTo, toMonth: nextFrom });
  }

  const filter = useMemo((): DateFilter => {
    return {
      from: range.fromMonth,
      to: range.toMonth,
      label:
        range.fromMonth === range.toMonth
          ? formatMonthDisplay(range.fromMonth)
          : `${formatMonthDisplay(range.fromMonth)} to ${formatMonthDisplay(range.toMonth)}`,
    };
  }, [range.fromMonth, range.toMonth]);

  return {
    fromMonth: range.fromMonth,
    toMonth: range.toMonth,
    setRange,
    maxMonth,
    filter,
  };
}
