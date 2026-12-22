import { useEffect, useMemo, useState, type MutableRefObject } from "react";
import { isTauri, pickFolder, pickNativeFile } from "../../lib/native";
import {
  fetchPdfUtilityDefaults,
  completeBrowserPdfArtifact,
  fetchBrowserPdfArtifact,
  removePasswordsFromPaths,
  removePasswordsFromUploads,
  type PdfUtilityBatchResult,
  type PdfUtilityDefaults,
} from "./api";

type BrowserFileHandle = { createWritable: () => Promise<{ write: (data: Blob) => Promise<void>; close: () => Promise<void> }> };
type BrowserFolderHandle = { name: string; getFileHandle: (name: string, options?: { create?: boolean }) => Promise<BrowserFileHandle> };
type BrowserWindow = Window & { showDirectoryPicker?: () => Promise<BrowserFolderHandle> };

export type PdfSelection =
  | { id: string; label: string; kind: "path"; path: string }
  | { id: string; label: string; kind: "upload"; file: File };

type PdfPasswordUtilityOptions = {
  active: boolean;
  generationRef: MutableRefObject<number>;
};

function nextSelectionId(): string {
  return typeof crypto.randomUUID === "function"
    ? crypto.randomUUID()
    : `pdf-${Date.now()}-${Math.random().toString(16).slice(2)}`;
}

function isPathSelection(selection: PdfSelection): selection is Extract<PdfSelection, { kind: "path" }> {
  return selection.kind === "path";
}

async function nextBrowserFileName(folder: BrowserFolderHandle, name: string): Promise<string> {
  const dot = name.lastIndexOf(".");
  const stem = dot > 0 ? name.slice(0, dot) : name;
  const suffix = dot > 0 ? name.slice(dot) : "";
  for (let index = 1; ; index += 1) {
    const candidate = index === 1 ? name : `${stem}_${index}${suffix}`;
    try {
      await folder.getFileHandle(candidate);
    } catch (error) {
      if (error instanceof DOMException && error.name === "NotFoundError") return candidate;
      throw error;
    }
  }
}

