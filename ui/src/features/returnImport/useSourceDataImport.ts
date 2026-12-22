import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { pickRecoSourceFiles } from "../../lib/native";
import { triggerDownloadsSync, waitForDownloadsRescan } from "../downloads/api";
import { useAppStatus } from "../../app/status/AppStatusContext";
import type { SelectedClient } from "../clients/records";
import {
  cleanupUploadedReturnReview,
  executeReturnImport,
  getReturnCoverage,
  reviewReturnPaths,
  reviewUploadedReturnFiles,
} from "./api";
import type { ReturnCoverage, ReturnImportItem, ReturnImportReview } from "./records";

export type SourceReviewPhase = "rejected" | "duplicates" | "replace" | "clear" | null;

export type RecoReturnSourceType = "GSTR1" | "GSTR1_PDF" | "GSTR2B" | "GSTR3B";

type Args = {
  returnType: RecoReturnSourceType;
  selectedClient: SelectedClient;
  baseDir: string;
  periods: string[];
  preferSysgenPdf?: boolean;
  allowGstr1Json?: boolean;
  gstr3bPdfOnly?: boolean;
  disabled?: boolean;
  onTemporaryPathsChange?: (paths: string[]) => void;
  onError: (message: string) => void;
};

function missingPayload(returnType: RecoReturnSourceType, periods: string[]) {
  const label = { GSTR1: "GSTR1 ZIP", GSTR1_PDF: "GSTR1 PDF", GSTR2B: "GSTR2B JSON", GSTR3B: "GSTR3B PDF" }[returnType];
  return { [label]: periods };
}

function candidatesByPeriod(review: ReturnImportReview): Map<string, ReturnImportItem[]> {
  const groups = new Map<string, ReturnImportItem[]>();
  review.items.filter((item) => item.selectable).forEach((item) => {
    groups.set(item.period, [...(groups.get(item.period) ?? []), item]);
  });
  return groups;
}

