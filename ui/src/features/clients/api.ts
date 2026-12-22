import { ApiError, requestBlob, requestFormData, requestJson } from "../../api/client";
import type {
  ClientLoginRecord,
  ClientProfileSnapshot,
  ClientRecord,
  ClientProfileResponse,
  ClientSaveRequest,
  ClientSaveResponse,
  ClientUpdateRequest,
  ClientsResponse,
  EditClientFormValues,
  LoginJob,
  PortalType,
  SegmentCatalogItem,
} from "./records";
import { mapClientProfileSnapshot } from "./clientProfilePresentation";

export * from "./portalApi";

type LoginApiItem = {
  login_id: string; portal_type: PortalType; username: string; identifier_type: "GSTIN" | "PAN" | "TAN";
  identifier_value: string; status: "active" | "disabled"; has_password: boolean; record_version: number;
  password_updated_at: string; last_successful_login_at: string | null;
};

type ClientApiItem = {
  client_id: string; record_version: number; username: string; GST_username: string; gstin: string; name: string;
  mobile: string; email: string; display_name: string; has_password: boolean; it_login: string;
  has_income_tax_credentials: boolean; it_tds_login: string; has_tds_credentials: boolean; gstin_folder: string;
  available_fys: string[]; client_photo_data_url: string; segments: string[]; logins: LoginApiItem[];
};

function duplicateConfirmation(error: unknown, accepted?: Partial<Record<PortalType, string>>): { key: PortalType; token: string } | null {
  if (!(error instanceof ApiError) || error.status !== 409 || !error.detail || typeof error.detail !== "object") return null;
  const detail = error.detail as { code?: unknown; confirmation_key?: unknown; confirmation_token?: unknown; warnings?: unknown };
  if (detail.code !== "DUPLICATE_CONFIRMATION_REQUIRED") return null;
  const key = detail.confirmation_key;
  const token = detail.confirmation_token;
  if ((key !== "GST" && key !== "IT" && key !== "TDS") || typeof token !== "string" || !token.trim() || accepted?.[key]) return null;
  const warningText = Array.isArray(detail.warnings) ? detail.warnings.join(" and ").toLowerCase().replace(/_/g, " ") : "duplicate identifiers";
  return window.confirm(`This client has ${warningText}. Save it anyway?`) ? { key, token } : null;
}

function mapLogin(login: LoginApiItem): ClientLoginRecord {
  return {
    loginId: login.login_id,
    portalType: login.portal_type,
    username: login.username,
    identifierType: login.identifier_type,
    identifierValue: login.identifier_value,
    status: login.status,
    hasPassword: login.has_password,
    recordVersion: login.record_version,
    passwordUpdatedAt: login.password_updated_at,
    lastSuccessfulLoginAt: login.last_successful_login_at,
  };
}

function mapClient(client: ClientApiItem): ClientRecord {
  return {
    clientId: client.client_id,
    recordVersion: client.record_version,
    username: client.username,
    gstUsername: client.GST_username ?? "",
    gstin: client.gstin,
    name: client.name,
    mobile: client.mobile ?? "",
    email: client.email ?? "",
    displayName: client.display_name,
    hasPassword: client.has_password,
    itLogin: client.it_login ?? "",
    hasIncomeTaxCredentials: Boolean(client.has_income_tax_credentials),
    itTdsLogin: client.it_tds_login ?? "",
    hasTdsCredentials: Boolean(client.has_tds_credentials),
    gstinFolder: client.gstin_folder,
    availableFys: client.available_fys,
    clientPhotoDataUrl: client.client_photo_data_url || undefined,
    segments: client.segments ?? [],
    logins: (client.logins ?? []).map(mapLogin),
  };
}

export async function fetchClients(): Promise<ClientsResponse> {
  const response = await requestJson<{ clients: ClientApiItem[]; default_download_dir: string }>("/clients");
  return { clients: response.clients.map(mapClient), defaultDownloadDir: response.default_download_dir };
}

