export type ConsoReturnType = "GSTR1" | "GSTR2B" | "GSTR3B";
export type ConsoKey = "gstr1" | "gstr2b" | "gstr3b";
export type TwoBConsoAmendmentMode = "final" | "differential" | "raw";
export type Gstr1ConsoValidationMode = "live_formulas" | "calculated_export";

export type ConsoSourceOverrides = {
  gstr1Paths?: string[];
  gstr1PdfPaths?: string[];
  gstr2bPaths?: string[];
  gstr3bPaths?: string[];
};

export type ConsoMissingPayload = Partial<Record<
  "GSTR1 ZIP" | "GSTR1 PDF" | "GSTR2B JSON" | "GSTR3B JSON" | "GSTR3B PDF" | "GSTR3B SysGen PDF" | "ECL CSV" | "ECrL CSV" | "ECRR CSV",
  string[]
>>;

export type ConsoAmendmentTraceItem = {
  invoice_number: string;
  supplier_gstin: string;
  supplier_name: string;
  amendment_period: string;
  original_period: string;
  source: string;
  cross_fy: boolean;
};

export type ConsoInputPrompt = {
  kind: "amendment_trace" | "amendment_scope";
  items: ConsoAmendmentTraceItem[];
  periods?: string[];
};

export type ConsoJobResult = {
  returnType: ConsoReturnType;
  validate: boolean;
  outputPath: string;
  sourceDesc: string;
  message: string;
  cancelled?: boolean;
  folderOpenError?: string;
  warnings?: { period: string; message: string }[];
  validationStatus?: "success" | "mismatches" | "errors";
  validationMessage?: string;
  periodsWithErrors?: string[];
  periodsWithMismatches?: string[];
  periodSummary?: {
    matchPeriods: string[];
    mismatchPeriods: string[];
    reviewPeriods?: string[];
    missingBySource: Record<string, string[]>;
  } | null;
  validationSummary?: {
    matchedCount: number;
    totalCount: number;
    mismatchPeriods: string[];
  } | null;
};

export type ConsoJobStatus = {
  progress?: import("../../shared/workflowProgress").WorkflowProgress | null;
  jobId: string;
  status: "running" | "stopping" | "awaiting_input" | "done" | "error";
  message: string;
  lastMessage: string;
  messages: string[];
  missingPayload: ConsoMissingPayload | null;
  inputPrompt: ConsoInputPrompt | null;
  availableActions?: string[];
  result: ConsoJobResult | null;
  errors: string[];
};
