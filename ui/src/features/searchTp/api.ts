import { requestFormData, requestJson } from "../../api/client";

export type SearchTpInvalidGstin = {
  raw: string;
  gstin: string;
  message: string;
};

export type SearchTpReview = {
  valid: string[];
  invalid: SearchTpInvalidGstin[];
  suggestions: SearchTpCorrectionSuggestion[];
  duplicates: string[];
  ignoredHeaders: number;
};

export type SearchTpCorrectionSuggestion = {
  raw: string;
  original: string;
  corrected: string;
  changes: number[];
};

export type SearchTpRecoveryCandidate = {
  gstin: string;
  changes: number[];
  score: number;
  reason: string;
};

export type SearchTpLocalRecovery = {
  original: string;
  pattern: string;
  selectedPositions: number[];
  suggestedPositions: number[];
  candidates: SearchTpRecoveryCandidate[];
  pan: string;
  panValid: boolean;
  truncated: boolean;
};

export type SearchTpPanMatch = {
  gstin: string;
  stateCode: string;
  stateName: string;
  legalName: string;
  tradeName: string;
  status: string;
};

export type SearchTpRecoveryAudit = {
  originalInput: string;
  recoveredGstin: string;
  method: string;
  pattern: string;
  changedPositions: string;
  panUsed: string;
  portalStatus: string;
  accepted: boolean;
  error: string;
};

export type SearchTpJob = {
  jobId: string;
  status: "running" | "done" | "error" | "cancelled";
  message: string;
  lastMessage: string;
  messages: string[];
  completed: number;
  total: number;
  currentGstin: string;
  outputPath: string;
  outputName: string;
  result: SearchTpResult | null;
  errors: string[];
};

export type SearchTpResult = {
  gstin: string;
  legalName: string;
  tradeName: string;
  registrationDate: string;
  constitution: string;
  status: string;
  taxpayerType: string;
  centreJurisdiction: string;
  stateJurisdiction: string;
  principalAddress: string;
  coreBusinessActivity: string;
  businessActivities: string;
  filingRows: Array<{ return_type?: string; financial_year?: string; tax_period?: string; date_of_filing?: string; status?: string }>;
};

type SearchTpReviewApi = {
  valid: string[];
  invalid?: SearchTpInvalidGstin[];
  suggestions?: SearchTpCorrectionSuggestion[];
  duplicates?: string[];
  ignored_headers?: number;
};

type SearchTpJobApi = {
  job_id: string;
  status: SearchTpJob["status"];
  message: string;
  last_message: string;
  messages?: string[];
  completed: number;
  total: number;
  current_gstin: string;
  output_path?: string | null;
  output_name?: string | null;
  result?: {
    gstin?: string; legal_name?: string; trade_name?: string; registration_date?: string; constitution?: string;
    status?: string; taxpayer_type?: string; centre_jurisdiction?: string; state_jurisdiction?: string;
    principal_address?: string; core_business_activity?: string; business_activities?: string;
    filing_rows?: SearchTpResult["filingRows"];
  } | null;
  errors?: string[];
};

function mapResult(result: SearchTpJobApi["result"]): SearchTpResult | null {
  if (!result) return null;
  return {
    gstin: result.gstin ?? "", legalName: result.legal_name ?? "", tradeName: result.trade_name ?? "",
    registrationDate: result.registration_date ?? "", constitution: result.constitution ?? "", status: result.status ?? "",
    taxpayerType: result.taxpayer_type ?? "", centreJurisdiction: result.centre_jurisdiction ?? "",
    stateJurisdiction: result.state_jurisdiction ?? "", principalAddress: result.principal_address ?? "",
    coreBusinessActivity: result.core_business_activity ?? "", businessActivities: result.business_activities ?? "",
    filingRows: result.filing_rows ?? [],
  };
}

function mapReview(data: SearchTpReviewApi): SearchTpReview {
  return {
    valid: data.valid ?? [],
    invalid: data.invalid ?? [],
    suggestions: data.suggestions ?? [],
    duplicates: data.duplicates ?? [],
    ignoredHeaders: data.ignored_headers ?? 0,
  };
}

function mapJob(data: SearchTpJobApi): SearchTpJob {
  return {
    jobId: data.job_id,
    status: data.status,
    message: data.message,
    lastMessage: data.last_message,
    messages: data.messages ?? [],
    completed: data.completed,
    total: data.total,
    currentGstin: data.current_gstin,
    outputPath: data.output_path ?? "",
    outputName: data.output_name ?? "",
    result: mapResult(data.result),
    errors: data.errors ?? [],
  };
}