export async function fetchClientProfile(clientId: string): Promise<ClientProfileResponse> {
  const response = await requestJson<{
    profile: Parameters<typeof mapClientProfileSnapshot>[0]; history: Parameters<typeof mapClientProfileSnapshot>[0][]; contact_photos?: Record<string, string>;
  }>(`/clients/${encodeURIComponent(clientId)}/profile`);
  return {
    profile: mapClientProfileSnapshot(response.profile),
    history: response.history.map(mapClientProfileSnapshot)
      .filter((snapshot): snapshot is ClientProfileSnapshot => snapshot !== null)
      .sort((left, right) => String(right.collectedAtUtc ?? "").localeCompare(String(left.collectedAtUtc ?? ""))),
    contactPhotos: response.contact_photos ?? {},
  };
}

export async function saveClient(payload: ClientSaveRequest): Promise<ClientSaveResponse> {
  const duplicateConfirmations: Partial<Record<PortalType, string>> = {};
  const body = {
      client_id: `cl_${crypto.randomUUID().replace(/-/g, "")}`,
      GST_username: payload.username,
      GST_password: payload.password,
      gstin: payload.gstin,
      name: payload.name,
      it_login: payload.itLogin,
      it_password: payload.itPassword,
      it_tds_login: payload.itTdsLogin,
      it_tds_password: payload.itTdsPassword,
      segments: payload.segments,
  };
  while (true) {
    try {
      const response = await requestJson<{ saved: boolean; client: ClientApiItem }>("/clients", {
        method: "POST", body: JSON.stringify({ ...body, duplicate_confirmations: duplicateConfirmations }),
      });
      return { saved: response.saved, client: mapClient(response.client) };
    } catch (error) {
      const confirmation = duplicateConfirmation(error, duplicateConfirmations);
      if (!confirmation) throw error;
      duplicateConfirmations[confirmation.key] = confirmation.token;
    }
  }
}

export async function updateClient(client: ClientRecord, payload: ClientUpdateRequest): Promise<ClientSaveResponse> {
  const values: Record<PortalType, { username: string; identifier: string; password: string }> = {
    GST: { username: payload.username, identifier: payload.gstin, password: payload.password ?? "" },
    IT: { username: payload.itLogin, identifier: payload.itLogin, password: payload.itPassword ?? "" },
    TDS: { username: payload.itTdsLogin, identifier: payload.itTdsLogin, password: payload.itTdsPassword ?? "" },
  };
  const existingPortals = new Set(client.logins.map((login) => login.portalType));
  const newPortals = (["GST", "IT", "TDS"] as PortalType[]).filter((portal) => !existingPortals.has(portal) && values[portal].username);
  const missingPassword = newPortals.find((portal) => !values[portal].password);
  if (missingPassword) throw new Error(`Enter the ${missingPassword} password before adding this portal login.`);

  const metadata = await requestJson<{ saved: boolean; client: ClientApiItem }>(`/clients/${encodeURIComponent(client.clientId)}`, {
    method: "PATCH",
    body: JSON.stringify({ name: payload.name, segments: payload.segments, expected_record_version: client.recordVersion }),
  });
  for (const login of client.logins) {
    const next = values[login.portalType];
    const body = {
        expected_record_version: login.recordVersion,
        username: next.username,
        identifier_value: next.identifier,
        ...(next.password ? { password: next.password } : {}),
    };
    try {
      await requestJson(`/client-logins/${encodeURIComponent(login.loginId)}`, {
        method: "PATCH", body: JSON.stringify(body),
      });
    } catch (error) {
      const confirmation = duplicateConfirmation(error);
      if (!confirmation) throw error;
      await requestJson(`/client-logins/${encodeURIComponent(login.loginId)}`, {
        method: "PATCH", body: JSON.stringify({ ...body, confirmation_token: confirmation.token }),
      });
    }
  }
  for (const portalType of newPortals) {
    const next = values[portalType];
    const body = { portal_type: portalType, username: next.username, password: next.password, identifier_value: next.identifier };
    try {
      await requestJson(`/clients/${encodeURIComponent(client.clientId)}/logins`, {
        method: "POST", body: JSON.stringify(body),
      });
    } catch (error) {
      const confirmation = duplicateConfirmation(error);
      if (!confirmation) throw error;
      await requestJson(`/clients/${encodeURIComponent(client.clientId)}/logins`, {
        method: "POST", body: JSON.stringify({ ...body, confirmation_token: confirmation.token }),
      });
    }
  }
  const refreshed = await requestJson<{ client: ClientApiItem }>(`/clients/${encodeURIComponent(client.clientId)}`);
  return { saved: metadata.saved, client: mapClient(refreshed.client) };
}

