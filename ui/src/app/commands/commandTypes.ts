import type { LedgerKind } from "../../features/downloads/records";
import type { RecoKind } from "../../features/reconciliation/records";
import type { ModuleId } from "../modules/records";

export type CommandMode = "actions" | "navigate";
export type CommandGroup = "Returns" | "Conso" | "Reco" | "Ledgers" | "Extras" | "Portal Navigation";
export type CommandMatchKind = "exact" | "prefix" | "token" | "contains";
export type ConsoCommandKey = "gstr1" | "gstr2b" | "gstr3b";

type BaseCommand = {
  id: string;
  label: string;
  aliases: string[];
  group: CommandGroup;
  requiredModule?: ModuleId;
};

export type ActionCommand =
  | (BaseCommand & { mode: "actions"; action: "file_gstr1_nil" })
  | (BaseCommand & { mode: "actions"; action: "file_gstr3b_nil" })
  | (BaseCommand & { mode: "actions"; action: "conso"; consoKey: ConsoCommandKey })
  | (BaseCommand & { mode: "actions"; action: "reco"; recoKind: RecoKind })
  | (BaseCommand & { mode: "actions"; action: "refund" })
  | (BaseCommand & { mode: "actions"; action: "unavailable"; message: string })
  | (BaseCommand & { mode: "actions"; action: "ledger"; ledgerKind: LedgerKind });

export type NavigationCommand = BaseCommand & {
  mode: "navigate";
  action: "portal";
  pageId: string;
};

export type WorkspaceCommand = ActionCommand | NavigationCommand;

export type RankedCommand = {
  command: WorkspaceCommand;
  matchKind: CommandMatchKind;
  score: number;
};
