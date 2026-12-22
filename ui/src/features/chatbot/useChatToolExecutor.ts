import { useCallback } from "react";
import { requestJson } from "../../api/client";
import type { ClientRecord } from "../clients/records";
import { clientLabel } from "./chatbotText";
import type { ChatMessage, ChatPlan } from "./records";
import {
  approveTask,
  cancelTask,
  submitChatToolCall,
  waitForTask,
} from "./toolRuntimeApi";
import { isTaskCompleted } from "../../shared/taskStatus";

const NOTICE_PORTAL_PAGE_IDS = new Set(["notice_dashboard", "notices_intimations"]);
const TOOL_ARTIFACT_KEYS: Record<string, string> = {
  GSTR1_zip: "gstr1_zip",
  GSTR1_pdf: "gstr1_pdf",
  GSTR2A_json: "gstr2a_json",
  GSTR2B_json: "gstr2b_json",
  GSTR2B_excel: "gstr2b_excel",
  GSTR3B_json: "gstr3b_json",
  GSTR3B_pdf: "gstr3b_pdf",
  GSTR3B_sysgen_pdf: "gstr3b_sysgen_pdf",
};

export function buildPeriodTokens(fromMonth: string, toMonth: string): string[] {
  const periods: string[] = [];
  let cursor = new Date(`${fromMonth}-01T00:00:00`);
  const end = new Date(`${toMonth}-01T00:00:00`);
  while (cursor <= end) {
    periods.push(`${String(cursor.getMonth() + 1).padStart(2, "0")}${cursor.getFullYear()}`);
    cursor = new Date(cursor.getFullYear(), cursor.getMonth() + 1, 1);
  }
  return periods;
}

type Args = {
  activeDownloadJobId: string | null;
  append: (role: ChatMessage["role"], text: string) => void;
  dashboardConso: any;
  dashboardLedgers: any;
  downloadPwAvailable: boolean;
  fromMonth: string;
  hasModule: (id: "notices-basic") => boolean;
  noticeModuleMessage: string;
  latestStatusMessage: string;
  ledgersAvailable: boolean;
  navigation: any;
  portal: any;
  postStatus: (category: any, message: string) => void;
  setActiveDownloadJobId: (jobId: string | null) => void;
  setRange: (fromMonth: string, toMonth: string) => void;
  toMonth: string;
  workspace: any;
};

