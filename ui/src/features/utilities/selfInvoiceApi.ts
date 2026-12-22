import { requestFormData, requestJson } from "../../api/client";

export type SelfInvoiceDefaults = {
  defaultOutputDir: string;
  maxWorkbookBytes: number;
};

export type SelfInvoiceIssueRow = {
  rowNumber: number;
  invoiceNumber: string;
  errors: string[];
  warnings: string[];
};

export type SelfInvoicePreflight = {
  sourceSha256: string;
  totalRows: number;
  validRows: number;
  warningRows: number;
  errorRows: number;
  repeatedInvoiceGroups: Array<{ invoiceNumber: string; rowNumbers: number[] }>;
  serialIssues: Array<{
    issueType: string;
    invoiceNumber: string;
    sourcePosition: number | null;
    message: string;
  }>;
  issueRows: SelfInvoiceIssueRow[];
  warnings: string[];
  blockingReasons: string[];
};

export type SelfInvoiceGeneration = {
  generated: number;
  skipped: number;
  runDir: string;
  processedWorkbookPath: string;
  outputPaths: string[];
  warnings: string[];
  activityId: string;
  openTarget: "folder";
  message: string;
  results: Array<{
    rowNumbers: number[];
    invoiceNumber: string;
    status: string;
    pdfPath: string | null;
    error: string;
  }>;
};

type ApiPreflight = {
  source_sha256: string;
  total_rows: number;
  valid_rows: number;
  warning_rows: number;
  error_rows: number;
  repeated_invoice_groups: Array<{ invoice_number: string; row_numbers: number[] }>;
  serial_issues: Array<{
    issue_type: string;
    invoice_number: string;
    source_position: number | null;
    message: string;
  }>;
  issue_rows: Array<{
    row_number: number;
    invoice_number: string;
    errors: string[];
    warnings: string[];
  }>;
  warnings: string[];
  blocking_reasons: string[];
};

type ApiGeneration = {
  generated: number;
  skipped: number;
  run_dir: string;
  processed_workbook_path: string;
  output_paths: string[];
  warnings: string[];
  activity_id: string;
  open_target: "folder";
  message: string;
  results: Array<{
    row_numbers: number[];
    invoice_number: string;
    status: string;
    pdf_path: string | null;
    error: string;
  }>;
};

export async function fetchSelfInvoiceDefaults(): Promise<SelfInvoiceDefaults> {
  const response = await requestJson<{ default_output_dir: string; max_workbook_bytes: number }>(
    "/api/utilities/self-invoices/defaults",
  );
  return {
    defaultOutputDir: response.default_output_dir,
    maxWorkbookBytes: response.max_workbook_bytes,
  };
}

export async function createSelfInvoiceInputTemplate(): Promise<{ storedPath: string; fileName: string }> {
  const response = await requestJson<{ stored_path: string; file_name: string }>(
    "/api/utilities/self-invoices/template",
    { method: "POST" },
  );
  return { storedPath: response.stored_path, fileName: response.file_name };
}

export async function preflightSelfInvoicePath(payload: {
  path: string;
  mergeRepeatedRows: boolean;
}): Promise<SelfInvoicePreflight> {
  return mapPreflight(await requestJson<ApiPreflight>("/api/utilities/self-invoices/preflight-path", {
    method: "POST",
    body: JSON.stringify({
      path: payload.path,
      merge_repeated_rows: payload.mergeRepeatedRows,
    }),
  }));
}

export async function preflightSelfInvoiceUpload(payload: {
  file: File;
  mergeRepeatedRows: boolean;
}): Promise<SelfInvoicePreflight> {
  const form = new FormData();
  form.append("file", payload.file, payload.file.name);
  form.append("merge_repeated_rows", String(payload.mergeRepeatedRows));
  return mapPreflight(await requestFormData<ApiPreflight>("/api/utilities/self-invoices/preflight-upload", form, {
    method: "POST",
  }));
}

export async function generateSelfInvoicePath(payload: {
  path: string;
  expectedSha256: string;
  mergeRepeatedRows: boolean;
  pdfOutput: "separate" | "merged" | "both";
  engine: "reportlab" | "excel";
}): Promise<SelfInvoiceGeneration> {
  return mapGeneration(await requestJson<ApiGeneration>("/api/utilities/self-invoices/generate-path", {
    method: "POST",
    body: JSON.stringify({
      path: payload.path,
      expected_sha256: payload.expectedSha256,
      merge_repeated_rows: payload.mergeRepeatedRows,
      pdf_output: payload.pdfOutput,
      engine: payload.engine,
    }),
  }));
}

export async function generateSelfInvoiceUpload(payload: {
  file: File;
  expectedSha256: string;
  mergeRepeatedRows: boolean;
  pdfOutput: "separate" | "merged" | "both";
  engine: "reportlab" | "excel";
}): Promise<SelfInvoiceGeneration> {
  const form = new FormData();
  form.append("file", payload.file, payload.file.name);
  form.append("expected_sha256", payload.expectedSha256);
  form.append("merge_repeated_rows", String(payload.mergeRepeatedRows));
  form.append("pdf_output", payload.pdfOutput);
  form.append("engine", payload.engine);
  return mapGeneration(await requestFormData<ApiGeneration>("/api/utilities/self-invoices/generate-upload", form, {
    method: "POST",
  }));
}

function mapPreflight(response: ApiPreflight): SelfInvoicePreflight {
  return {
    sourceSha256: response.source_sha256,
    totalRows: response.total_rows,
    validRows: response.valid_rows,
    warningRows: response.warning_rows,
    errorRows: response.error_rows,
    repeatedInvoiceGroups: response.repeated_invoice_groups.map((group) => ({
      invoiceNumber: group.invoice_number,
      rowNumbers: group.row_numbers,
    })),
    serialIssues: response.serial_issues.map((issue) => ({
      issueType: issue.issue_type,
      invoiceNumber: issue.invoice_number,
      sourcePosition: issue.source_position,
      message: issue.message,
    })),
    issueRows: response.issue_rows.map((row) => ({
      rowNumber: row.row_number,
      invoiceNumber: row.invoice_number,
      errors: row.errors,
      warnings: row.warnings,
    })),
    warnings: response.warnings,
    blockingReasons: response.blocking_reasons,
  };
}

function mapGeneration(response: ApiGeneration): SelfInvoiceGeneration {
  return {
    generated: response.generated,
    skipped: response.skipped,
    runDir: response.run_dir,
    processedWorkbookPath: response.processed_workbook_path,
    outputPaths: response.output_paths,
    warnings: response.warnings,
    activityId: response.activity_id,
    openTarget: response.open_target,
    message: response.message,
    results: response.results.map((result) => ({
      rowNumbers: result.row_numbers,
      invoiceNumber: result.invoice_number,
      status: result.status,
      pdfPath: result.pdf_path,
      error: result.error,
    })),
  };
}
