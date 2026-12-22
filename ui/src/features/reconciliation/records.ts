import type { WorkflowProgress } from "../../shared/workflowProgress";
export type RecoKind = "gstr1_vs_3b" | "gstr3b_vs_2b" | "purchase_vs_2b" | "sales_vs_gstr1" | "random_reco" | "outward_vs_ewb_einv" | "gstr8a_vs_2b";

export type RecoRunRequest = {
  recoKind: RecoKind;
  baseDir: string;
  gstinFolder: string;
  fy: string;
  periods?: string[];
  purchaseRegisterPath?: string;
  annual8aPath?: string;
  purchaseRows?: Record<string, unknown>[];
  purchaseImportRef?: string;
  baseSourceKind?: "gstr1" | "books";
  gstr1Paths?: string[];
  gstr1PdfPaths?: string[];
  gstr2bPaths?: string[];
  gstr3bPaths?: string[];
  ewbSourceKind?: "gst_portal" | "ewaybill_portal";
  ewbPaths?: string[];
  einvPaths?: string[];
  algoConfig?: Record<string, unknown>;
  allowMissingPeriods?: boolean;
  taxableTolerance?: number;
  dateToleranceDays?: number;
  fuzzyThreshold?: number;
  reviewState?: Record<string, unknown>;
};

export type RecoPayload = {
  recoKind: string;
  outputPath?: string | null;
  sheetNames: string[];
  periods: string[];
  summary: Record<string, number>;
  details: Record<string, unknown>;
  reviewState: Record<string, unknown>;
};

export type RecoRunResult = {
  status: string;
  message: string;
  data?: RecoPayload;
  errors: string[];
  warnings: string[];
};

export type RecoJobStatus = {
  progress?: WorkflowProgress | null;
  jobId: string;
  status: string;
  message: string;
  lastMessage: string;
  messages?: string[];
  errors: string[];
  warnings: string[];
  data?: RecoRunResult;
};
