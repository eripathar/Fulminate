export const MODULE_IDS = [
  "download-pw",
  "download-api",
  "ledgers",
  "notices-basic",
  "notices-detailed",
  "notices-ai",
  "local-ai",
  "mcp-server"
] as const;

export type ModuleId = (typeof MODULE_IDS)[number];
export type ModuleState = "available" | "not_installed" | "dependency_missing" | "broken" | "incompatible";

export type ModuleRecord = {
  id: ModuleId;
  display_name: string;
  version: string;
  min_registry_version: number;
  state: ModuleState;
  available: boolean;
  requires: string[];
  message: string;
};

export type ModuleRegistryResponse = {
  schema_version: number;
  registry_version: number;
  modules: ModuleRecord[];
};

export type ModuleRegistryValue = {
  records: ReadonlyMap<ModuleId, ModuleRecord>;
  hasModule: (moduleId: ModuleId) => boolean;
  loaded: boolean;
};

export const KNOWN_MODULE_IDS = new Set<string>(MODULE_IDS);