export async function reviewSearchTpInput(manualText: string, file: File | null): Promise<SearchTpReview> {
  const formData = new FormData();
  formData.append("manual_text", manualText);
  if (file) {
    formData.append("file", file);
  }
  return mapReview(await requestFormData<SearchTpReviewApi>("/api/search-tp/review", formData, { method: "POST" }));
}

export async function reviewSearchTpPath(manualText: string, filePath: string): Promise<SearchTpReview> {
  return mapReview(await requestJson<SearchTpReviewApi>("/api/search-tp/review-path", {
    method: "POST",
    body: JSON.stringify({ manual_text: manualText, file_path: filePath }),
  }));
}

export function preloadSearchTpCaptcha(): Promise<{ status: "starting" | "ready" }> {
  return requestJson<{ status: "starting" | "ready" }>("/api/search-tp/captcha/preload", { method: "POST" });
}

export async function startSearchTpJob(
  gstins: string[],
  options: { withLogin: boolean; showBrowser: boolean; keepBrowserOpen: boolean; saveScreenshots: boolean; checkFilingStatus: boolean; filingFyLimit: number | null; sessionId?: string },
  recoveryAudits: SearchTpRecoveryAudit[] = [],
): Promise<SearchTpJob> {
  return mapJob(await requestJson<SearchTpJobApi>("/api/search-tp/start", {
    method: "POST",
    body: JSON.stringify({
      gstins,
      mode: options.withLogin ? "with_login" : "without_login",
      session_id: options.sessionId ?? "",
      headless: !options.showBrowser,
      keep_browser_open: options.keepBrowserOpen,
      save_screenshots: options.saveScreenshots,
      check_filing_status: options.checkFilingStatus,
      filing_fy_limit: options.filingFyLimit,
      recovery_audits: recoveryAudits.map((item) => ({
        original_input: item.originalInput,
        recovered_gstin: item.recoveredGstin,
        method: item.method,
        pattern: item.pattern,
        changed_positions: item.changedPositions,
        pan_used: item.panUsed,
        portal_status: item.portalStatus,
        accepted: item.accepted,
        error: item.error,
      })),
    }),
  }));
}

export async function recoverSearchTpLocally(
  original: string,
  positions: number[],
  wildcardCount: 1 | 2,
  unrestricted: boolean,
): Promise<SearchTpLocalRecovery> {
  const data = await requestJson<{
    original: string;
    pattern: string;
    selected_positions?: number[];
    suggested_positions?: number[];
    candidates?: SearchTpRecoveryCandidate[];
    pan?: string | null;
    pan_valid?: boolean;
    truncated?: boolean;
  }>("/api/search-tp/recovery/local", {
    method: "POST",
    body: JSON.stringify({
      original,
      positions,
      wildcard_count: wildcardCount,
      unrestricted,
      max_candidates: 20,
    }),
  });
  return {
    original: data.original,
    pattern: data.pattern,
    selectedPositions: data.selected_positions ?? [],
    suggestedPositions: data.suggested_positions ?? [],
    candidates: data.candidates ?? [],
    pan: data.pan ?? "",
    panValid: Boolean(data.pan_valid),
    truncated: Boolean(data.truncated),
  };
}

export async function recoverSearchTpByPan(pan: string, showBrowser: boolean): Promise<SearchTpPanMatch[]> {
  const data = await requestJson<{
    pan: string;
    matches?: Array<{
      gstin: string;
      state_code?: string;
      state_name?: string;
      legal_name?: string;
      trade_name?: string;
      status?: string;
    }>;
  }>("/api/search-tp/recovery/pan", {
    method: "POST",
    body: JSON.stringify({ pan, headless: !showBrowser }),
  });
  return (data.matches ?? []).map((item) => ({
    gstin: item.gstin,
    stateCode: item.state_code ?? "",
    stateName: item.state_name ?? "",
    legalName: item.legal_name ?? "",
    tradeName: item.trade_name ?? "",
    status: item.status ?? "",
  }));
}

export async function getSearchTpJob(jobId: string): Promise<SearchTpJob> {
  return mapJob(await requestJson<SearchTpJobApi>(`/api/search-tp/job/${jobId}`));
}

export async function openSearchTpOutput(jobId: string, target: "file" | "folder"): Promise<void> {
  await requestJson(`/api/search-tp/job/${jobId}/open/${target}`, { method: "POST" });
}

export async function cancelSearchTpJob(jobId: string): Promise<SearchTpJob> {
  return mapJob(await requestJson<SearchTpJobApi>(`/api/search-tp/job/${jobId}/cancel`, { method: "POST" }));
}
