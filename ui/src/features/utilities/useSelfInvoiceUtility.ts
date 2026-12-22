import { useEffect, useState, type MutableRefObject } from "react";
import { useAppStatus } from "../../app/status/AppStatusContext";
import { pickNativeFile } from "../../lib/native";
import {
  fetchSelfInvoiceDefaults,
  createSelfInvoiceInputTemplate,
  generateSelfInvoicePath,
  generateSelfInvoiceUpload,
  preflightSelfInvoicePath,
  preflightSelfInvoiceUpload,
  type SelfInvoiceDefaults,
  type SelfInvoiceGeneration,
  type SelfInvoicePreflight,
} from "./selfInvoiceApi";

type SelfInvoiceSelection =
  | { kind: "path"; label: string; path: string }
  | { kind: "upload"; label: string; file: File };

type UseSelfInvoiceUtilityOptions = {
  active: boolean;
  generationRef: MutableRefObject<number>;
};

export function useSelfInvoiceUtility({ active, generationRef }: UseSelfInvoiceUtilityOptions) {
  const { pushNotification } = useAppStatus();
  const [defaults, setDefaults] = useState<SelfInvoiceDefaults | null>(null);
  const [selection, setSelection] = useState<SelfInvoiceSelection | null>(null);
  const [mergeRepeatedRows, setMergeRepeatedRowsState] = useState(false);
  const [pdfOutput, setPdfOutput] = useState<"separate" | "merged" | "both">("separate");
  const [engine, setEngine] = useState<"reportlab" | "excel">("reportlab");
  const [preflight, setPreflight] = useState<SelfInvoicePreflight | null>(null);
  const [result, setResult] = useState<SelfInvoiceGeneration | null>(null);
  const [error, setError] = useState("");
  const [isPreflighting, setIsPreflighting] = useState(false);
  const [isGenerating, setIsGenerating] = useState(false);
  const [isCreatingTemplate, setIsCreatingTemplate] = useState(false);

  useEffect(() => {
    if (!active || defaults) return;
    const generation = generationRef.current;
    void fetchSelfInvoiceDefaults()
      .then((next) => {
        if (generation === generationRef.current) setDefaults(next);
      })
      .catch((nextError) => {
        if (generation === generationRef.current) {
          setError(nextError instanceof Error ? nextError.message : "Could not load self-invoice settings.");
        }
      });
  }, [active, defaults, generationRef]);

  function reset() {
    setDefaults(null);
    setSelection(null);
    setMergeRepeatedRowsState(false);
    setPdfOutput("separate");
    setEngine("reportlab");
    setPreflight(null);
    setResult(null);
    setError("");
    setIsPreflighting(false);
    setIsGenerating(false);
    setIsCreatingTemplate(false);
  }

  function clearReview() {
    setPreflight(null);
    setResult(null);
    setError("");
  }

  async function selectWorkbook(next: SelfInvoiceSelection) {
    const generation = generationRef.current;
    setIsPreflighting(true);
    try {
      const review = await loadPreflight(next);
      if (generation !== generationRef.current) return;
      setSelection(next);
      clearReview();
      setPreflight(review);
    } finally {
      if (generation === generationRef.current) setIsPreflighting(false);
    }
  }

  function selectPath(path: string) {
    const normalized = path.trim();
    if (!normalized) return Promise.resolve();
    return selectWorkbook({ kind: "path", path: normalized, label: normalized.split(/[\\/]/).pop() || normalized });
  }

  function selectUpload(file: File) {
    return selectWorkbook({ kind: "upload", file, label: file.name });
  }

  function reportFileError(message: string) {
    setError(message);
    if (message) pushNotification(message, { severity: "error" });
  }

  function loadPreflight(source: SelfInvoiceSelection) {
    return source.kind === "path"
      ? preflightSelfInvoicePath({ path: source.path, mergeRepeatedRows })
      : preflightSelfInvoiceUpload({ file: source.file, mergeRepeatedRows });
  }

  function clearSelection() {
    setSelection(null);
    clearReview();
  }

  async function browseWorkbookPaths(): Promise<boolean> {
    const selected = await pickNativeFile({
      title: "Select RCM self-invoice workbook",
      extensions: ["xlsx", "xls"],
      filterName: "Excel workbook",
    });
    if (typeof selected === "string") await selectPath(selected);
    return selected !== null;
  }

  async function createTemplate() {
    setError("");
    setIsCreatingTemplate(true);
    try {
      const created = await createSelfInvoiceInputTemplate();
      setSelection({ kind: "path", path: created.storedPath, label: created.storedPath.split(/[\\/]/).pop() || created.storedPath });
      clearReview();
    } catch (nextError) {
      setError(nextError instanceof Error ? nextError.message : "Could not create the self-invoice template.");
    } finally {
      setIsCreatingTemplate(false);
    }
  }

  async function runPreflight() {
    if (!selection) {
      setError("Select one .xlsx workbook.");
      return;
    }
    const generation = generationRef.current;
    setError("");
    setResult(null);
    setIsPreflighting(true);
    try {
      const next = await loadPreflight(selection);
      if (generation === generationRef.current) setPreflight(next);
    } catch (nextError) {
      if (generation === generationRef.current) {
        reportFileError(nextError instanceof Error ? nextError.message : "Self-invoice preflight failed.");
      }
    } finally {
      if (generation === generationRef.current) setIsPreflighting(false);
    }
  }

  async function generate() {
    if (!selection || !preflight || preflight.blockingReasons.length) return;
    const generation = generationRef.current;
    setError("");
    setResult(null);
    setIsGenerating(true);
    try {
      const common = {
        expectedSha256: preflight.sourceSha256,
        mergeRepeatedRows,
        pdfOutput,
        engine,
      };
      const next = selection.kind === "path"
        ? await generateSelfInvoicePath({ ...common, path: selection.path })
        : await generateSelfInvoiceUpload({ ...common, file: selection.file });
      if (generation === generationRef.current) setResult(next);
    } catch (nextError) {
      if (generation === generationRef.current) {
        setError(nextError instanceof Error ? nextError.message : "Self-invoice generation failed.");
      }
    } finally {
      if (generation === generationRef.current) setIsGenerating(false);
    }
  }

  function setMergeRepeatedRows(value: boolean) {
    setMergeRepeatedRowsState(value);
    clearReview();
  }

  function changePdfOutput(value: "separate" | "merged" | "both") {
    setPdfOutput(value);
    setResult(null);
  }

  function changeEngine(value: "reportlab" | "excel") {
    setEngine(value);
    setResult(null);
  }

  return {
    browseWorkbookPaths,
    clearSelection,
    createTemplate,
    defaults,
    engine,
    error,
    generate,
    isGenerating,
    isCreatingTemplate,
    isPreflighting,
    mergeRepeatedRows,
    pdfOutput,
    preflight,
    result,
    runPreflight,
    selection,
    selectPath,
    selectUpload,
    setEngine: changeEngine,
    reportFileError,
    setError,
    setMergeRepeatedRows,
    setPdfOutput: changePdfOutput,
    reset,
  };
}

export type SelfInvoiceUtilityController = ReturnType<typeof useSelfInvoiceUtility>;
