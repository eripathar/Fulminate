export type RefundWorkbookRequest = {
  baseDir: string;
  gstinFolder: string;
  gstin: string;
  fy: string;
  periods: string[];
  higherRate: number;
  lowerRate: number;
};

export type RefundWorkbookJobStatus = {
  jobId: string;
  status: "running" | "done" | "error";
  message: string;
  lastMessage: string;
  messages: string[];
  outputPath: string;
  errors: string[];
};