export function usePdfPasswordUtility({ active, generationRef }: PdfPasswordUtilityOptions) {
  const [defaults, setDefaults] = useState<PdfUtilityDefaults | null>(null);
  const [selections, setSelections] = useState<PdfSelection[]>([]);
  const [password, setPassword] = useState("");
  const [outputDir, setOutputDir] = useState("");
  const [replaceOriginals, setReplaceOriginals] = useState(false);
  const [error, setError] = useState("");
  const [isProcessing, setIsProcessing] = useState(false);
  const [result, setResult] = useState<PdfUtilityBatchResult | null>(null);
  const [confirmSpaces, setConfirmSpaces] = useState(false);
  const [browserFolder, setBrowserFolder] = useState<BrowserFolderHandle | null>(null);

  const selectionKind = selections[0]?.kind ?? null;
  const canReplace = isTauri() && selectionKind === "path" && selections.length > 0;
  const originalLocation = useMemo(() => {
    const folders = Array.from(new Set(
      selections.filter(isPathSelection).map((item) => item.path.replace(/[\\/][^\\/]+$/, "")),
    ));
    if (folders.length === 1) return folders[0];
    return folders.length > 1 ? `${folders.length} original folders` : "Original file location";
  }, [selections]);

  useEffect(() => {
    if (!active || defaults) return;
    const generation = generationRef.current;
    void fetchPdfUtilityDefaults()
      .then((next) => {
        if (generation !== generationRef.current) return;
        setDefaults(next);
        setOutputDir(next.defaultOutputDir);
      })
      .catch((nextError) => {
        if (generation === generationRef.current) {
          setError(nextError instanceof Error ? nextError.message : "Could not load PDF utility settings.");
        }
      });
  }, [active, defaults, generationRef]);

  function reset() {
    generationRef.current += 1;
    setDefaults(null);
    setSelections([]);
    setPassword("");
    setOutputDir("");
    setReplaceOriginals(false);
    setError("");
    setIsProcessing(false);
    setResult(null);
    setConfirmSpaces(false);
    setBrowserFolder(null);
  }

  function ensureSelectionMode(kind: PdfSelection["kind"]): boolean {
    if (selectionKind && selectionKind !== kind) {
      setError("Clear the current PDFs before switching between local paths and uploaded files.");
      return false;
    }
    return true;
  }

  function addPath(path: string) {
    if (!ensureSelectionMode("path")) return;
    const normalized = path.trim();
    if (!normalized) return;
    if (selections.some((item) => item.kind === "path" && item.path.toLowerCase() === normalized.toLowerCase())) {
      setError("That PDF is already selected.");
      return;
    }
    if (defaults && selections.length >= defaults.maxFiles) {
      setError(`Select no more than ${defaults.maxFiles} PDFs.`);
      return;
    }
    setError("");
    setSelections((current) => [
      ...current,
      { id: nextSelectionId(), label: normalized.replace(/^.*[\\/]/, ""), kind: "path", path: normalized },
    ]);
  }

  async function addUploads(files: File[]) {
    if (!ensureSelectionMode("upload")) return;
    const maxFiles = defaults?.maxFiles ?? 50;
    if (selections.length + files.length > maxFiles) {
      setError(`Select no more than ${maxFiles} PDFs.`);
      return;
    }
    setError("");
    setReplaceOriginals(false);
    setSelections((current) => [
      ...current,
      ...files.map((file) => ({ id: nextSelectionId(), label: file.name, kind: "upload" as const, file })),
    ]);
  }

  async function browsePdfPaths(): Promise<boolean> {
    if (!isTauri()) return false;
    const selected = await pickNativeFile({
      title: "Select password-protected PDFs",
      extensions: ["pdf"],
      filterName: "PDF files",
      multiple: true,
    });
    const paths = Array.isArray(selected) ? selected : selected ? [selected] : [];
    for (const path of paths) addPath(path);
    return true;
  }

  async function browseOutputFolder() {
    if (!isTauri()) {
      const picker = (window as BrowserWindow).showDirectoryPicker;
      if (!picker) {
        setError("Folder selection is available in Chrome or Edge. Paste an absolute save folder path instead.");
        return;
      }
      try {
        const selected = await picker();
        setBrowserFolder(selected);
        setOutputDir(selected.name);
        setError("");
      } catch (nextError) {
        if (nextError instanceof DOMException && nextError.name === "AbortError") return;
        setError("Could not select the output folder.");
      }
      return;
    }
    const selected = await pickFolder("Choose unlocked PDF save location");
    if (selected) setOutputDir(selected);
  }

  async function execute(passwordToUse: string) {
    const generation = generationRef.current;
    setError("");
    setResult(null);
    setIsProcessing(true);
    try {
      const next = selectionKind === "path"
        ? await removePasswordsFromPaths({
            items: selections.filter(isPathSelection).map((item) => ({ selectionId: item.id, path: item.path })),
            password: passwordToUse,
            outputDir,
            replaceOriginals,
          })
        : await removePasswordsFromUploads({
            items: selections.filter((item): item is Extract<PdfSelection, { kind: "upload" }> => item.kind === "upload")
              .map((item) => ({ selectionId: item.id, file: item.file })),
            password: passwordToUse,
            outputDir,
            browserDownloads: Boolean(browserFolder),
          });
      const saved = browserFolder ? await saveBrowserOutputs(next, browserFolder) : next;
      if (generation === generationRef.current) setResult(saved);
    } catch (nextError) {
      if (generation === generationRef.current) {
        setError(nextError instanceof Error ? nextError.message : "PDF password removal failed.");
      }
    } finally {
      if (generation === generationRef.current) {
        setPassword("");
        setIsProcessing(false);
      }
    }
  }

  function requestPasswordRemoval() {
    if (!selections.length) {
      setError("Select at least one PDF.");
      return;
    }
    if (!password) {
      setError("Enter the PDF password.");
      return;
    }
    if (!replaceOriginals && !outputDir.trim() && !browserFolder) {
      setError("Enter a save location.");
      return;
    }
    if (/\s/.test(password)) {
      setConfirmSpaces(true);
      return;
    }
    void execute(password);
  }

  function resolvePasswordSpaces(removeSpaces: boolean) {
    setConfirmSpaces(false);
    void execute(removeSpaces ? password.replace(/\s+/g, "") : password);
  }

  async function saveBrowserOutputs(batch: PdfUtilityBatchResult, folder: BrowserFolderHandle): Promise<PdfUtilityBatchResult> {
    const results = await Promise.all(batch.results.map(async (item) => {
      if (!item.browserDownloadToken) return item;
      try {
        const blob = await fetchBrowserPdfArtifact(item.browserDownloadToken);
        const name = await nextBrowserFileName(folder, item.browserFileName ?? item.displayName);
        const file = await folder.getFileHandle(name, { create: true });
        const writable = await file.createWritable();
        await writable.write(blob);
        await writable.close();
        await completeBrowserPdfArtifact(item.browserDownloadToken);
        return item;
      } catch {
        return { ...item, status: "failed" as const, errorCode: "BROWSER_SAVE_FAILED", message: "Could not save this PDF in the selected folder." };
      }
    }));
    const unlocked = results.filter((item) => item.status === "unlocked").length;
    const alreadyUnlocked = results.filter((item) => item.status === "already_unlocked").length;
    return { ...batch, results, unlocked, alreadyUnlocked, failed: results.length - unlocked - alreadyUnlocked };
  }

  return {
    addPath,
    addUploads,
    browseOutputFolder,
    canBrowseOutputFolder: isTauri() || typeof (window as BrowserWindow).showDirectoryPicker === "function",
    browserFolderName: browserFolder?.name ?? "",
    browsePdfPaths,
    canReplace,
    confirmSpaces,
    defaults,
    error,
    isProcessing,
    originalLocation,
    outputDir,
    password,
    replaceOriginals,
    requestPasswordRemoval,
    reset,
    resolvePasswordSpaces,
    result,
    selections,
    selectionKind,
    setError,
    setOutputDir,
    setPassword,
    setReplaceOriginals,
    setResult,
    setSelections,
  };
}
