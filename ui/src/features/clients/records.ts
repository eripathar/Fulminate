export type PortalType = "GST" | "IT" | "TDS";

export type ClientLoginRecord = {
  loginId: string;
  portalType: PortalType;
  username: string;
  identifierType: "GSTIN" | "PAN" | "TAN";
  identifierValue: string;
  status: "active" | "disabled";
  hasPassword: boolean;
  recordVersion: number;
  passwordUpdatedAt: string;
  lastSuccessfulLoginAt: string | null;
};

export type ClientRecord = {
  clientId: string;
  recordVersion: number;
  username: string;
  gstUsername: string;
  gstin: string;
  name: string;
  mobile: string;
  email: string;
  displayName: string;
  hasPassword: boolean;
  itLogin: string;
  hasIncomeTaxCredentials: boolean;
  itTdsLogin: string;
  hasTdsCredentials: boolean;
  gstinFolder: string;
  availableFys: string[];
  clientPhotoDataUrl?: string;
  segments: string[];
  logins: ClientLoginRecord[];
};

export type ClientsResponse = {
  clients: ClientRecord[];
  defaultDownloadDir: string;
};

export type ClientSaveRequest = {
  username: string;
  password: string;
  gstin: string;
  name: string;
  itLogin: string;
  itPassword: string;
  itTdsLogin: string;
  itTdsPassword: string;
  segments: string[];
};

export type SegmentCatalogItem = {
  segmentId: string;
  displayName: string;
  memberCount: number;
};

export type ClientUpdateRequest = Omit<ClientSaveRequest, "password" | "itPassword" | "itTdsPassword"> & {
  password?: string;
  itPassword?: string;
  itTdsPassword?: string;
};

export type ClientSaveResponse = {
  saved: boolean;
  client: ClientRecord;
};

export type ClientProfileContact = {
  name?: string | null;
  designation?: string | null;
  role?: string | null;
  mobile?: string | null;
  email?: string | null;
  address?: string | null;
};

export type ClientProfileSnapshot = {
  collectedAtUtc?: string | null;
  identity: {
    gstin?: string | null; legalName?: string | null; tradeName?: string | null; taxpayerType?: string | null;
    constitutionOfBusiness?: string | null; registrationDate?: string | null; status?: string | null;
  };
  jurisdiction: { centre?: string | null; state?: string | null };
  contacts: { promotersPartners: ClientProfileContact[]; authorizedSignatories: ClientProfileContact[] };
  placesOfBusiness: { declared: ClientProfilePlace[]; geocoded: ClientProfilePlace[] };
};

export type ClientProfilePlace = { type?: string | null; nature?: string | null; address?: string | null };
export type ClientProfileResponse = { profile: ClientProfileSnapshot | null; history: ClientProfileSnapshot[]; contactPhotos: Record<string, string> };

export type SessionCreateResponse = { sessionId: string; status: string };
export type SessionCreateRequest = {
  username: string; password: string; downloadDir: string; clientId?: string; gstin?: string; gstinFolder?: string;
  browserChoice?: "pw" | "chrome" | "edge"; useSystemEdge?: boolean;
};
export type SessionCreateFromClientRequest = Omit<SessionCreateRequest, "password">;

export type PortalStatus = {
  state: "logged_in" | "logged_out" | "browser_closed";
  sessionId: string;
  clientId?: string;
  browserRunning: boolean;
  loggedIn: boolean;
  message: string;
  workflowState: string;
  workflowMessage: string;
};

export type PortalLoginWorkflow = { sessionId: string; workflowState: string; message: string };
export type PortalCdpImportOptions = { closeBrowser?: boolean };
export type PortalProfileRequirement = { sessionId: string; requirement: "ready" | "missing" | "incomplete"; message: string };
export type PortalProfileSyncStatus = { sessionId: string; state: string; message: string; warning: string; error: string };

export type SelectedClient = ClientRecord & {
  sessionId: string | null;
  connectionLabel: string;
};

export type NewClientFormValues = ClientSaveRequest;
export type EditClientFormValues = ClientSaveRequest;

export type LoginJob = {
  jobId: string;
  clientId: string;
  loginId: string;
  state: "queued" | "running" | "retrying" | "needs_user_action" | "completed" | "failed" | "cancelled";
  progressCode: string;
  progressMessage: string;
  completionReason: string;
};