export async function revealClientPasswords(client: ClientRecord): Promise<EditClientFormValues> {
  const passwords = await Promise.all(client.logins.map(async (login) => {
    const response = await requestJson<{ password: string }>(`/client-logins/${encodeURIComponent(login.loginId)}/reveal`, { method: "POST" });
    return [login.portalType, response.password] as const;
  }));
  const revealed = Object.fromEntries(passwords) as Partial<Record<PortalType, string>>;
  return {
    username: client.gstUsername,
    password: revealed.GST ?? "",
    gstin: client.gstin,
    name: client.name,
    itLogin: client.itLogin,
    itPassword: revealed.IT ?? "",
    itTdsLogin: client.itTdsLogin,
    itTdsPassword: revealed.TDS ?? "",
    segments: client.segments,
  };
}

type SegmentCatalogApiItem = { segment_id: string; display_name: string; member_count: number };

function mapSegment(item: SegmentCatalogApiItem): SegmentCatalogItem {
  return { segmentId: item.segment_id, displayName: item.display_name, memberCount: item.member_count };
}

export async function fetchSegmentCatalog(): Promise<SegmentCatalogItem[]> {
  const response = await requestJson<{ segments: SegmentCatalogApiItem[] }>("/segments");
  return response.segments.map(mapSegment);
}

export async function createSegment(displayName: string): Promise<SegmentCatalogItem> {
  const response = await requestJson<{ segment: SegmentCatalogApiItem }>("/segments", {
    method: "POST",
    body: JSON.stringify({ display_name: displayName }),
  });
  return mapSegment(response.segment);
}

export async function deleteSegment(segmentId: string): Promise<void> {
  await requestJson(`/segments/${encodeURIComponent(segmentId)}`, { method: "DELETE" });
}

export async function renameSegment(segment: SegmentCatalogItem, displayName: string): Promise<SegmentCatalogItem> {
  const response = await requestJson<{ segment: SegmentCatalogApiItem }>(`/segments/${encodeURIComponent(segment.segmentId)}`, {
    method: "PATCH",
    body: JSON.stringify({ display_name: displayName }),
  });
  return mapSegment(response.segment);
}

function mapJob(job: any): LoginJob {
  return {
    jobId: String(job.job_id), clientId: String(job.client_id), loginId: String(job.login_id), state: job.state,
    progressCode: String(job.progress_code ?? ""), progressMessage: String(job.progress_message ?? ""),
    completionReason: String(job.completion_reason ?? ""),
  };
}

export async function startLoginJob(loginId: string, initiatorType = "react_ui"): Promise<LoginJob> {
  return mapJob(await requestJson(`/client-logins/${encodeURIComponent(loginId)}/login-jobs`, {
    method: "POST", body: JSON.stringify({ initiator_type: initiatorType }),
  }));
}

export async function getLoginJob(jobId: string): Promise<LoginJob> {
  return mapJob(await requestJson(`/login-jobs/${encodeURIComponent(jobId)}`));
}

export async function continueLoginJob(jobId: string): Promise<LoginJob> {
  return mapJob(await requestJson(`/login-jobs/${encodeURIComponent(jobId)}/continue`, { method: "POST", body: "{}" }));
}

export async function retryLoginJob(jobId: string): Promise<LoginJob> {
  return mapJob(await requestJson(`/login-jobs/${encodeURIComponent(jobId)}/retry`, { method: "POST", body: "{}" }));
}

export async function cancelLoginJob(jobId: string): Promise<LoginJob> {
  return mapJob(await requestJson(`/login-jobs/${encodeURIComponent(jobId)}/cancel`, { method: "POST", body: "{}" }));
}

