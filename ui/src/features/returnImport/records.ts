import type { ConsoMissingPayload } from "../overview/consoRecords";

export type ReturnImportItem = {
  itemId: string;
  sourceNames: string[];
  sourceDetails: { name: string; size: number; modified: string }[];
  sourceSha256: string;
  label: string;
  returnType: string;
  fileFormat: string;
  gstin: string;
  period: string;
  periodLabel: string;
  destinationName: string;
  status: string;
  reason: string;
  requestedMissing: boolean;
  selectable: boolean;
  selectedByDefault: boolean;
  conflictKind: string;
  existingSha256: string;
};

export type ReturnImportReview = {
  selectedDir: string;
  scannedFiles: number;
  items: ReturnImportItem[];
  summary: {
    valid: number;
    requestedMissing: number;
    otherValid: number;
    invalid: number;
    alreadyImported: number;
    conflicts: number;
  };
};

export type ReturnImportResult = {
  importedFiles: number;
  skippedFiles: number;
  importedByLabel: Record<string, number>;
  messages: string[];
  remainingMissing: ConsoMissingPayload;
  temporaryPaths: string[];
  selectedNames: string[];
  saved: boolean;
  indexError?: string;
  importError?: string;
};

export type ReturnCoverage = {
  availablePeriods: string[];
  missingPeriods: string[];
  unverifiedPeriods?: string[];
  available: number;
  total: number;
  indexState: string;
};
