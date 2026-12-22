import { useEffect, useRef, useState, type MutableRefObject } from "react";
import { pickAnyFile } from "../../lib/native";
import { cancelCompareJob, getCompareJob, startPathCompare, startUploadCompare, type CompareAlgorithm, type CompareJob, type CompareJobResult } from "./compareFilesApi";

type CompareSelection = { kind: "path"; path: string; label: string } | { kind: "upload"; file: File; label: string };
type Options = { active: boolean; generationRef: MutableRefObject<number> };

export const COMPARE_ALGORITHMS: Array<{ value: CompareAlgorithm; label: string }> = [
  { value: "sha256", label: "SHA-256" },
  { value: "sha512", label: "SHA-512" },
  { value: "sha1", label: "SHA-1" },
  { value: "md5", label: "MD5" },
];

export function useCompareFilesUtility({ active, generationRef }: Options) {
  const [selections, setSelections] = useState<[CompareSelection | null, CompareSelection | null]>([null, null]);
  const [compareAlgorithm, setCompareAlgorithm] = useState<CompareAlgorithm>("sha256");
  const [displayAlgorithm, setDisplayAlgorithm] = useState<CompareAlgorithm>("sha256");
  const [job, setJob] = useState<CompareJob | null>(null);
  const [error, setError] = useState("");
  const [isProcessing, setIsProcessing] = useState(false);
  const jobRef = useRef<string | null>(null);

  function reset() {
    generationRef.current += 1;
    jobRef.current = null;
    setSelections([null, null]);
    setCompareAlgorithm("sha256");
    setDisplayAlgorithm("sha256");
    setJob(null);
    setError("");
    setIsProcessing(false);
  }

  function setSelection(index: 0 | 1, next: CompareSelection | null) {
    setSelections((current) => {
      const updated: [CompareSelection | null, CompareSelection | null] = [...current];
      updated[index] = next;
      return updated;
    });
    jobRef.current = null;
    setJob(null);
    setError("");
  }

  function addPath(index: 0 | 1, path: string) {
    const normalized = path.trim();
    if (normalized) setSelection(index, { kind: "path", path: normalized, label: normalized.replace(/^.*[\\/]/, "") });
  }

  function addUpload(index: 0 | 1, file: File) {
    setSelection(index, { kind: "upload", file, label: file.name });
  }

  async function browse(index: 0 | 1): Promise<boolean> {
    const selected = await pickAnyFile("Select File " + (index + 1));
    if (selected) addPath(index, selected);
    return Boolean(selected);
  }

  async function poll(jobId: string, generation: number) {
    while (generation === generationRef.current) {
      const next = await getCompareJob(jobId);
      if (generation !== generationRef.current) return;
      setJob(next);
      if (next.status === "succeeded" || next.status === "failed" || next.status === "cancelled") {
        setIsProcessing(false);
        if (next.status === "failed") setError(next.error || "File comparison failed.");
        return;
      }
      await new Promise((resolve) => window.setTimeout(resolve, 150));
    }
  }

  async function compare(overrides?: { displayAlgorithm?: CompareAlgorithm }) {
    const [first, second] = selections;
    if (!first || !second) {
      setError("Select both files.");
      return;
    }
    if (first.kind !== second.kind) {
      setError("Use two local paths or two uploaded files in the same comparison.");
      return;
    }
    const generation = generationRef.current;
    setError("");
    setJob(null);
    setIsProcessing(true);
    try {
      const started = first.kind === "path"
        ? await startPathCompare({
            file1Path: first.path,
            file2Path: (second as Extract<CompareSelection, { kind: "path" }>).path,
            compareAlgorithm,
            displayAlgorithm: overrides?.displayAlgorithm ?? displayAlgorithm,
          })
        : await startUploadCompare({
            files: [first.file, (second as Extract<CompareSelection, { kind: "upload" }>).file],
            compareAlgorithm,
            displayAlgorithm: overrides?.displayAlgorithm ?? displayAlgorithm,
          });
      jobRef.current = started.job_id;
      setJob(started);
      await poll(started.job_id, generation);
    } catch (nextError) {
      if (generation === generationRef.current) {
        setIsProcessing(false);
        setError(nextError instanceof Error ? nextError.message : "File comparison failed.");
      }
    }
  }

  async function cancel() {
    const jobId = jobRef.current;
    if (!jobId) return;
    try {
      const next = await cancelCompareJob(jobId);
      setJob(next);
    } catch (nextError) {
      setError(nextError instanceof Error ? nextError.message : "Could not cancel comparison.");
    }
  }

  useEffect(() => {
    if (!active) return;
    return () => {
      jobRef.current = null;
    };
  }, [active]);

  const result: CompareJobResult | null = job?.result ?? null;
  return {
    addPath,
    addUpload,
    browse,
    cancel,
    compare,
    compareAlgorithm,
    displayAlgorithm,
    error,
    isProcessing,
    job,
    reset,
    result,
    selections,
    setCompareAlgorithm: (value: CompareAlgorithm) => {
      setCompareAlgorithm(value);
      setError("");
    },
    setDisplayAlgorithm: (value: CompareAlgorithm) => {
      setDisplayAlgorithm(value);
      setError("");
    },
    setError,
    setSelection,
  };
}
