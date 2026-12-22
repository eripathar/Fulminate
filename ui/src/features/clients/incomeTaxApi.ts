import { requestJson } from "../../api/client";
import { fetchGlobalSettings } from "../../app/settings/api";

export type IncomeTaxCredentialKind = "income_tax" | "tds";

export type IncomeTaxLoginResult = {
  loginId: string;
  state: "logged_in" | "confirmation_required" | "manual_action_required" | "missing_credentials" | "wrong_password" | "error";
  message: string;
};

export type IncomeTaxBasicDataItem = "26as" | "ais_tis" | "prefill";

export type IncomeTaxDownloadedFile = {
  kind: string;
  filename: string;
  path: string;
};

export type IncomeTaxBasicDataResult = {
  loginId: string;
  state: "completed" | "partial" | "manual_action_required" | "running" | "error";
  message: string;
  files: IncomeTaxDownloadedFile[];
};

export type IncomeTaxBasicDataJobResult = {
  loginId: string;
  jobId: string;
  activityId: string;
  state: "queued" | "running" | "action_required" | "succeeded" | "failed" | "cancelled" | "manual_action_required" | "error";
  message: string;
};

export type IncomeTaxSessionStatusResult = {
  loginId: string;
  state: "logged_in" | "confirmation_required" | "manual_action_required" | "browser_closed" | "client_changed" | "error";
  browserOpen: boolean;
  message: string;
};

type IncomeTaxLoginApiResponse = {
  login_id: string;
  state: IncomeTaxLoginResult["state"];
  message: string;
};

type IncomeTaxBasicDataApiResponse = {
  login_id: string;
  state: IncomeTaxBasicDataResult["state"];
  message: string;
  files: IncomeTaxDownloadedFile[];
};

type IncomeTaxBasicDataJobApiResponse = {
  login_id: string;
  job_id: string;
  activity_id: string;
  state: IncomeTaxBasicDataJobResult["state"];
  message: string;
};

type IncomeTaxSessionStatusApiResponse = {
  login_id: string;
  state: IncomeTaxSessionStatusResult["state"];
  browser_open: boolean;
  message: string;
};

function mapResult(response: IncomeTaxLoginApiResponse): IncomeTaxLoginResult {
  return {
    loginId: response.login_id,
    state: response.state,
    message: response.message,
  };
}

export async function startIncomeTaxLogin(
  credentialLoginId: string,
  clientUsername: string,
  credentialKind: IncomeTaxCredentialKind,
): Promise<IncomeTaxLoginResult> {
  const settings = await fetchGlobalSettings();
  const response = await requestJson<IncomeTaxLoginApiResponse>("/income-tax/login", {
    method: "POST",
    body: JSON.stringify({
      login_id: credentialLoginId,
      client_username: clientUsername,
      credential_kind: credentialKind,
      browser_choice: settings.browserChoice,
      use_system_edge: settings.useSystemEdge,
    }),
  });
  return mapResult(response);
}

export async function continueIncomeTaxLogin(loginId: string): Promise<IncomeTaxLoginResult> {
  const response = await requestJson<IncomeTaxLoginApiResponse>("/income-tax/login/continue", {
    method: "POST",
    body: JSON.stringify({ login_id: loginId }),
  });
  return mapResult(response);
}

export async function cancelIncomeTaxLogin(loginId: string): Promise<void> {
  await requestJson("/income-tax/login/cancel", {
    method: "POST",
    body: JSON.stringify({ login_id: loginId }),
  });
}

export async function getIncomeTaxLoginStatus(
  loginId: string,
  credentialLoginId: string,
  clientUsername: string,
  credentialKind: IncomeTaxCredentialKind,
): Promise<IncomeTaxSessionStatusResult> {
  const response = await requestJson<IncomeTaxSessionStatusApiResponse>("/income-tax/login/status", {
    method: "POST",
    body: JSON.stringify({
      login_id: loginId,
      credential_login_id: credentialLoginId,
      client_username: clientUsername,
      credential_kind: credentialKind,
    }),
  });
  return {
    loginId: response.login_id,
    state: response.state,
    browserOpen: response.browser_open,
    message: response.message,
  };
}

export async function downloadIncomeTaxBasicData(
  loginId: string,
  assessmentYear: string,
  items: IncomeTaxBasicDataItem[],
): Promise<IncomeTaxBasicDataResult> {
  const response = await requestJson<IncomeTaxBasicDataApiResponse>("/income-tax/basic-data/download", {
    method: "POST",
    body: JSON.stringify({
      login_id: loginId,
      assessment_year: assessmentYear,
      items,
    }),
  });
  return {
    loginId: response.login_id,
    state: response.state,
    message: response.message,
    files: response.files ?? [],
  };
}

export async function startIncomeTaxBasicDataJob(
  loginId: string,
  assessmentYear: string,
  items: IncomeTaxBasicDataItem[],
): Promise<IncomeTaxBasicDataJobResult> {
  const response = await requestJson<IncomeTaxBasicDataJobApiResponse>("/income-tax/basic-data/start", {
    method: "POST",
    body: JSON.stringify({
      login_id: loginId,
      assessment_year: assessmentYear,
      items,
    }),
  });
  return {
    loginId: response.login_id,
    jobId: response.job_id,
    activityId: response.activity_id,
    state: response.state,
    message: response.message,
  };
}
