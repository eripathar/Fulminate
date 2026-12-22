import { requestJson } from "../../api/client";
import type { ConsoJobStatus, ConsoReturnType, ConsoSourceOverrides, Gstr1ConsoValidationMode, TwoBConsoAmendmentMode } from "./consoRecords";

type ConsoJobApiResponse = {
  progress?: import("../../shared/workflowProgress").WorkflowProgress | null;
  job_id: string;
  status: ConsoJobStatus["status"];
  message: string;
  last_message: string;
  messages: string[];
  missing_payload: ConsoJobStatus["missingPayload"];
  input_prompt?: ConsoJobStatus["inputPrompt"];
  available_actions?: string[];
  result: {
    return_type?: ConsoReturnType;
    validate?: boolean;
    output_path?: string;
    source_desc?: string;
    message?: string;
    cancelled?: boolean;
    folder_open_error?: string;
    warnings?: { period: string; message: string }[];
    validation_status?: "success" | "mismatches" | "errors";
    validation_message?: string;
    periods_with_errors?: string[];
    periods_with_mismatches?: string[];
    period_summary?: {
      match_periods?: string[];
      mismatch_periods?: string[];
      review_periods?: string[];
      missing_by_source?: Record<string, string[]>;
    } | null;
    validation_summary?: {
      matched_count: number;
      total_count: number;
      mismatch_periods: string[];
    } | null;
  } | null;
  errors: string[];
};

function mapJob(response: ConsoJobApiResponse): ConsoJobStatus {
  return {
    jobId: response.job_id,
    status: response.status,
    message: response.message,
    lastMessage: response.last_message,
    messages: response.messages ?? [],
    progress: response.progress,
    missingPayload: response.missing_payload ?? null,
    inputPrompt: response.input_prompt ?? null,
    availableActions: response.available_actions,
    result: response.result
      ? {
          returnType: (response.result.return_type ?? "GSTR1") as ConsoReturnType,
          validate: Boolean(response.result.validate),
          outputPath: response.result.output_path ?? "",
          sourceDesc: response.result.source_desc ?? "",
          message: response.result.message ?? "",
          cancelled: Boolean(response.result.cancelled),
          folderOpenError: response.result.folder_open_error ?? "",
          warnings: response.result.warnings ?? [],
          validationStatus: response.result.validation_status,
          validationMessage: response.result.validation_message ?? "",
          periodsWithErrors: response.result.periods_with_errors ?? [],
          periodsWithMismatches: response.result.periods_with_mismatches ?? [],
          periodSummary: response.result.period_summary
            ? {
                matchPeriods: response.result.period_summary.match_periods ?? [],
                mismatchPeriods: response.result.period_summary.mismatch_periods ?? [],
                reviewPeriods: response.result.period_summary.review_periods ?? [],
                missingBySource: response.result.period_summary.missing_by_source ?? {},
              }
            : null,
          validationSummary: response.result.validation_summary
            ? {
                matchedCount: response.result.validation_summary.matched_count,
                totalCount: response.result.validation_summary.total_count,
                mismatchPeriods: response.result.validation_summary.mismatch_periods ?? [],
              }
            : null,
        }
      : null,
    errors: response.errors ?? [],
  };
}

export async function startConsoJob(payload: {
  baseDir: string;
  gstinFolder: string;
  periods: string[];
  returnType: ConsoReturnType;
  validate: boolean;
  sessionId: string;
} & ConsoSourceOverrides): Promise<ConsoJobStatus> {
  const response = await requestJson<ConsoJobApiResponse>("/api/conso/run-job", {
    method: "POST",
    body: JSON.stringify({
      base_dir: payload.baseDir,
      gstin_folder: payload.gstinFolder,
      periods: payload.periods,
      return_type: payload.returnType,
      validate: payload.validate,
      session_id: payload.sessionId,
      gstr1_paths: payload.gstr1Paths ?? [],
      gstr1_pdf_paths: payload.gstr1PdfPaths ?? [],
      gstr2b_paths: payload.gstr2bPaths ?? [],
      gstr3b_paths: payload.gstr3bPaths ?? [],
    }),
  });
  return mapJob(response);
}

export async function getConsoJob(jobId: string): Promise<ConsoJobStatus> {
  const response = await requestJson<ConsoJobApiResponse>(`/api/conso/job/${jobId}`);
  return mapJob(response);
}

export async function getActiveConsoJob(clientId: string): Promise<ConsoJobStatus | null> {
  const response = await requestJson<ConsoJobApiResponse | null>(`/api/conso/active/${encodeURIComponent(clientId)}`);
  return response ? mapJob(response) : null;
}

type TwoBConsoOptionsResponse = {
  two_b_conso_amendment_mode?: TwoBConsoAmendmentMode;
  two_b_conso_validate_with_sysgen_gstr3b?: boolean;
  two_b_conso_include_type_slicer?: boolean;
  two_b_conso_hide_empty_amendment_columns?: boolean;
  conso_include_first_row_subtotals?: boolean;
  gstr1_conso_validation_mode?: Gstr1ConsoValidationMode;
  gstr1_conso_zero_rows?: ZeroDisplayMode;
  gstr1_conso_zero_columns?: ZeroDisplayMode;
};

