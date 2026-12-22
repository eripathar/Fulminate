import type { PublicApprovalStatus, PublicTaskStatus } from "../../shared/taskStatus";

export type ChatApprovalMode = "ask" | "smart" | "auto";
export type AssistantMode = "custom" | "function_gemma" | "gemma4_e2b" | "chat_llm";
export type RouterOptionState = "checking" | "available" | "unavailable" | "not_installed" | "needs_tuning";

export type RouterOption = {
  mode: AssistantMode;
  label: string;
  state: RouterOptionState;
  enabled: boolean;
};

export type ChatRole = "assistant" | "user" | "system";

export type ChatMessage = {
  id: string;
  role: ChatRole;
  text: string;
};

export type ChatPlan = {
  action: string;
  message: string;
  params: Record<string, unknown>;
  approvalRequired: boolean;
};

export type PendingToolReview = {
  client_display_name: string;
  periods: string[];
  artifact: string;
  requested_router: AssistantMode;
  router_used: AssistantMode;
  fallback_used: boolean;
  fallback_reason: string;
  approval_mode: ChatApprovalMode;
  model_profile: AssistantMode;
};

export type ChatRouteResponse =
  | {
      kind: "legacy_plan";
      action: string;
      message: string;
      params: Record<string, unknown>;
      approval_required: boolean;
    }
  | {
      kind: "pending_task";
      task_id: string;
      status: PublicTaskStatus;
      message: string;
      approval_status: "pending";
      review: PendingToolReview;
    }
  | {
      kind: "task";
      task_id: string;
      status: PublicTaskStatus;
      message: string;
      approval_status: PublicApprovalStatus;
      review: PendingToolReview;
    };

export type ConversationSnapshot = {
  conversation_id: string;
  generation: number;
  context_revision: number;
  client_id: string;
};

export type ConversationChoice = {
  choice_id: string;
  label: string;
};

export type ConversationEvent =
  | { type: "assistant_message"; message: string }
  | { type: "model_error"; code: string; message: string; retryable: boolean }
  | {
      type: "context_patch";
      origin: string;
      context_revision: number;
      client_id: string;
      client_display_name: string;
    }
  | {
      type: "clarification_required";
      pending_response_id: string;
      message: string;
      choices: ConversationChoice[];
    }
  | {
      type: "confirmation_required";
      pending_response_id: string;
      message: string;
    }
  | {
      type: "legacy_plan";
      action: string;
      message: string;
      params: Record<string, unknown>;
      approval_required: boolean;
    }
  | {
      type: "pending_task";
      kind: "pending_task";
      task_id: string;
      status: PublicTaskStatus;
      message: string;
      approval_status: "pending";
      review: PendingToolReview;
    }
  | {
      type: "task";
      kind: "task";
      task_id: string;
      status: PublicTaskStatus;
      message: string;
      approval_status: PublicApprovalStatus;
      review: PendingToolReview;
    };

export type ConversationTurnResponse = ConversationSnapshot & {
  interaction_id: string;
  turn_id: string;
  events: ConversationEvent[];
};