export function useSourceDataImport({
  returnType,
  selectedClient,
  baseDir,
  periods,
  preferSysgenPdf = false,
  allowGstr1Json = true,
  gstr3bPdfOnly = false,
  disabled = false,
  onTemporaryPathsChange,
  onError,
}: Args) {
  const { pushNotification } = useAppStatus();
  const [mode, setModeState] = useState<"import" | "existing">("existing");
  const [coverage, setCoverage] = useState<ReturnCoverage | null>(null);
  const [checking, setChecking] = useState(true);
  const [processing, setProcessing] = useState(false);
  const [save, setSave] = useState(true);
  const [acceptedNames, setAcceptedNames] = useState<string[]>([]);
  const [temporaryPaths, setTemporaryPaths] = useState<string[]>([]);
  const [review, setReview] = useState<ReturnImportReview | null>(null);
  const [phase, setPhase] = useState<SourceReviewPhase>(null);
  const [selectedIds, setSelectedIds] = useState<string[]>([]);
  const [choices, setChoices] = useState<Record<string, string>>({});
  const explicitModeRef = useRef(false);
  const activeReviewRef = useRef<ReturnImportReview | null>(null);
  const disabledRef = useRef(disabled);
  disabledRef.current = disabled;
  const contextKey = `${selectedClient.gstinFolder}|${periods.join(",")}|${returnType}`;
  const contextKeyRef = useRef(contextKey);

  useEffect(() => () => {
    const sourceDir = activeReviewRef.current?.selectedDir;
    if (sourceDir && !disabledRef.current) void cleanupUploadedReturnReview(sourceDir).catch(() => undefined);
  }, []);

  const groups = useMemo(() => review ? candidatesByPeriod(review) : new Map<string, ReturnImportItem[]>(), [review]);
  const rejected = useMemo(
    () => review?.items.filter((item) => !item.selectable && !["already_imported", "duplicate_incoming", "superseded_incoming"].includes(item.status)) ?? [],
    [review],
  );
  const conflictGroups = useMemo(
    () => [...groups.entries()].filter(([, items]) => items.length > 1),
    [groups],
  );
  const replacementItems = useMemo(
    () => review?.items.filter((item) => selectedIds.includes(item.itemId) && ["different_existing", "corrupt_existing"].includes(item.conflictKind)) ?? [],
    [review, selectedIds],
  );

  useEffect(() => {
    if (contextKeyRef.current === contextKey) return;
    contextKeyRef.current = contextKey;
    explicitModeRef.current = false;
    setModeState("existing");
    const sourceDir = activeReviewRef.current?.selectedDir;
    if (sourceDir) void cleanupUploadedReturnReview(sourceDir).catch(() => undefined);
    activeReviewRef.current = null;
    setReview(null);
    setPhase(null);
    setAcceptedNames([]);
    setTemporaryPaths([]);
    onTemporaryPathsChange?.([]);
  }, [contextKey, onTemporaryPathsChange]);

  useEffect(() => {
    if (!selectedClient.gstinFolder || !periods.length) {
      setCoverage(null);
      setChecking(false);
      return;
    }
    const controller = new AbortController();
    setChecking(true);
    void getReturnCoverage({
      baseDir,
      gstinFolder: selectedClient.gstinFolder,
      periods,
      returnType,
      allowGstr1Json,
      requireSysgenPdf: preferSysgenPdf && gstr3bPdfOnly,
      signal: controller.signal,
    }).then((next) => {
      if (controller.signal.aborted) return;
      setCoverage(next);
      if (next.indexState === "not_built" || next.indexState === "partial") {
        pushNotification("Rebuild downloads index for faster Exports", {
          severity: "warning",
          showEyebrow: false,
          dismissAfterMs: null,
          dedupeKey: `download-index:${selectedClient.gstinFolder}`,
          action: {
            label: "Rescan",
            onClick: () => {
              pushNotification("Rebuilding index", {
                severity: "warning", showEyebrow: false, dismissAfterMs: null,
                dedupeKey: `download-index:${selectedClient.gstinFolder}`, action: { loading: true },
              });
              void triggerDownloadsSync({ gstinFolder: selectedClient.gstinFolder, gstin: selectedClient.gstin })
                .then(() => waitForDownloadsRescan({ gstinFolder: selectedClient.gstinFolder, gstin: selectedClient.gstin }))
                .then(() => pushNotification("Downloads index rebuilt.", {
                  severity: "success", showEyebrow: false, dismissAfterMs: 5000,
                  dedupeKey: `download-index:${selectedClient.gstinFolder}`, action: undefined,
                }))
                .catch((error) => pushNotification(error instanceof Error ? error.message : "Rescan could not finish.", {
                  severity: "error", dismissAfterMs: null, dedupeKey: `download-index:${selectedClient.gstinFolder}`, action: undefined,
                }));
            },
          },
        });
      }
      if (next.available === 0 && !next.unverifiedPeriods?.length && !explicitModeRef.current && !processing && !phase) {
        setModeState("import");
      }
    }).catch((error) => {
      if (!controller.signal.aborted) onError(error instanceof Error ? error.message : "Could not check existing return files.");
    }).finally(() => {
      if (!controller.signal.aborted) setChecking(false);
    });
    return () => controller.abort();
  }, [allowGstr1Json, baseDir, gstr3bPdfOnly, onError, periods, phase, preferSysgenPdf, processing, pushNotification, returnType, selectedClient.gstin, selectedClient.gstinFolder]);

  const setMode = useCallback((next: "import" | "existing") => {
    explicitModeRef.current = true;
    setModeState(next);
  }, []);

  const finalize = useCallback(async (
    current: ReturnImportReview,
    ids: string[],
    conflictAction: "skip" | "replace",
  ) => {
    if (!selectedClient.gstinFolder) return;
    setProcessing(true);
    setPhase(null);
    try {
      const result = await executeReturnImport({
        baseDir,
        gstinFolder: selectedClient.gstinFolder,
        sourceDir: current.selectedDir,
        missing: missingPayload(returnType, periods),
        selectedItemIds: ids,
        conflictAction,
        returnType,
        save,
      });
      if (result.importError) {
        setSelectedIds([]);
        setReview(null);
        activeReviewRef.current = null;
        const message = result.messages.join(" ");
        pushNotification(message);
        onError(message);
        return;
      }
      const retained = current.items
        .filter((item) => ids.includes(item.itemId))
        .filter((item) => conflictAction === "replace" || !["different_existing", "corrupt_existing"].includes(item.conflictKind))
        .flatMap((item) => item.sourceNames);
      setAcceptedNames(retained);
      setTemporaryPaths(result.temporaryPaths);
      onTemporaryPathsChange?.(result.temporaryPaths);
      setReview(null);
      activeReviewRef.current = result.saved ? null : current;
      const skipped = result.skippedFiles;
      pushNotification(
        skipped > 0
          ? `Import completed with skipped files · ${result.importedFiles} imported · ${skipped} skipped`
          : result.importedFiles > 0
            ? `Import completed · ${result.importedFiles} file${result.importedFiles === 1 ? "" : "s"} imported`
            : "No new files imported · All selected files were already available",
      );
      const nextCoverage = await getReturnCoverage({ baseDir, gstinFolder: selectedClient.gstinFolder, periods, returnType, allowGstr1Json, requireSysgenPdf: preferSysgenPdf && gstr3bPdfOnly });
      setCoverage(nextCoverage);
    } finally {
      setProcessing(false);
    }
  }, [allowGstr1Json, baseDir, gstr3bPdfOnly, onError, onTemporaryPathsChange, periods, preferSysgenPdf, pushNotification, returnType, save, selectedClient.gstinFolder]);

  const beginDecisions = useCallback((next: ReturnImportReview) => {
    const reviewed = preferSysgenPdf && gstr3bPdfOnly
      ? {
          ...next,
          items: next.items.map((item) => item.fileFormat === "sysgen_pdf" ? item : {
            ...item,
            selectable: false,
            status: "invalid",
            reason: "Select a system-generated GSTR 3B PDF for Conso validation.",
          }),
        }
      : next;
    const nextGroups = candidatesByPeriod(reviewed);
    const autoSelected = [...nextGroups.values()].flatMap((items) => {
      if (items.length === 1) return [items[0].itemId];
      if (returnType !== "GSTR3B") return [];
      const preferred = [...items].sort((left, right) => {
        const rank = (format: string) => format === (preferSysgenPdf ? "sysgen_pdf" : "pdf") ? 0 : format.endsWith("pdf") ? 1 : 2;
        return rank(left.fileFormat) - rank(right.fileFormat);
      })[0];
      return preferred ? [preferred.itemId] : [];
    });
    setReview(reviewed);
    activeReviewRef.current = reviewed;
    setSelectedIds(autoSelected);
    setChoices({});
    const invalid = reviewed.items.some((item) => !item.selectable && !["already_imported", "duplicate_incoming", "superseded_incoming"].includes(item.status));
    if (invalid) setPhase("rejected");
    else if (returnType !== "GSTR3B" && [...nextGroups.values()].some((items) => items.length > 1)) setPhase("duplicates");
    else if (save && reviewed.items.some((item) => autoSelected.includes(item.itemId) && ["different_existing", "corrupt_existing"].includes(item.conflictKind))) setPhase("replace");
    else void finalize(reviewed, autoSelected, "skip");
  }, [finalize, gstr3bPdfOnly, preferSysgenPdf, returnType, save]);

  const reviewFiles = useCallback(async (files: File[]) => {
    if (disabled || !selectedClient.gstinFolder) return;
    if (files.length > 100 || files.reduce((total, file) => total + file.size, 0) > 500 * 1024 * 1024) {
      const message = "Import limit exceeded · Select at most 100 files with a combined size up to 500 MB.";
      pushNotification(message);
      onError(message);
      return;
    }
    setProcessing(true);
    try {
      if (activeReviewRef.current?.selectedDir) await cleanupUploadedReturnReview(activeReviewRef.current.selectedDir).catch(() => undefined);
      const next = await reviewUploadedReturnFiles({
        baseDir,
        gstinFolder: selectedClient.gstinFolder,
        files,
        missing: missingPayload(returnType, periods),
        returnType,
      });
      beginDecisions(next);
    } catch (error) {
      const message = error instanceof Error ? error.message : "Could not import return files.";
      if (/100 files|500 MB|limit/i.test(message)) pushNotification(`Import limit exceeded · ${message}`);
      throw error;
    } finally {
      setProcessing(false);
    }
  }, [baseDir, beginDecisions, disabled, onError, periods, pushNotification, returnType, selectedClient.gstinFolder]);

  const reviewPaths = useCallback(async (paths: string[]) => {
    if (!selectedClient.gstinFolder || !paths.length) return false;
    setProcessing(true);
    try {
      if (activeReviewRef.current?.selectedDir) await cleanupUploadedReturnReview(activeReviewRef.current.selectedDir).catch(() => undefined);
      const next = await reviewReturnPaths({
        baseDir,
        gstinFolder: selectedClient.gstinFolder,
        paths,
        missing: missingPayload(returnType, periods),
        returnType,
      });
      beginDecisions(next);
      return true;
    } catch (error) {
      const message = error instanceof Error ? error.message : "Could not import return files.";
      if (/100 files|500 MB|limit/i.test(message)) pushNotification(`Import limit exceeded · ${message}`);
      throw error;
    } finally {
      setProcessing(false);
    }
  }, [baseDir, beginDecisions, periods, pushNotification, returnType, selectedClient.gstinFolder]);

  const browse = useCallback(async () => {
    const extensions = returnType === "GSTR1" ? (allowGstr1Json ? ["zip", "json"] : ["zip"]) : returnType === "GSTR1_PDF" ? ["pdf"] : returnType === "GSTR3B" ? (gstr3bPdfOnly ? ["pdf"] : ["pdf", "json"]) : ["json"];
    const paths = await pickRecoSourceFiles(baseDir, extensions, `Select ${returnType.replace("_", " ")} return files`);
    return reviewPaths(paths);
  }, [allowGstr1Json, baseDir, gstr3bPdfOnly, returnType, reviewPaths]);

  const continueRejected = useCallback(() => {
    if (!review) return;
    if (!selectedIds.length && conflictGroups.length === 0) {
      void finalize(review, [], "skip");
      return;
    }
    if (conflictGroups.length) setPhase("duplicates");
    else if (save && replacementItems.length) setPhase("replace");
    else void finalize(review, selectedIds, "skip");
  }, [conflictGroups.length, finalize, replacementItems.length, review, save, selectedIds]);

  const confirmChoices = useCallback(() => {
    if (!review) return;
    const chosen = Object.values(choices);
    const ids = [...selectedIds, ...chosen];
    setSelectedIds(ids);
    const hasReplacements = save && review.items.some((item) => ids.includes(item.itemId) && ["different_existing", "corrupt_existing"].includes(item.conflictKind));
    if (hasReplacements) setPhase("replace");
    else void finalize(review, ids, "skip");
  }, [choices, finalize, review, save, selectedIds]);

  const clearNow = useCallback(async () => {
    const sourceDir = activeReviewRef.current?.selectedDir;
    if (sourceDir) await cleanupUploadedReturnReview(sourceDir).catch(() => undefined);
    activeReviewRef.current = null;
    setAcceptedNames([]);
    setTemporaryPaths([]);
    onTemporaryPathsChange?.([]);
    setReview(null);
    setPhase(null);
  }, [onTemporaryPathsChange]);

  const requestClear = useCallback(() => {
    if (acceptedNames.length || review) setPhase("clear");
  }, [acceptedNames.length, review]);

  return {
    mode, setMode, coverage, checking, processing, save, setSave,
    acceptedNames, temporaryPaths, review, phase, selectedIds, choices,
    rejected, conflictGroups, replacementItems,
    setChoices, reviewFiles, reviewPaths, browse, continueRejected, confirmChoices,
    confirmReplace: () => review ? finalize(review, selectedIds, "replace") : Promise.resolve(),
    keepExisting: () => review ? finalize(review, selectedIds, "skip") : Promise.resolve(),
    cancelConflicts: () => review ? finalize(review, selectedIds, "skip") : Promise.resolve(),
    requestClear, clearNow, closeModal: () => setPhase(null),
  };
}
