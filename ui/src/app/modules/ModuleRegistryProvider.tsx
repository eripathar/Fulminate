import { createContext, useEffect, useMemo, useState, type PropsWithChildren } from "react";
import { fetchModuleRegistryOnce } from "./api";
import { applicationSessionHeaders, subscribeApplicationSession } from "../../api/appSession";
import type { ModuleId, ModuleRecord, ModuleRegistryValue } from "./records";

const REGISTRY_RETRY_COUNT = 3;
const REGISTRY_RETRY_DELAY_MS = 350;

export const ModuleRegistryContext = createContext<ModuleRegistryValue | null>(null);

export function ModuleRegistryProvider({ children }: PropsWithChildren) {
  const [records, setRecords] = useState<ReadonlyMap<ModuleId, ModuleRecord>>(new Map());
  const [loaded, setLoaded] = useState(false);

  useEffect(() => {
    let active = true;
    let retryTimer: number | undefined;
    let attempt = 0;

    const load = () => {
      if (import.meta.env.MODE === "local-browser" && !applicationSessionHeaders()["x-fulminate-user-session"]) {
        setRecords(new Map()); setLoaded(true); return;
      }
      void fetchModuleRegistryOnce()
        .then((response) => {
          if (!active) return;
          setRecords(new Map(response.modules.map((record) => [record.id, record])));
          setLoaded(true);
        })
        .catch(() => {
          if (!active) return;
          if (attempt < REGISTRY_RETRY_COUNT) {
            attempt += 1;
            retryTimer = window.setTimeout(load, REGISTRY_RETRY_DELAY_MS);
            return;
          }
          // Keep the existing fail-closed behavior after bounded retries, but
          // allow later mounts/reloads to try again via api.ts.
          setRecords(new Map());
          setLoaded(true);
        });
    };

    // The production local edge requires the existing app login. Do not cache
    // an anonymous startup rejection as an empty module registry for this run.
    const localBrowser = import.meta.env.MODE === "local-browser";
    const onSession = () => {
      if (!active) return;
      if (applicationSessionHeaders()["x-fulminate-user-session"]) {
        setLoaded(false);
        load();
      } else {
        setRecords(new Map());
        setLoaded(true);
      }
    };
    const unsubscribe = localBrowser ? subscribeApplicationSession(() => queueMicrotask(onSession)) : () => {};
    if (localBrowser) onSession(); else load();
    return () => {
      unsubscribe();
      active = false;
      if (retryTimer !== undefined) window.clearTimeout(retryTimer);
    };
  }, []);

  const value = useMemo<ModuleRegistryValue>(
    () => ({
      records,
      hasModule: (moduleId) => records.get(moduleId)?.available === true,
      loaded,
    }),
    [loaded, records],
  );

  return <ModuleRegistryContext.Provider value={value}>{children}</ModuleRegistryContext.Provider>;
}
