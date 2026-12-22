import type { SearchTpRecoveryAudit } from "./api";

export type SearchTpOptions = {
  withLogin: boolean;
  showBrowser: boolean;
  keepBrowserOpen: boolean;
  saveScreenshots: boolean;
  checkFilingStatus: boolean;
  filingFyLimit: number | null;
};

export type AcceptedRecovery = {
  gstin: string;
  audit: SearchTpRecoveryAudit;
};
