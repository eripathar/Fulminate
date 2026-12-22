import { useCallback } from "react";
import { pickPurchaseRecoFile } from "../../../../lib/native";
import type { BooksRecoUiConfig } from "../../booksRecoConfig";
import {
  createBooksRecoTemplate,
  importTallyPurchaseRows,
  selectExistingBooksRecoInput,
  uploadBooksRecoInput,
} from "../../booksRecoApi";
import {
  createPurchaseRecoTemplate,
  selectExistingPurchaseRecoInput,
  uploadPurchaseRecoInput,
} from "../../purchaseRecoApi";
import { saveSharedRecoSettings } from "../../recoSettingsApi";
import type { RecoSettingsMap } from "../../recoSettingsRecords";
import type { UploadedInputFile } from "../../purchaseRecoRecords";
import type { TallyState } from "./purchaseRecoFlowTypes";

type UseBooksRecoInputActionsArgs = {
  config: BooksRecoUiConfig;
  defaultDownloadDir: string;
  gstinFolder: string | undefined;
  activeInputMode: "purchase_file" | "tally" | null;
  setActiveInputMode: (mode: "purchase_file" | "tally" | null) => void;
  setPageNote: (note: string) => void;
  pushStatus: (
    category: "LOGIN_STATUS" | "CONSO_PROGRESS" | "DOWNLOAD_PROGRESS" | "FOLDER_OPEN" | "GENERAL_ERROR",
    message: string,
  ) => void;
  setPurchaseFile: (file: UploadedInputFile | null) => void;
  setPurchaseStatusText: (value: string) => void;
  setSelectedPeriods: (updater: (current: Record<string, boolean>) => Record<string, boolean>) => void;
  setTallyState: (updater: (current: TallyState) => TallyState) => void;
  tallyState: TallyState;
};