export type ClientImportRow = {
  row_number: number; action: "create" | "update" | "already_imported"; client_id: string | null;
  portal_types: PortalType[]; segments: string[] | null; warnings: string[]; errors: string[];
  confirmation_token: string | null;
};

export type ClientImportReview = {
  staging_id: string; source_hash: string; filename: string; rows: ClientImportRow[]; errors: string[];
  summary: { create: number; update: number; already_imported: number; warnings: number; valid: number; invalid: number; portal_counts: Record<PortalType, number> };
};

export type ClientImportResult = {
  batch_id: string; created_count: number; updated_count: number; skipped_count: number;
  already_imported_count: number; invalid_rows: number[]; source_hash: string;
};

export async function stageClientWorkbookFile(file: File): Promise<{ stagingId: string; filename: string }> {
  const form = new FormData();
  form.append("file", file);
  const result = await requestFormData<{ staging_id: string; filename: string }>("/client-imports/uploads", form, { method: "POST" });
  return { stagingId: result.staging_id, filename: result.filename };
}

export async function stageClientWorkbookPath(sourcePath: string): Promise<{ stagingId: string; filename: string }> {
  const result = await requestJson<{ staging_id: string; filename: string }>("/client-imports/stage-path", {
    method: "POST", body: JSON.stringify({ source_path: sourcePath }),
  });
  return { stagingId: result.staging_id, filename: result.filename };
}

export const reviewClientWorkbook = (stagingId: string) => requestJson<ClientImportReview>("/client-imports/dry-run", {
  method: "POST", body: JSON.stringify({ staging_id: stagingId }),
});

export const removeStagedClientWorkbook = (stagingId: string) => requestJson<void>(`/client-imports/uploads/${encodeURIComponent(stagingId)}`, { method: "DELETE" });

export async function commitClientWorkbook(review: ClientImportReview, mode: "all" | "valid_rows"): Promise<ClientImportResult> {
  const warned = review.rows.filter((row) => row.warnings.length && !row.errors.length && row.action !== "already_imported");
  if (warned.length && !window.confirm(`Rows ${warned.map((row) => row.row_number).join(", ")} contain duplicate identifiers. Import them anyway?`)) {
    throw new Error("Duplicate confirmation was not accepted.");
  }
  return await requestJson<ClientImportResult>("/client-imports/commit", {
    method: "POST",
    body: JSON.stringify({
      staging_id: review.staging_id, expected_hash: review.source_hash, mode,
      acknowledgements: Object.fromEntries(warned.map((row) => [row.row_number, row.confirmation_token])),
    }),
  });
}

export const createClientTemplate = (destinationPath?: string) => destinationPath
  ? requestJson<{ saved: boolean; filename: string }>("/client-workbooks/template", { method: "POST", body: JSON.stringify({ destination_path: destinationPath }) })
  : requestBlob("/client-workbooks/template", { method: "POST", body: "{}" });

export const createManagedClientTemplate = () => requestJson<{ filename: string; stored_path: string; cleanup_id: string }>(
  "/client-workbooks/template",
  { method: "POST", body: JSON.stringify({ managed: true }) },
);

export const deleteManagedClientTemplate = (cleanupId: string) => requestJson<{ deleted: boolean }>(
  `/client-workbooks/template/managed/${encodeURIComponent(cleanupId)}`,
  { method: "DELETE" },
);

export const exportClientWorkbook = (destinationPath?: string) => destinationPath
  ? requestJson<{ saved: boolean; filename: string; client_count: number }>("/client-workbooks/export", { method: "POST", body: JSON.stringify({ destination_path: destinationPath, include_passwords: true, confirmed: true }) })
  : requestBlob("/client-workbooks/export", { method: "POST", body: JSON.stringify({ include_passwords: true, confirmed: true }) });

export type ClientBackupSummary = { backup_id: string; client_count: number; mode?: "excel" | "folder"; passwords_included?: boolean; clients?: Array<{ client_id: string; name: string; folder_name: string; status: string }> };

