import { requestFormData, requestJson } from "../../../api/client";

export type ShareFinding = "books_only" | "two_b_only" | "mismatch";
export type ShareRecipient = "client" | "supplier";
export type ShareSource = { jobId: string } | { file: File };
export type SharePerson = { salutation: string; name: string };

export type ShareSession = {
  token: string;
  fileName: string;
  clientName: string;
  findings: Record<ShareFinding, { count: number; error: string }>;
  clientContact: (SharePerson & { source: string }) | null;
};

export type ShareTable = { headers: string[]; rows: string[][]; totals: string[]; numeric: boolean[] };
export type ShareParagraph = { text: string; bold: boolean };
/** One list inside a combined letter; a cell may hold several lines separated by "
". */
export type ShareSection = { key: ShareFinding; title: string; introduction: string; table: ShareTable; paragraphs: ShareParagraph[] };

/** A single-list letter has `table`; a combined or Mismatches letter has `sections` instead. */
export type ShareDocument = {
  header: string;
  subheader: string;
  greeting: string;
  introduction: string;
  table?: ShareTable;
  sections?: ShareSection[];
  paragraphs: ShareParagraph[];
  branding: string;
};

export type ShareMessage = {
  index: number;
  recipient: string;
  gstin: string;
  supplier: string;
  count: number;
  gstTotal: string;
  body: string;
  html: string;
  document: ShareDocument;
  sections: { finding: ShareFinding; count: number }[];
};

export type ShareRender = { period: string; sourceSheet: string; warnings: string[]; messages: ShareMessage[] };

export type ShareRenderOptions = {
  token: string;
  findings: ShareFinding[];
  recipient: ShareRecipient;
  columns: string[];
  header: boolean;
  includeCompliance: boolean;
  opening: string;
  client: SharePerson;
  overrides: Record<number, SharePerson>;
};

export type FirmDetails = { firmName: string; caPhone: string; caEmail: string };

type RawMessage = Omit<ShareMessage, "gstTotal"> & { gst_total: string };

export async function loadShare(source: ShareSource, gstinFolder: string, baseDir: string): Promise<ShareSession> {
  const form = new FormData();
  form.append("gstin_folder", gstinFolder);
  form.append("base_dir", baseDir);
  if ("jobId" in source) form.append("job_id", source.jobId);
  else form.append("file", source.file);
  const response = await requestFormData<{
    token: string; file_name: string; client_name: string;
    findings: Record<ShareFinding, { count: number; error: string }>;
    client_contact: (SharePerson & { source: string }) | null;
  }>("/api/reco/share/load", form, { method: "POST" });
  return {
    token: response.token,
    fileName: response.file_name,
    clientName: response.client_name,
    findings: response.findings,
    clientContact: response.client_contact,
  };
}

export async function renderShare(options: ShareRenderOptions, signal?: AbortSignal): Promise<ShareRender> {
  const response = await requestJson<{ period: string; source_sheet: string; warnings: string[]; messages: RawMessage[] }>(
    "/api/reco/share/render",
    {
      method: "POST",
      signal,
      body: JSON.stringify({
        token: options.token,
        findings: options.findings,
        recipient: options.recipient,
        columns: options.columns,
        header: options.header,
        include_compliance: options.includeCompliance,
        opening: options.opening,
        salutation: options.client.salutation,
        name: options.client.name,
        overrides: options.overrides,
      }),
    },
  );
  return {
    period: response.period,
    sourceSheet: response.source_sheet,
    warnings: response.warnings,
    messages: response.messages.map(({ gst_total, ...message }) => ({ ...message, gstTotal: gst_total })),
  };
}

export async function getFirmDetails(): Promise<FirmDetails> {
  const response = await requestJson<{ firm_name: string; ca_phone: string; ca_email: string }>("/api/reco/share/firm");
  return { firmName: response.firm_name, caPhone: response.ca_phone, caEmail: response.ca_email };
}

export async function saveFirmDetails(details: FirmDetails): Promise<FirmDetails> {
  const response = await requestJson<{ firm_name: string; ca_phone: string; ca_email: string }>("/api/reco/share/firm", {
    method: "PUT",
    body: JSON.stringify({ firm_name: details.firmName, ca_phone: details.caPhone, ca_email: details.caEmail }),
  });
  return { firmName: response.firm_name, caPhone: response.ca_phone, caEmail: response.ca_email };
}