export function useBooksRecoInputActions({
  config,
  defaultDownloadDir,
  gstinFolder,
  activeInputMode,
  setActiveInputMode,
  setPageNote,
  pushStatus,
  setPurchaseFile,
  setPurchaseStatusText,
  setSelectedPeriods,
  setTallyState,
  tallyState,
}: UseBooksRecoInputActionsArgs) {
  const resetTallyState = useCallback(() => {
    setTallyState((current) => ({
      ...current,
      b2bFile: null,
      b2bSheet: "",
      cdnFile: null,
      cdnSheet: "",
      summary: "",
      warning: "",
      rowCount: 0,
      importRef: "",
    }));
  }, [setTallyState]);

  const handleBrowsePurchaseFile = useCallback(async () => {
    if (!gstinFolder) {
      throw new Error("Client folder not found for selected client.");
    }
    const normalizedBaseDir = String(defaultDownloadDir || "").replace(/[\\/]+$/, "");
    const defaultPath = `${normalizedBaseDir}\\${gstinFolder}\\Imports`;
    const selectedPath = await pickPurchaseRecoFile(defaultPath, config.workbookPickerTitle, [...config.workbookExtensions]);
    if (!selectedPath) {
      return false;
    }
    const selected = await (config.recoKind === "purchase_vs_2b" ? selectExistingPurchaseRecoInput : selectExistingBooksRecoInput)({
      baseDir: defaultDownloadDir,
      gstinFolder,
      path: String(selectedPath),
      recoKind: config.recoKind,
    });
    setPurchaseFile(selected);
    setPurchaseStatusText("Ready");
    resetTallyState();
    setActiveInputMode("purchase_file");
    return true;
  }, [config.workbookPickerTitle, defaultDownloadDir, gstinFolder, resetTallyState, setActiveInputMode, setPurchaseFile, setPurchaseStatusText]);

  const handleSelectExistingPurchasePath = useCallback(
    async (path: string) => {
      if (!gstinFolder) {
        throw new Error("Client folder not found for selected client.");
      }
      const selected = await (config.recoKind === "purchase_vs_2b" ? selectExistingPurchaseRecoInput : selectExistingBooksRecoInput)({
        baseDir: defaultDownloadDir,
        gstinFolder,
        path,
        recoKind: config.recoKind,
      });
      setPurchaseFile(selected);
      setPurchaseStatusText("Ready");
      resetTallyState();
      setActiveInputMode("purchase_file");
    },
    [defaultDownloadDir, gstinFolder, resetTallyState, setActiveInputMode, setPurchaseFile, setPurchaseStatusText],
  );

  const handleUploadPurchaseFile = useCallback(
    async (file: File) => {
      if (!gstinFolder) {
        throw new Error("Client folder not found for selected client.");
      }
      const uploaded = await (config.recoKind === "purchase_vs_2b" ? uploadPurchaseRecoInput : uploadBooksRecoInput)({
        baseDir: defaultDownloadDir,
        gstinFolder,
        kind: config.recoKind === "sales_vs_gstr1" ? "sales_register" : config.recoKind === "gstr8a_vs_2b" ? "gstr8a_annual" : "purchase_register",
        file,
      });
      setPurchaseFile(uploaded);
      setPurchaseStatusText("Ready");
      resetTallyState();
      setActiveInputMode("purchase_file");
    },
    [config.recoKind, defaultDownloadDir, gstinFolder, resetTallyState, setActiveInputMode, setPurchaseFile, setPurchaseStatusText],
  );

  const handleClearPurchaseFile = useCallback(() => {
    setPurchaseFile(null);
    setPurchaseStatusText(config.inputStatusPlaceholder);
    if (activeInputMode === "purchase_file") {
      setActiveInputMode(null);
    }
  }, [activeInputMode, config.inputStatusPlaceholder, setActiveInputMode, setPurchaseFile, setPurchaseStatusText]);

  const handleCreatePurchaseTemplate = useCallback(async () => {
    if (!gstinFolder) {
      throw new Error("Client folder not found for selected client.");
    }
    const created = await (config.recoKind === "purchase_vs_2b"
      ? createPurchaseRecoTemplate({
          baseDir: defaultDownloadDir,
          gstinFolder,
        })
      : createBooksRecoTemplate({
          recoKind: config.recoKind,
          baseDir: defaultDownloadDir,
          gstinFolder,
        }));
    setPurchaseFile(created);
    setPurchaseStatusText(config.workbookTemplateStatusText);
    resetTallyState();
    setActiveInputMode("purchase_file");
    setPageNote("");
    pushStatus(
      "DOWNLOAD_PROGRESS",
      config.workbookTemplateStoredMessage.replace("{path}", created.storedPath),
    );
    return created;
  }, [
    config.recoKind,
    config.workbookTemplateStatusText,
    config.workbookTemplateStoredMessage,
    defaultDownloadDir,
    gstinFolder,
    pushStatus,
    resetTallyState,
    setActiveInputMode,
    setPageNote,
    setPurchaseFile,
    setPurchaseStatusText,
  ]);

  const handleUploadTallyFile = useCallback(
    async (kind: "b2b" | "cdn", file: File) => {
      if (!gstinFolder) {
        throw new Error("Client folder not found for selected client.");
      }
      const uploaded = await (config.recoKind === "purchase_vs_2b" ? uploadPurchaseRecoInput : uploadBooksRecoInput)({
        baseDir: defaultDownloadDir,
        gstinFolder,
        kind: `tally_${kind}`,
        file,
      });
      setTallyState((current) => ({
        ...current,
        warning: "",
        importRef: "", summary: "", rowCount: 0,
        ...(kind === "b2b"
          ? { b2bFile: uploaded, b2bSheet: uploaded.sheetNames[0] ?? "" }
          : { cdnFile: uploaded, cdnSheet: uploaded.sheetNames[0] ?? "" }),
      }));
    },
    [defaultDownloadDir, gstinFolder, setTallyState],
  );

  const handleBrowseTallyFile = useCallback(async (kind: "b2b" | "cdn") => {
    if (!gstinFolder) {
      throw new Error("Client folder not found for selected client.");
    }
    const normalizedBaseDir = String(defaultDownloadDir || "").replace(/[\\/]+$/, "");
    const defaultPath = `${normalizedBaseDir}\\${gstinFolder}\\Imports`;
    const selectedPath = await pickPurchaseRecoFile(defaultPath, kind === "b2b" ? "Select B2B Purchases file" : "Select Credit/Debit Notes file", [".xlsx", ".xls"]);
    if (!selectedPath) {
      return false;
    }
    const selected = await (config.recoKind === "purchase_vs_2b" ? selectExistingPurchaseRecoInput : selectExistingBooksRecoInput)({
      baseDir: defaultDownloadDir,
      gstinFolder,
      path: String(selectedPath),
    });
    setTallyState((current) => ({
      ...current,
      warning: "",
      importRef: "", summary: "", rowCount: 0,
      ...(kind === "b2b"
        ? { b2bFile: selected, b2bSheet: selected.sheetNames[0] ?? "" }
        : { cdnFile: selected, cdnSheet: selected.sheetNames[0] ?? "" }),
    }));
    return true;
  }, [config.recoKind, defaultDownloadDir, gstinFolder, setTallyState]);

  const handleSelectExistingTallyPath = useCallback(async (kind: "b2b" | "cdn", path: string) => {
    if (!gstinFolder) {
      throw new Error("Client folder not found for selected client.");
    }
    const selected = await (config.recoKind === "purchase_vs_2b" ? selectExistingPurchaseRecoInput : selectExistingBooksRecoInput)({
      baseDir: defaultDownloadDir,
      gstinFolder,
      path,
    });
    setTallyState((current) => ({
      ...current,
      warning: "",
      importRef: "", summary: "", rowCount: 0,
      ...(kind === "b2b"
        ? { b2bFile: selected, b2bSheet: selected.sheetNames[0] ?? "" }
        : { cdnFile: selected, cdnSheet: selected.sheetNames[0] ?? "" }),
    }));
  }, [config.recoKind, defaultDownloadDir, gstinFolder, setTallyState]);

  const handleSetTallySheet = useCallback(
    (kind: "b2b" | "cdn", sheet: string) => {
      setTallyState((current) => ({
        ...current,
        importRef: "", summary: "", warning: "", rowCount: 0,
        ...(kind === "b2b" ? { b2bSheet: sheet } : { cdnSheet: sheet }),
      }));
    },
    [setTallyState],
  );

  const handleClearTallyFile = useCallback(
    (kind: "b2b" | "cdn") => {
      setTallyState((current) => ({
        ...current,
        ...(kind === "b2b"
          ? { b2bFile: null, b2bSheet: "", importRef: "", summary: "", warning: "", rowCount: 0 }
          : { cdnFile: null, cdnSheet: "", importRef: "", summary: "", warning: "", rowCount: 0 }),
      }));
    },
    [setTallyState],
  );

  const handleSetIgnoreReverseCharge = useCallback((value: boolean) => {
    setTallyState((current) => ({ ...current, ignoreReverseCharge: value }));
  }, [setTallyState]);

  const handleImportTally = useCallback(async () => {
    if (!tallyState.b2bFile?.storedPath || !tallyState.b2bSheet) {
      throw new Error("Please select the B2B Purchases file.");
    }
    pushStatus("CONSO_PROGRESS", "Importing Tally data...");
    const imported = await importTallyPurchaseRows({
      gstinFolder: gstinFolder ?? "",
      b2bPath: tallyState.b2bFile.storedPath,
      b2bSheet: tallyState.b2bSheet,
      cdnPath: tallyState.cdnFile?.storedPath,
      cdnSheet: tallyState.cdnSheet || undefined,
      ignoreReverseCharge: tallyState.ignoreReverseCharge,
    });
    setTallyState((current) => ({
      ...current,
      summary: imported.summary,
      warning: imported.warning,
      rowCount: imported.rowCount,
      importRef: imported.importRef,
    }));
    setPurchaseFile(null);
    setPurchaseStatusText(config.inputStatusPlaceholder);
    setPageNote(imported.warning || "");
    setActiveInputMode("tally");
    setSelectedPeriods((current) => {
      const next = { ...current };
      for (const period of imported.periods) {
        next[period] = true;
      }
      return next;
    });
    pushStatus("CONSO_PROGRESS", imported.summary || "Tally data imported.");
    if (imported.warning) {
      pushStatus("GENERAL_ERROR", imported.warning);
    }
  }, [
    config.inputStatusPlaceholder,
    pushStatus,
    setActiveInputMode,
    setPurchaseFile,
    setPurchaseStatusText,
    setSelectedPeriods,
    setTallyState,
    tallyState.b2bFile?.storedPath,
    tallyState.b2bSheet,
    tallyState.cdnFile?.storedPath,
    tallyState.cdnSheet,
    tallyState.ignoreReverseCharge,
    gstinFolder,
    setPageNote,
  ]);

  const handleSaveSettings = useCallback(async (effectiveSettings: RecoSettingsMap) => {
    await saveSharedRecoSettings({
      recoKind: config.recoKind,
      effectiveSettings,
      advancedOpen: true,
    });
    setPageNote(`${config.pageTitle} settings saved.`);
  }, [config.pageTitle, config.recoKind, setPageNote]);

  return {
    handleBrowsePurchaseFile,
    handleBrowseTallyFile,
    handleClearPurchaseFile,
    handleClearTallyFile,
    handleCreatePurchaseTemplate,
    handleImportTally,
    handleSaveSettings,
    handleSelectExistingPurchasePath,
    handleSelectExistingTallyPath,
    handleSetIgnoreReverseCharge,
    handleSetTallySheet,
    handleUploadPurchaseFile,
    handleUploadTallyFile,
  };
}