export const createClientBackup = (payload: { clientIds: string[]; mode: "excel" | "folder"; includePasswords: boolean; destinationPath?: string }) => {
  const body = { client_ids: payload.clientIds, mode: payload.mode, include_passwords: payload.includePasswords, confirmed: payload.includePasswords, ...(payload.destinationPath ? { destination_path: payload.destinationPath } : {}) };
  return payload.destinationPath
    ? requestJson<{ saved: boolean; filename: string } & ClientBackupSummary>("/client-backups/create", { method: "POST", body: JSON.stringify(body) })
    : requestBlob("/client-backups/create", { method: "POST", body: JSON.stringify(body) });
};

export type ClientBackupSource = { sourcePath?: string; stagingId?: string };
export async function stageClientBackupFile(file: File): Promise<{ stagingId: string; filename: string }> {
  const form = new FormData(); form.append("file", file);
  const result = await requestFormData<{ staging_id: string; filename: string }>("/client-backups/uploads", form, { method: "POST" });
  return { stagingId: result.staging_id, filename: result.filename };
}
export const removeStagedClientBackup = (stagingId: string) => requestJson<void>(`/client-backups/uploads/${encodeURIComponent(stagingId)}`, { method: "DELETE" });
export const inspectClientBackup = (source: ClientBackupSource) => requestJson<ClientBackupSummary>("/client-backups/inspect", { method: "POST", body: JSON.stringify({ source_path: source.sourcePath ?? "", staging_id: source.stagingId ?? "" }) });
export const restoreClientBackup = (source: ClientBackupSource, collisionPolicy: "stop" | "merge" | "overwrite", updateCredentials: boolean) => requestJson<ClientBackupSummary & { restored_folders: number; credential_updates?: number; credential_skipped?: number }>("/client-backups/restore", { method: "POST", body: JSON.stringify({ source_path: source.sourcePath ?? "", staging_id: source.stagingId ?? "", collision_policy: collisionPolicy, update_credentials: updateCredentials }) });

export type ClientBackupJob = { jobId: string; status: "queued" | "running" | "cancelling" | "succeeded" | "cancelled" | "failed"; message: string; completedClients: number; totalClients: number; currentClient: string; error: string };
type ClientBackupJobApi = { job_id: string; status: ClientBackupJob["status"]; message: string; completed_clients: number; total_clients: number; current_client: string; error: string };
const mapClientBackupJob = (job: ClientBackupJobApi): ClientBackupJob => ({ jobId: job.job_id, status: job.status, message: job.message, completedClients: job.completed_clients, totalClients: job.total_clients, currentClient: job.current_client, error: job.error });
export const startClientBackupJob = async (payload: { clientIds: string[]; mode: "excel" | "folder"; includePasswords: boolean; destinationPath?: string }) => mapClientBackupJob(await requestJson<ClientBackupJobApi>("/client-backups/jobs", { method: "POST", body: JSON.stringify({ action: "backup", client_ids: payload.clientIds, mode: payload.mode, include_passwords: payload.includePasswords, confirmed: payload.includePasswords, ...(payload.destinationPath ? { destination_path: payload.destinationPath } : {}) }) }));
export const startClientRestoreJob = async (source: ClientBackupSource, collisionPolicy: "stop" | "merge" | "overwrite", updateCredentials: boolean) => mapClientBackupJob(await requestJson<ClientBackupJobApi>("/client-backups/jobs", { method: "POST", body: JSON.stringify({ action: "restore", source_path: source.sourcePath ?? "", staging_id: source.stagingId ?? "", collision_policy: collisionPolicy, update_credentials: updateCredentials }) }));
export const getClientBackupJob = async (jobId: string) => mapClientBackupJob(await requestJson<ClientBackupJobApi>(`/client-backups/jobs/${encodeURIComponent(jobId)}`));
export const stopClientBackupJob = async (jobId: string) => mapClientBackupJob(await requestJson<ClientBackupJobApi>(`/client-backups/jobs/${encodeURIComponent(jobId)}/stop`, { method: "POST" }));
export const downloadClientBackupJob = (jobId: string) => requestBlob(`/client-backups/jobs/${encodeURIComponent(jobId)}` + "/download");
