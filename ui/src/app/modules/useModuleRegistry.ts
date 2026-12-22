import { useContext } from "react";
import { ModuleRegistryContext } from "./ModuleRegistryProvider";

export function useModuleRegistry() {
  const value = useContext(ModuleRegistryContext);
  if (!value) throw new Error("useModuleRegistry must be used inside ModuleRegistryProvider.");
  return value;
}
