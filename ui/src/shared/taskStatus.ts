export type PublicTaskStatus =
  | "working"
  | "input_required"
  | "completed"
  | "failed"
  | "cancelled";

export type PublicApprovalStatus =
  | "not_required"
  | "pending"
  | "approved"
  | "rejected";

export type DispatchReceipt = {
  task_id: string;
  status: PublicTaskStatus;
  message: string;
  approval_status: PublicApprovalStatus;
};

export function isTaskInProgress(status: PublicTaskStatus): boolean {
  return status === "working";
}

export function isTaskCompleted(status: PublicTaskStatus): boolean {
  return status === "completed";
}
