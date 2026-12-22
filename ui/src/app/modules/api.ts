import { requestJson } from "../../api/client";
import {
  KNOWN_MODULE_IDS,
  type ModuleId,
  type ModuleRecord,
  type ModuleRegistryResponse,
  type ModuleState,
} from "./records";

const SUPPORTED_SCHEMA_VERSION = 1;
const VALID_STATES = new Set<ModuleState>([
  "available",
  "not_installed",
  "dependency_missing",
  "broken",
  "incompatible",
]);

let registryRequest: Promise<ModuleRegistryResponse> | null = null;

function parseRecord(value: unknown): ModuleRecord | null {
  if (!value || typeof value !== "object") return null;
  const record = value as Record<string, unknown>;
  if (typeof record.id !== "string" || !KNOWN_MODULE_IDS.has(record.id)) return null;
  if (typeof record.state !== "string" || !VALID_STATES.has(record.state as ModuleState)) return null;
  return {
    id: record.id as ModuleId,
    display_name: String(record.display_name ?? record.id),
    version: String(record.version ?? ""),
    min_registry_version: Number(record.min_registry_version ?? 0),
    state: record.state as ModuleState,
    available: record.available === true && record.state === "available",
    requires: Array.isArray(record.requires) ? record.requires.map(String) : [],
    message: typeof record.message === "string" ? record.message : "",
  };
}

async function requestRegistry(): Promise<ModuleRegistryResponse> {
  const response = await requestJson<unknown>("/api/modules", { cache: "no-store" });
  if (!response || typeof response !== "object") throw new Error("Invalid module registry response.");
  const payload = response as Record<string, unknown>;
  if (payload.schema_version !== SUPPORTED_SCHEMA_VERSION) {
    throw new Error("Unsupported module registry response.");
  }
  const rawModules = Array.isArray(payload.modules) ? payload.modules : [];
  return {
    schema_version: SUPPORTED_SCHEMA_VERSION,
    registry_version: Number(payload.registry_version ?? 0),
    modules: rawModules.map(parseRecord).filter((record): record is ModuleRecord => record !== null),
  };
}

export function fetchModuleRegistryOnce(): Promise<ModuleRegistryResponse> {
  registryRequest ??= requestRegistry().catch((error) => {
    // Do not cache a startup/authentication failure forever. The runtime token
    // can become available just after the sidecar health check succeeds.
    registryRequest = null;
    throw error;
  });
  return registryRequest;
}