export type ZeroDisplayMode = "show" | "hide" | "omit";

export async function fetchTwoBConsoOptions(): Promise<{ amendmentMode: TwoBConsoAmendmentMode; validateWithSysgenGstr3b: boolean; includeFirstRowSubtotals: boolean; includeTypeSlicer: boolean; hideEmptyAmendmentColumns: boolean; gstr1ValidationMode: Gstr1ConsoValidationMode; zeroRows: ZeroDisplayMode; zeroColumns: ZeroDisplayMode }> {
  const response = await requestJson<TwoBConsoOptionsResponse>("/settings/global");
  return {
    amendmentMode: response.two_b_conso_amendment_mode ?? "final",
    validateWithSysgenGstr3b: response.two_b_conso_validate_with_sysgen_gstr3b ?? true,
    includeFirstRowSubtotals: response.conso_include_first_row_subtotals ?? true,
    includeTypeSlicer: response.two_b_conso_include_type_slicer ?? false,
    hideEmptyAmendmentColumns: response.two_b_conso_hide_empty_amendment_columns ?? true,
    gstr1ValidationMode: response.gstr1_conso_validation_mode ?? "live_formulas",
    zeroRows: response.gstr1_conso_zero_rows ?? "show",
    zeroColumns: response.gstr1_conso_zero_columns ?? "show",
  };
}

export async function saveGstr1ZeroDisplay(kind: "rows" | "columns", mode: ZeroDisplayMode): Promise<ZeroDisplayMode> {
  const key = kind === "rows" ? "gstr1_conso_zero_rows" : "gstr1_conso_zero_columns";
  const response = await requestJson<TwoBConsoOptionsResponse>("/settings/global", {
    method: "PUT", body: JSON.stringify({ [key]: mode }),
  });
  return response[key] ?? "show";
}

export async function saveGstr1ConsoValidationMode(mode: Gstr1ConsoValidationMode): Promise<Gstr1ConsoValidationMode> {
  const response = await requestJson<TwoBConsoOptionsResponse>("/settings/global", {
    method: "PUT",
    body: JSON.stringify({ gstr1_conso_validation_mode: mode }),
  });
  return response.gstr1_conso_validation_mode ?? "live_formulas";
}

export async function saveTwoBConsoTypeSlicer(enabled: boolean): Promise<boolean> {
  const response = await requestJson<TwoBConsoOptionsResponse>("/settings/global", {
    method: "PUT",
    body: JSON.stringify({ two_b_conso_include_type_slicer: enabled }),
  });
  return response.two_b_conso_include_type_slicer ?? false;
}

export async function saveTwoBConsoHideEmptyAmendmentColumns(enabled: boolean): Promise<boolean> {
  const response = await requestJson<TwoBConsoOptionsResponse>("/settings/global", {
    method: "PUT",
    body: JSON.stringify({ two_b_conso_hide_empty_amendment_columns: enabled }),
  });
  return response.two_b_conso_hide_empty_amendment_columns ?? true;
}

export async function saveConsoFirstRowSubtotals(enabled: boolean): Promise<boolean> {
  const response = await requestJson<TwoBConsoOptionsResponse>("/settings/global", {
    method: "PUT",
    body: JSON.stringify({ conso_include_first_row_subtotals: enabled }),
  });
  return response.conso_include_first_row_subtotals ?? true;
}

export async function saveTwoBConsoAmendmentMode(mode: TwoBConsoAmendmentMode): Promise<TwoBConsoAmendmentMode> {
  const response = await requestJson<TwoBConsoOptionsResponse>("/settings/global", {
    method: "PUT",
    body: JSON.stringify({ two_b_conso_amendment_mode: mode }),
  });
  return response.two_b_conso_amendment_mode ?? "final";
}

export async function saveTwoBConsoSysgenValidation(enabled: boolean): Promise<boolean> {
  const response = await requestJson<TwoBConsoOptionsResponse>("/settings/global", {
    method: "PUT",
    body: JSON.stringify({ two_b_conso_validate_with_sysgen_gstr3b: enabled }),
  });
  return response.two_b_conso_validate_with_sysgen_gstr3b ?? true;
}

export async function submitConsoMissingAction(jobId: string, action: string, sessionId?: string): Promise<ConsoJobStatus> {
  const response = await requestJson<ConsoJobApiResponse>(`/api/conso/job/${jobId}/missing-action`, {
    method: "POST",
    body: JSON.stringify({
      action,
      session_id: sessionId ?? "",
    }),
  });
  return mapJob(response);
}

export async function createGstr2bHsnCopy(payload: {
  baseDir: string;
  sourcePath: string;
}): Promise<{ outputPath: string; message: string; folderOpenError: string }> {
  const response = await requestJson<{
    output_path: string;
    message: string;
    folder_open_error: string;
  }>("/api/conso-actions/gstr2b-hsn-copy", {
    method: "POST",
    body: JSON.stringify({
      base_dir: payload.baseDir,
      source_path: payload.sourcePath,
    }),
  });
  return {
    outputPath: response.output_path,
    message: response.message,
    folderOpenError: response.folder_open_error,
  };
}