export function useChatToolExecutor(args: Args) {
  return useCallback(async (plan: ChatPlan) => {
    const params = plan.params ?? {};
    const override = typeof params.from_month === "string" && typeof params.to_month === "string"
      ? { fromMonth: params.from_month, toMonth: params.to_month }
      : undefined;
    const effectiveFrom = override?.fromMonth ?? args.fromMonth;
    const effectiveTo = override?.toMonth ?? args.toMonth;
    if (override) args.setRange(override.fromMonth, override.toMonth);

    if (plan.action === "message") return void args.append("assistant", plan.message);
    if (plan.action === "add_client") {
      args.workspace.setClientModalState({ mode: "create" });
      return void args.append("assistant", plan.message);
    }
    if (plan.action === "open_route") {
      const route = String(params.route ?? "");
      if (route === "downloads" && !args.downloadPwAvailable) throw new Error("Portal Downloads module is not installed.");
      if (route === "notices" && !args.hasModule("notices-basic")) throw new Error(args.noticeModuleMessage);
      args.navigation.navigateToRoute(route || "dashboard", "forward");
      return void args.append("assistant", plan.message);
    }
    if (plan.action === "open_reco") {
      const requestedClient = String(params.client_name ?? "");
      const client = requestedClient
        ? args.workspace.clientsResponse?.clients.find((item: ClientRecord) => clientLabel(item) === requestedClient)
        : args.workspace.selectedClient as ClientRecord | null;
      if (!client) throw new Error("Select a client first.");
      const periods = buildPeriodTokens(effectiveFrom, effectiveTo);
      const receipt = await submitChatToolCall({
        toolName: "open_reconciliation_view",
        sourceRequestId: crypto.randomUUID(),
        selectedClientId: client.clientId,
        topbarPeriods: periods,
        arguments: {
          target: { kind: "client", value: client.clientId },
          period: { policy: "topbar_snapshot", periods: [] },
          reconciliation: String(params.reco_kind ?? "") === "sales" ? "sales_gstr1" : "purchase_gstr2b",
        },
      });
      const task = await waitForTask(receipt.task_id, () => undefined);
      if (!isTaskCompleted(task.status)) throw new Error(task.status_message || "Reconciliation could not be opened.");
      if (args.workspace.selectedClient?.clientId !== client.clientId) {
        args.workspace.handleSelectClient(client);
      }
      args.workspace.navigateToReco(String(params.reco_kind ?? ""));
      return void args.append("assistant", plan.message);
    }
    if (plan.action === "select_client") {
      const client = args.workspace.clientsResponse?.clients.find((item: ClientRecord) => clientLabel(item) === String(params.client_name ?? ""));
      if (!client) throw new Error("That client is no longer available.");
      args.workspace.handleSelectClient(client);
      return void args.append("assistant", `Opened ${clientLabel(client)}. The chat will stay here.`);
    }
    if (plan.action === "set_period") return void args.append("assistant", `Period updated to ${effectiveFrom === effectiveTo ? effectiveFrom : `${effectiveFrom} to ${effectiveTo}`}.`);
    if (plan.action === "status") return void args.append("assistant", args.latestStatusMessage || "No active task is reporting progress.");
    if (plan.action === "login") {
      const status = await args.portal.activatePortal();
      return void args.append("assistant", status.message || "Portal login started.");
    }
    if (plan.action === "navigate") {
      const pageId = String(params.page_id ?? "");
      if (NOTICE_PORTAL_PAGE_IDS.has(pageId) && !args.hasModule("notices-basic")) throw new Error(args.noticeModuleMessage);
      const status = await args.portal.ensurePortalReady();
      if (status.state !== "logged_in" || !status.sessionId) throw new Error(status.message || "Portal login is required.");
      const result = await requestJson<{ message: string }>("/api/navigate", { method: "POST", body: JSON.stringify({ session_id: status.sessionId, page_id: pageId }) });
      return void args.append("assistant", result.message || "Navigation complete.");
    }
    if (plan.action === "file_gstr1_nil") {
      if (effectiveFrom !== effectiveTo) throw new Error("Select exactly one return period before filing nil GSTR-1.");
      if (!args.workspace.selectedClient) throw new Error("Select a client first.");
      const status = await args.portal.ensurePortalReady();
      if (status.state !== "logged_in" || !status.sessionId) throw new Error(status.message || "Portal login is required.");
      const [year, month] = effectiveFrom.split("-");
      if (!year || !month) throw new Error("The selected return period is invalid.");
      const result = await requestJson<{ state: string; message: string; evc_ready: boolean }>("/gstr1-nil/prepare", {
        method: "POST",
        body: JSON.stringify({
          session_id: status.sessionId,
          period_token: `${month}${year}`,
          confirm_declaration: true,
          resume_prepared_nil: true,
        }),
      });
      if (result.state === "ready_for_manual_evc" && result.evc_ready) {
        return void args.append("assistant", "Nil GSTR-1 is ready. The declaration and sole signer are selected; click File With EVC manually.");
      }
      if (result.state === "signatory_selection_required") {
        return void args.append("assistant", "The declaration is checked. Select the authorised signatory manually; File With EVC was not clicked.");
      }
      throw new Error(result.message || "Nil GSTR-1 could not be prepared safely.");
    }
    if (plan.action === "stop") {
      if (!args.activeDownloadJobId) return void args.append("assistant", "There is no chatbot download to stop.");
      await cancelTask(args.activeDownloadJobId);
      args.setActiveDownloadJobId(null);
      return void args.append("assistant", "The download was stopped.");
    }

    const requested = String(params.client_name ?? "");
    const requestedSegment = String(params.segment ?? "");
    const client = requested ? args.workspace.clientsResponse?.clients.find((item: ClientRecord) => clientLabel(item) === requested) : args.workspace.selectedClient;
    if (!client && !requestedSegment) throw new Error("Select a client first.");
    if (plan.action === "download" || plan.action === "download_and_conso") {
      if (!args.downloadPwAvailable) throw new Error("Portal Downloads module is not installed.");
      const requestedFormats = Array.isArray(params.formats) ? params.formats.map(String) : [];
      const toolArtifacts = requestedFormats.map((key) => TOOL_ARTIFACT_KEYS[key]).filter(Boolean);
      const useTasktime = !Boolean(params.all_data) && toolArtifacts.length > 0 && toolArtifacts.length === requestedFormats.length;
      if (useTasktime) {
        const periods = buildPeriodTokens(effectiveFrom, effectiveTo);
        let receipt = await submitChatToolCall({
          toolName: "fetch_returns",
          sourceRequestId: crypto.randomUUID(),
          selectedClientId: client?.clientId,
          topbarPeriods: periods,
          arguments: {
            target: requestedSegment
              ? { kind: "segment", value: requestedSegment }
              : { kind: "client", value: client?.clientId ?? "" },
            period: override
              ? { policy: "explicit", periods }
              : { policy: "topbar_snapshot", periods: [] },
            artifacts: toolArtifacts,
            overwrite_policy: "skip_existing",
          },
        });
        if (receipt.approval_status === "pending") {
          receipt = await approveTask(receipt.task_id);
        }
        args.setActiveDownloadJobId(receipt.task_id);
        const run = await waitForTask(receipt.task_id, (message) => args.postStatus("DOWNLOAD_PROGRESS", message));
        args.setActiveDownloadJobId(null);
        if (!isTaskCompleted(run.status)) throw new Error(run.status_message || "Download failed.");
        args.append("assistant", run.status_message || "Download complete.");
      } else {
        if (!client) throw new Error("Client-list downloads require a Tool Runtime-supported format.");
        const { runChatDownloads } = await import("./downloadExecutor");
        const result = await runChatDownloads({ client, fromMonth: effectiveFrom, toMonth: effectiveTo, formats: requestedFormats, allData: Boolean(params.all_data), onConnected: args.workspace.handleDownloadsConnected, onJobChange: args.setActiveDownloadJobId, onProgress: (message) => args.postStatus("DOWNLOAD_PROGRESS", message) });
        args.append("assistant", result);
      }
      if (plan.action === "download") return;
    }
    if (plan.action === "conso" || plan.action === "download_and_conso") {
      const consoType = String(params.conso_type ?? "") as "gstr1" | "gstr2b" | "gstr3b";
      const result = await args.dashboardConso.launchConso(consoType, true, { fromMonth: effectiveFrom, toMonth: effectiveTo });
      if (result.status === "error" || result.status === "awaiting_input") throw new Error(result.errors?.[0] || result.lastMessage || "Conso could not complete.");
      return void args.append("assistant", result.lastMessage || `${consoType.toUpperCase()} Conso complete.`);
    }
    if (plan.action === "ledger") {
      if (!args.ledgersAvailable) throw new Error("Ledgers module is not installed.");
      await args.dashboardLedgers.launchLedgerExport(String(params.ledger_kind ?? ""), { fromMonth: effectiveFrom, toMonth: effectiveTo });
      args.append("assistant", `${String(params.ledger_kind ?? "")} export started.`);
    }
  }, [args]);
}
