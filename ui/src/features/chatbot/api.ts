import { requestJson } from "../../api/client";
import type {
  AssistantMode,
  ChatApprovalMode,
  ChatPlan,
  ChatRouteResponse,
  ConversationSnapshot,
  ConversationTurnResponse,
  RouterOption,
} from "./records";
import type { Task } from "./toolRuntimeApi";

type ChatPlanApiResponse = {
  action: string;
  message: string;
  params: Record<string, unknown>;
  approval_required: boolean;
};

export async function parseChatMessage(payload: {
  message: string;
  clientNames: string[];
  selectedClient: string;
  approvalMode: ChatApprovalMode;
  pendingPlan?: ChatPlan | null;
  lastPlan?: ChatPlan | null;
}): Promise<ChatPlan> {
  const response = await requestJson<ChatPlanApiResponse>("/api/chatbot/parse", {
    method: "POST",
    body: JSON.stringify({
      message: payload.message,
      client_names: payload.clientNames,
      selected_client: payload.selectedClient,
      approval_mode: payload.approvalMode,
      pending_action: payload.pendingPlan?.action ?? "",
      pending_params: payload.pendingPlan?.params ?? {},
      last_action: payload.lastPlan?.action ?? "",
      last_params: payload.lastPlan?.params ?? {},
    }),
  });
  return {
    action: response.action,
    message: response.message,
    params: response.params ?? {},
    approvalRequired: response.approval_required,
  };
}

export async function fetchChatApprovalMode(): Promise<ChatApprovalMode> {
  const response = await requestJson<{ approval_mode: ChatApprovalMode }>("/api/chatbot/approval-mode");
  return response.approval_mode;
}

export async function saveChatApprovalMode(mode: ChatApprovalMode): Promise<ChatApprovalMode> {
  return saveChatApprovalModeCas(mode, await fetchChatApprovalMode());
}

export async function saveChatApprovalModeCas(
  mode: ChatApprovalMode,
  expectedCurrentMode: ChatApprovalMode,
): Promise<ChatApprovalMode> {
  const response = await requestJson<{ approval_mode: ChatApprovalMode }>("/api/chatbot/approval-mode", {
    method: "PUT",
    body: JSON.stringify({
      approval_mode: mode,
      expected_current_mode: expectedCurrentMode,
      confirm_auto: mode === "auto",
    }),
  });
  return response.approval_mode;
}

export async function fetchRouterOptions(): Promise<{
  assistantMode: AssistantMode;
  options: RouterOption[];
}> {
  const response = await requestJson<{
    assistant_mode: AssistantMode;
    options: RouterOption[];
  }>("/api/chatbot/router-options");
  return {
    assistantMode: response.assistant_mode,
    options: response.options,
  };
}

export async function saveAssistantMode(mode: AssistantMode): Promise<AssistantMode> {
  const response = await requestJson<{ assistant_mode: AssistantMode }>(
    "/api/chatbot/assistant-mode",
    {
      method: "PUT",
      body: JSON.stringify({ assistant_mode: mode }),
    },
  );
  return response.assistant_mode;
}

export async function routeChatMessage(payload: {
  message: string;
  assistantMode: AssistantMode;
  approvalMode: ChatApprovalMode;
  sourceRequestId: string;
  selectedClientId: string;
  topbarPeriods: string[];
  pendingPlan?: ChatPlan | null;
  lastPlan?: ChatPlan | null;
  signal?: AbortSignal;
}): Promise<ChatRouteResponse> {
  return await requestJson<ChatRouteResponse>("/api/chatbot/route", {
    method: "POST",
    signal: payload.signal,
    body: JSON.stringify({
      message: payload.message,
      assistant_mode: payload.assistantMode,
      approval_mode: payload.approvalMode,
      selected_client_id: payload.selectedClientId,
      topbar_periods: payload.topbarPeriods,
      source_request_id: payload.sourceRequestId,
      pending_action: payload.pendingPlan?.action ?? "",
      pending_params: payload.pendingPlan?.params ?? {},
      last_action: payload.lastPlan?.action ?? "",
      last_params: payload.lastPlan?.params ?? {},
    }),
  });
}

export async function fetchAssistantTurn(turnId: string): Promise<{ task: Task }> {
  return await requestJson(`/api/chatbot/turns/${encodeURIComponent(turnId)}`);
}

export async function createConversation(payload: {
  panelInstanceId: string;
  generation: number;
  assistantMode: AssistantMode;
  approvalMode: ChatApprovalMode;
  selectedClientId: string;
  topbarPeriods: string[];
}): Promise<ConversationSnapshot> {
  return await requestJson("/api/chatbot/conversations", {
    method: "POST",
    body: JSON.stringify({
      panel_instance_id: payload.panelInstanceId,
      generation: payload.generation,
      assistant_mode: payload.assistantMode,
      approval_mode: payload.approvalMode,
      selected_client_id: payload.selectedClientId,
      topbar_periods: payload.topbarPeriods,
    }),
  });
}

export async function deleteConversation(conversationId: string, generation: number): Promise<void> {
  await requestJson<void>(
    `/api/chatbot/conversations/${encodeURIComponent(conversationId)}?generation=${generation}`,
    { method: "DELETE" },
  );
}

export async function sendConversationTurn(payload: {
  conversationId: string;
  kind: "message" | "clarification_response" | "confirmation_response";
  interactionId: string;
  turnId: string;
  parentTurnId?: string;
  pendingResponseId?: string;
  expectedContextRevision: number;
  message?: string;
  selectedChoiceId?: string;
  confirmed?: boolean;
  assistantMode: AssistantMode;
  approvalMode: ChatApprovalMode;
  workspaceClientId: string;
  topbarPeriods: string[];
  signal?: AbortSignal;
}): Promise<ConversationTurnResponse> {
  return await requestJson(
    `/api/chatbot/conversations/${encodeURIComponent(payload.conversationId)}/turns`,
    {
      method: "POST",
      signal: payload.signal,
      body: JSON.stringify({
        kind: payload.kind,
        interaction_id: payload.interactionId,
        turn_id: payload.turnId,
        parent_turn_id: payload.parentTurnId ?? "",
        pending_response_id: payload.pendingResponseId ?? "",
        expected_context_revision: payload.expectedContextRevision,
        message: payload.message ?? "",
        selected_choice_id: payload.selectedChoiceId ?? "",
        confirmed: payload.confirmed,
        assistant_mode: payload.assistantMode,
        approval_mode: payload.approvalMode,
        workspace_client_id: payload.workspaceClientId,
        topbar_periods: payload.topbarPeriods,
      }),
    },
  );
}
