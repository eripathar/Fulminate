import { useCallback, useEffect, useState } from "react";
import type { RecoKind } from "../../records";
import { fetchSharedRecoSettings, saveSharedRecoSettings } from "../../recoSettingsApi";
import type { RecoSettingsMap, SharedRecoSettingsSetup } from "../../recoSettingsRecords";
import { createRecoSettingsDraft, parseRecoSettingsDraft, type RecoSettingsDraft } from "./recoSettingsState";

export function useSharedRecoSettings({
  recoKind,
  defaultDownloadDir,
  gstinFolder,
}: {
  recoKind: Extract<RecoKind, "purchase_vs_2b" | "gstr8a_vs_2b" | "sales_vs_gstr1" | "random_reco" | "outward_vs_ewb_einv">;
  defaultDownloadDir: string;
  gstinFolder: string | undefined;
}) {
  const [setup, setSetup] = useState<SharedRecoSettingsSetup | null>(null);
  const [draft, setDraft] = useState<RecoSettingsDraft | null>(null);
  const [pageError, setPageError] = useState("");
  const [isLoading, setIsLoading] = useState(true);

  const loadSettings = useCallback(async () => {
    if (!gstinFolder) {
      setIsLoading(false);
      return;
    }
    setIsLoading(true);
    try {
      const response = await fetchSharedRecoSettings(defaultDownloadDir, gstinFolder, recoKind);
      setSetup(response);
      setDraft(createRecoSettingsDraft(response.effectiveSettings, response.uiSchema));
      setPageError("");
    } catch (error) {
      setPageError(error instanceof Error ? error.message : "Failed to load reconciliation settings.");
    } finally {
      setIsLoading(false);
    }
  }, [defaultDownloadDir, gstinFolder, recoKind]);

  useEffect(() => {
    void loadSettings();
  }, [loadSettings]);

  const updateDraft = useCallback((fieldId: string, value: string | boolean) => {
    setDraft((current) => (current ? { ...current, [fieldId]: value } : current));
  }, []);

  const updateBinding = useCallback((fieldIds: string[], value: boolean) => {
    setDraft((current) => {
      if (!current) {
        return current;
      }
      const next = { ...current };
      for (const fieldId of fieldIds) {
        next[fieldId] = value;
      }
      return next;
    });
  }, []);

  const readEffectiveSettings = useCallback((): RecoSettingsMap => {
    if (!setup || !draft) {
      throw new Error("Settings are unavailable right now.");
    }
    return parseRecoSettingsDraft(draft, setup.effectiveSettings, setup.uiSchema);
  }, [draft, setup]);

  const persistSettings = useCallback(async (effectiveSettings: RecoSettingsMap, advancedOpen: boolean) => {
    const response = await saveSharedRecoSettings({
      recoKind,
      effectiveSettings,
      advancedOpen,
    });
    setSetup(response);
    setDraft(createRecoSettingsDraft(response.effectiveSettings, response.uiSchema));
    return response;
  }, [recoKind]);

  return {
    draft,
    isLoading,
    pageError,
    readEffectiveSettings,
    setPageError,
    setup,
    setDraft,
    updateBinding,
    updateDraft,
    loadSettings,
    persistSettings,
  };
}
