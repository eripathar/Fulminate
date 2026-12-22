import { useCallback, useEffect, useMemo, useState } from "react";
import dayjs from "dayjs";
import {
  GST_MIN_MONTH,
  getCurrentMonth,
  getFYFromMonth,
  listFYOptions,
} from "../../shared/hooks/useDateFilter";
import { requestJson } from "../../api/client";

function clampMinimum(value: string): string {
  return value < GST_MIN_MONTH ? GST_MIN_MONTH : value;
}

function buildPeriods({ fromMonth, toMonth }: { fromMonth: string; toMonth: string }): string[] {
  const periods: string[] = [];
  let cursor = dayjs(`${fromMonth}-01`);
  const end = dayjs(`${toMonth}-01`);
  while (cursor.isSame(end) || cursor.isBefore(end)) {
    periods.push(cursor.format("MMYYYY"));
    cursor = cursor.add(1, "month");
  }
  return periods;
}

export function useWorkspaceDateRange(annual8aActive: boolean) {
  const [maxMonth, setMaxMonth] = useState(getCurrentMonth);
  const [range, setRangeState] = useState(() => {
    const previousCompletedMonth = dayjs().subtract(1, "month").format("YYYY-MM");
    return {
      fromMonth: clampMinimum(previousCompletedMonth),
      toMonth: clampMinimum(previousCompletedMonth),
    };
  });

  const [annualRange, setAnnualRange] = useState(() => {
    const { startYear } = getFYFromMonth(getCurrentMonth());
    return { fromMonth: `${startYear - 1}-04`, toMonth: `${startYear}-03` };
  });
  const activeRange = annual8aActive ? annualRange : range;

  useEffect(() => {
    const refreshCurrentMonth = () => setMaxMonth(getCurrentMonth());
    window.addEventListener("focus", refreshCurrentMonth);
    document.addEventListener("visibilitychange", refreshCurrentMonth);
    return () => {
      window.removeEventListener("focus", refreshCurrentMonth);
      document.removeEventListener("visibilitychange", refreshCurrentMonth);
    };
  }, []);

  const setRange = useCallback((fromMonth: string, toMonth: string) => {
    const nextFrom = clampMinimum(fromMonth);
    const nextTo = clampMinimum(toMonth);
    const [from, to] = nextFrom <= nextTo ? [nextFrom, nextTo] : [nextTo, nextFrom];
    if (annual8aActive) {
      setAnnualRange({ fromMonth: from, toMonth: to });
    } else {
      setRangeState({ fromMonth: from, toMonth: to });
    }
  }, [annual8aActive]);

  const periods = useMemo(() => buildPeriods(activeRange), [activeRange]);

  useEffect(() => {
    void requestJson("/api/tools/workspace-periods", {
      method: "PUT",
      body: JSON.stringify({ periods }),
    }).catch(() => undefined);
  }, [periods]);
  const fyOptions = useMemo(() => listFYOptions(), [maxMonth]);

  return {
    fromMonth: activeRange.fromMonth,
    toMonth: activeRange.toMonth,
    setRange,
    maxMonth,
    fyOptions,
    periods,
  };
}
