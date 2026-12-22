import { readFileSync } from "node:fs";
import { fileURLToPath } from "node:url";
import { resolve } from "node:path";
import type { Plugin } from "vite";

// Packaging and Vite share the catalog; ordinary development includes all modules.
export function optionalModulesPlugin(): Plugin {
  const root = fileURLToPath(new URL("../../", import.meta.url));
  const catalog = JSON.parse(readFileSync(resolve(root, "Application/modules/catalog.json"), "utf8"));
  const configured = process.env.FULMINATE_BUILD_MODULES;
  const ids: unknown = configured === undefined ? catalog.modules.filter((item: { public_selected?: boolean }) => item.public_selected === true).map((item: { id: string }) => item.id) : JSON.parse(configured);
  if (!Array.isArray(ids) || ids.some((id) => typeof id !== "string" || !catalog.modules.some((item: { id: string }) => item.id === id))) {
    throw new Error("Invalid frontend build module selection.");
  }
  const selected = new Set(ids);
  const disabled = new Set<string>();
  for (const item of catalog.modules) {
    for (const dependency of item.requires) {
      if (selected.has(item.id) && !selected.has(dependency)) throw new Error(`Missing build dependency for ${item.id}.`);
    }
    if (!selected.has(item.id)) {
      for (const entry of item.frontend_entries ?? []) disabled.add(resolve(root, entry));
    }
  }
  const stub = "\0fulminate-excluded-module";
  return {
    name: "fulminate-optional-modules",
    enforce: "pre",
    async resolveId(source, importer, options) {
      if (!importer || !source.startsWith(".")) return null;
      // A disabled module's source may be absent from this distribution.
      const requested = resolve(importer.replace(/[?#].*$/, ""), "..", source);
      if ([requested, `${requested}.ts`, `${requested}.tsx`, `${requested}.js`, `${requested}.jsx`].some((candidate) => disabled.has(candidate))) return stub;
      const result = await this.resolve(source, importer, { ...options, skipSelf: true });
      return result && disabled.has(resolve(result.id.split("?")[0])) ? stub : null;
    },
    load(id) {
      // Disabled entries have no implementation, imports or CSS in either build.
      return id === stub ? "export function NoticeDetails() { return null; } export default function ExcludedModule() { return null; }" : null;
    },
    generateBundle() {
      for (const id of this.getModuleIds()) {
        if (disabled.has(resolve(id.split("?")[0]))) this.error("An excluded optional frontend module entered the build.");
      }
    },
  };
}
