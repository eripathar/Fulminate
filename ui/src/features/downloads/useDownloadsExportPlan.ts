import type { ConsoReturnType } from "../overview/consoRecords";
import type { DownloadSelectionItem, LedgerKind } from "./records";
import { normalizedMonthFromCompactPeriod } from "../../shared/utils/monthPeriodParser";

type DownloadsConsoExportPlanItem = {
  kind: "conso";
  key: ConsoReturnType;
  label: string;
  periods: string[];
  selectedCount: number;
  supportsValidation: boolean;
};

type DownloadsLedgerExportPlanItem = {
  kind: "ledger";
  key: LedgerKind;
  label: string;
  periods: string[];
  selectedCount: number;
};

export type DownloadsExportPlanItem = DownloadsConsoExportPlanItem | DownloadsLedgerExportPlanItem;

export type DownloadsExportPlan = {
  jobs: DownloadsExportPlanItem[];
  consoJobs: DownloadsConsoExportPlanItem[];
  ledgerJobs: DownloadsLedgerExportPlanItem[];
  totalJobs: number;
  hasValidationTargets: boolean;
};

const CONSO_ORDER: ConsoReturnType[] = ["GSTR1", "GSTR2B", "GSTR3B"];
const LEDGER_ORDER: LedgerKind[] = ["ECL", "ECRL", "ECRR"];

const CONSO_COLUMN_TO_RETURN: Partial<Record<string, ConsoReturnType>> = {
  GSTR1_zip: "GSTR1",
  GSTR1_pdf: "GSTR1",
  GSTR2B_json: "GSTR2B",
  GSTR2B_excel: "GSTR2B",
  GSTR3B_json: "GSTR3B",
  GSTR3B_pdf: "GSTR3B",
  GSTR3B_sysgen_pdf: "GSTR3B",
};

const RETURN_LABELS: Record<ConsoReturnType, string> = {
  GSTR1: "GSTR 1",
  GSTR2B: "GSTR 2B",
  GSTR3B: "GSTR 3B",
};

const LEDGER_LABELS: Record<LedgerKind, string> = {
  ECL: "ECL",
  ECRL: "ECrL",
  ECRR: "ECRR",
};

function comparePeriods(left: string, right: string): number {
  const leftNormalized = normalizedMonthFromCompactPeriod(left) ?? left;
  const rightNormalized = normalizedMonthFromCompactPeriod(right) ?? right;
  return leftNormalized.localeCompare(rightNormalized);
}

function dedupeAndSortPeriods(periods: string[]): string[] {
  return Array.from(new Set(periods)).sort(comparePeriods);
}

export function useDownloadsExportPlan(selectionItems: DownloadSelectionItem[]): DownloadsExportPlan {
  const consoPeriods = new Map<ConsoReturnType, string[]>();
  const ledgerPeriods = new Map<LedgerKind, string[]>();

  for (const item of selectionItems) {
    const returnType = CONSO_COLUMN_TO_RETURN[item.columnKey];
    if (returnType) {
      const periods = consoPeriods.get(returnType) ?? [];
      periods.push(item.period);
      consoPeriods.set(returnType, periods);
      continue;
    }

    if (item.columnKey === "ECL" || item.columnKey === "ECRL" || item.columnKey === "ECRR") {
      if (item.state !== "available") {
        continue;
      }
      const periods = ledgerPeriods.get(item.columnKey) ?? [];
      periods.push(item.period);
      ledgerPeriods.set(item.columnKey, periods);
    }
  }

  const orderedConsoJobs = CONSO_ORDER
    .map((returnType) => {
      const periods = dedupeAndSortPeriods(consoPeriods.get(returnType) ?? []);
      if (!periods.length) {
        return null;
      }
      return {
        kind: "conso" as const,
        key: returnType,
        label: RETURN_LABELS[returnType],
        periods,
        selectedCount: periods.length,
        supportsValidation: true,
      };
    })
    .filter((job): job is DownloadsConsoExportPlanItem => Boolean(job));

  const orderedLedgerJobs = LEDGER_ORDER
    .map((ledgerKind) => {
      const periods = dedupeAndSortPeriods(ledgerPeriods.get(ledgerKind) ?? []);
      if (!periods.length) {
        return null;
      }
      return {
        kind: "ledger" as const,
        key: ledgerKind,
        label: LEDGER_LABELS[ledgerKind],
        periods,
        selectedCount: periods.length,
      };
    })
    .filter((job): job is DownloadsLedgerExportPlanItem => Boolean(job));

  const jobs: DownloadsExportPlanItem[] = [...orderedConsoJobs, ...orderedLedgerJobs];

  return {
    jobs,
    consoJobs: orderedConsoJobs,
    ledgerJobs: orderedLedgerJobs,
    totalJobs: jobs.length,
    hasValidationTargets: orderedConsoJobs.some((job) => job.supportsValidation),
  };
}
