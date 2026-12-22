import { useCallback, useState } from "react";
import { isTauri, pickFolder } from "../../lib/native";
import type { SelectedClient } from "../clients/records";
import type { ConsoMissingPayload } from "../overview/consoRecords";
import {
  cleanupUploadedReturnReview,
  executeReturnImport,
  reviewReturnImport,
  reviewUploadedReturnFiles,
} from "./api";
import type { ReturnImportResult, ReturnImportReview } from "./records";

type StartArgs = {
  missing: ConsoMissingPayload;
  onComplete: () => Promise<void>;
};

type DirectoryFile = File & { webkitRelativePath?: string };

function pickBrowserFolderFiles(): Promise<File[]> {
  return new Promise((resolve) => {
    const input = document.createElement("input");
    input.type = "file";
    input.multiple = true;
    input.setAttribute("webkitdirectory", "");
    input.setAttribute("directory", "");
    input.style.display = "none";
    let settled = false;
    const finish = (files: File[]) => {
      if (settled) return;
      settled = true;
      input.remove();
      resolve(files);
    };
    input.addEventListener("change", () => {
      const files = Array.from(input.files ?? []).filter((file) => {
        const relativePath = (file as DirectoryFile).webkitRelativePath || file.name;
        return relativePath.split("/").filter(Boolean).length <= 2;
      });
      finish(files);
    }, { once: true });
    window.addEventListener("focus", () => {
      window.setTimeout(() => finish([]), 500);
    }, { once: true });
    document.body.appendChild(input);
    input.click();
  });
}

export function useReturnImportFlow(
  selectedClient: SelectedClient | null,
  baseDir: string,
) {
  const [review, setReview] = useState<ReturnImportReview | null>(null);
  const [missing, setMissing] = useState<ConsoMissingPayload>({});
  const [selectedIds, setSelectedIds] = useState<string[]>([]);
  const [conflictAction, setConflictAction] = useState<"skip" | "replace">("skip");
  const [isBusy, setIsBusy] = useState(false);
  const [message, setMessage] = useState("");
  const [onComplete, setOnComplete] = useState<(() => Promise<void>) | null>(null);

  const chooseAndReview = useCallback(async (nextMissing?: ConsoMissingPayload) => {
    if (!selectedClient?.gstinFolder) {
      throw new Error("The selected client does not have a GSTIN download folder.");
    }
    const payload = nextMissing ?? missing;
    setIsBusy(true);
    setMessage("Scanning selected folder...");
    try {
      let next: ReturnImportReview;
      if (isTauri()) {
        const selectedDir = await pickFolder("Choose folder containing GST returns");
        if (!selectedDir) {
          return;
        }
        next = await reviewReturnImport({
          baseDir,
          gstinFolder: selectedClient.gstinFolder,
          sourceDir: selectedDir,
          missing: payload,
        });
      } else {
        if (review?.selectedDir) {
          await cleanupUploadedReturnReview(review.selectedDir).catch(() => undefined);
        }
        const files = await pickBrowserFolderFiles();
        if (!files.length) {
          return;
        }
        next = await reviewUploadedReturnFiles({
          baseDir,
          gstinFolder: selectedClient.gstinFolder,
          files,
          missing: payload,
        });
      }
      setReview(next);
      setSelectedIds(next.items.filter((item) => item.selectedByDefault).map((item) => item.itemId));
      setMessage("");
    } finally {
      setIsBusy(false);
    }
  }, [baseDir, missing, review?.selectedDir, selectedClient?.gstinFolder]);

  const start = useCallback(async ({ missing: nextMissing, onComplete: complete }: StartArgs) => {
    setMissing(nextMissing);
    setOnComplete(() => complete);
    await chooseAndReview(nextMissing);
  }, [chooseAndReview]);

  const execute = useCallback(async (): Promise<ReturnImportResult | null> => {
    if (!review || !selectedClient?.gstinFolder || selectedIds.length === 0) {
      return null;
    }
    setIsBusy(true);
    setMessage("Importing selected returns...");
    try {
      const result = await executeReturnImport({
        baseDir,
        gstinFolder: selectedClient.gstinFolder,
        sourceDir: review.selectedDir,
        missing,
        selectedItemIds: selectedIds,
        conflictAction,
      });
      if (result.importError) {
        setSelectedIds([]);
        setMessage(result.messages.join(" "));
        return result;
      }
      if (Object.keys(result.remainingMissing).length === 0) {
        setReview(null);
        setMessage("");
        await onComplete?.();
      } else {
        setMissing(result.remainingMissing);
        setMessage(`Imported ${result.importedFiles} file(s). Some required returns are still missing.`);
        const refreshed = await reviewReturnImport({
          baseDir,
          gstinFolder: selectedClient.gstinFolder,
          sourceDir: review.selectedDir,
          missing: result.remainingMissing,
        });
        setReview(refreshed);
        setSelectedIds(refreshed.items.filter((item) => item.selectedByDefault).map((item) => item.itemId));
      }
      return result;
    } finally {
      setIsBusy(false);
    }
  }, [baseDir, conflictAction, missing, onComplete, review, selectedClient?.gstinFolder, selectedIds]);

  const close = useCallback(() => {
    if (isBusy) return;
    if (review?.selectedDir) {
      void cleanupUploadedReturnReview(review.selectedDir).catch(() => undefined);
    }
    setReview(null);
    setMessage("");
  }, [isBusy, review?.selectedDir]);

  return {
    review,
    selectedIds,
    conflictAction,
    isBusy,
    message,
    start,
    chooseAndReview: () => chooseAndReview(),
    execute,
    close,
    setConflictAction,
    setSelectedIds,
  };
}
