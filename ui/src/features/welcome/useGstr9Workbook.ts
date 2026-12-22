import { useState } from "react";
import { ApiError, requestFormData } from "../../api/client";
import { isTauri, pickSaveFilePath } from "../../lib/native";
import { formatGstPeriodSegments } from "../../shared/utils/monthPeriodParser";
import { sortIntoBoxes } from "./gstr9DropRouting";

export const WORKBOOK_NAME = "GSTR-9 & 9C Workings - 2025-26.xlsx";
export type WorkbookSource = { id: string; label: string; file?: File };
/** A dropped or pasted file (upload) or copied Explorer path. */
export type DroppedItem = { name: string; file?: File; path?: string };
export const MAX_TABLE8A_PARTS = 10;
export const MAX_TABLE2B_FILES = 60;
type Table8AResult = { parts: number; status: "match" | "mismatch" | "provisional" | "pdf_incomplete" | "unavailable"; draft_pdf_incomplete?: boolean };
type Table2BResult = { months: number; missing: string[]; ignored: number; status: "match" | "mismatch" | "provisional" | "incomplete" | "unavailable" | "no_8a"; reco?: "full" | "simple" };
type MissingTwoB = { missing: string[]; incomplete: string[] };
type Result = { source_warning_count?: number; workbook?: string; filename?: string; table8a?: Table8AResult; table2b?: Table2BResult; missing_2b?: MissingTwoB };

const TABLE8A_MESSAGES: Record<Table8AResult["status"], string> = {
  match: "Table 8A matches the draft PDF.",
  mismatch: "Table 8A differs from the draft PDF; see the 8A Check sheet.",
  provisional: "Table 8A is provisional. Review the credit or debit note signs in 8A Check.",
  pdf_incomplete: "Table 8A added; the draft PDF's Table 8A is incomplete, so it was not matched.",
  unavailable: "Table 8A added; the file has no Actual 8A ITC columns, so it was not matched.",
};

function table8aMessage({ status, draft_pdf_incomplete }: Table8AResult): string {
  const message = TABLE8A_MESSAGES[status];
  return draft_pdf_incomplete ? `${message} The draft PDF's Table 8A is incomplete.` : message;
}

function table2bMessage({ months, missing, ignored, status, reco }: Table2BResult): string {
  const outcome = {
    match: "GSTR-2B matches Table 8A.",
    mismatch: "GSTR-2B differs from Table 8A; see the 8A vs 2B sheet.",
    provisional: `GSTR-2B added for ${months} of 19 months. The 8A vs 2B comparison is ${missing.length ? "provisional and incomplete" : "provisional"}.`,
    incomplete: `GSTR-2B added for ${months} of 19 months; the 8A vs 2B comparison is incomplete.`,
    unavailable: "GSTR-2B added; Table 8A has no Actual 8A ITC columns, so it was not compared.",
    no_8a: `GSTR-2B added for ${months} of 19 months.`,
  }[status];
  const fallback = reco === "simple" && status !== "provisional" ? " The full 8A vs 2B reconciliation could not be built, so a simple comparison was added." : "";
  const ignoredNote = ignored ? ` ${ignored} GSTR-2B file${ignored === 1 ? " was" : "s were"} outside Apr 2025 to Oct 2026 and ignored.` : "";
  return `${outcome}${fallback}${ignoredNote}`;
}

function confirmMissingTwoB({ missing, incomplete }: MissingTwoB): boolean {
  const lines = [
    missing.length ? `GSTR 2B Json missing for ${formatGstPeriodSegments(missing)}.` : "",
    incomplete.length ? `GSTR 2B Json incomplete (parts missing) for ${formatGstPeriodSegments(incomplete)}.` : "",
  ].filter(Boolean);
  return window.confirm(`${lines.join("\n")}\n\nContinue with the available periods?`);
}

export function useGstr9Workbook() {
  const [files, setFiles] = useState<Partial<Record<number, WorkbookSource>>>({});
  const [eightA, setEightA] = useState<WorkbookSource[]>([]);
  const [twoB, setTwoB] = useState<WorkbookSource[]>([]);
  const [message, setMessageText] = useState("");
  const [messageIsError, setMessageIsError] = useState(false);
  const [busy, setBusy] = useState(false);

  /** Problems with the selection or generation; outcomes use showOutcome. */
  function setMessage(text: string) {
    setMessageText(text);
    setMessageIsError(Boolean(text));
  }

  function showOutcome(text: string) {
    setMessageText(text);
    setMessageIsError(false);
  }

  function select(index: number, source?: WorkbookSource) {
    setFiles((previous) => ({ ...previous, [index]: source }));
    setMessage("");
  }

  function selectMany(index: number, sources: WorkbookSource[]) {
    if (sources.length > 2) {
      setMessage("Select at most two PDF files.");
      return;
    }
    setFiles((previous) => sources.length === 2
      ? { [index]: sources[0], [1 - index]: sources[1] }
      : { ...previous, [index]: sources[0] });
    setMessage("");
  }

  function addEightA(sources: WorkbookSource[]) {
    const merged = [...eightA, ...sources.filter((source) => !eightA.some((item) => item.id === source.id))];
    if (merged.length > MAX_TABLE8A_PARTS) {
      setMessage(`Select at most ${MAX_TABLE8A_PARTS} Table 8A files.`);
      return;
    }
    setEightA(merged);
    setMessage("");
  }

  function removeEightA(id: string) {
    setEightA((previous) => previous.filter((source) => source.id !== id));
  }

  function addTwoB(sources: WorkbookSource[]) {
    const merged = [...twoB, ...sources.filter((source) => !twoB.some((item) => item.id === source.id))];
    if (merged.length > MAX_TABLE2B_FILES) {
      setMessage(`Select at most ${MAX_TABLE2B_FILES} GSTR-2B files.`);
      return;
    }
    setTwoB(merged);
    setMessage("");
  }

  function removeTwoB(id: string) {
    setTwoB((previous) => previous.filter((source) => source.id !== id));
  }

  function clearEightA() {
    setEightA([]);
  }

  function clearTwoB() {
    setTwoB([]);
  }

  /** One drop or paste of mixed files: each goes to its box; refusals are reported together. */
  function addSorted(items: DroppedItem[], folders: string[] = []) {
    const { next, message: text, isError } = sortIntoBoxes({ files, eightA, twoB }, items, folders, { table8a: MAX_TABLE8A_PARTS, table2b: MAX_TABLE2B_FILES });
    setFiles(next.files);
    setEightA(next.eightA);
    setTwoB(next.twoB);
    if (isError) setMessage(text);
    else showOutcome(text);
  }

  async function create(empty = false) {
    if (busy || (!empty && (!files[0] || !files[1]))) return;
    setBusy(true);
    setMessage("");
    try {
      const name = WORKBOOK_NAME;
      const output = isTauri() ? await pickSaveFilePath(name, "Save GSTR-9 workbook") : "";
      if (isTauri() && !output) return;
      const form = new FormData();
      if (empty) form.append("empty", "true");
      else ["system", "draft"].forEach((name, index) => {
        const source = files[index]!;
        if (source.file) form.append(name, source.file);
        else form.append(`${name}_path`, source.id);
      });
      if (!empty) eightA.forEach((source) => source.file ? form.append("table8a", source.file) : form.append("table8a_path", source.id));
      if (!empty) twoB.forEach((source) => source.file ? form.append("table2b", source.file) : form.append("table2b_path", source.id));
      if (output) form.append("output", output);
      async function send(): Promise<Result> {
        try {
          return await requestFormData<Result>("/api/gstr9-workbook/upload", form, { method: "POST" });
        } catch (error) {
          if (!(error instanceof ApiError) || error.status !== 409 || !error.message.includes("already exists") || !window.confirm("The workbook already exists. Replace it?")) throw error;
          form.set("replace", "true");
          return requestFormData<Result>("/api/gstr9-workbook/upload", form, { method: "POST" });
        }
      }
      let result = await send();
      if (result.missing_2b) {
        if (!confirmMissingTwoB(result.missing_2b)) {
          showOutcome("Not generated. Add the missing GSTR-2B files, or generate again and continue with the available periods.");
          return;
        }
        // The backend continues only if exactly these months are still the gaps.
        form.set("allow_missing_2b", [...result.missing_2b.missing, ...result.missing_2b.incomplete].join(","));
        result = await send();
        if (result.missing_2b) throw new Error("The GSTR-2B files changed while generating. Generate again.");
      }
      if (result.workbook) {
        const bytes = Uint8Array.from(atob(result.workbook), (character) => character.charCodeAt(0));
        const url = URL.createObjectURL(new Blob([bytes], { type: "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet" }));
        const link = document.createElement("a");
        link.href = url;
        link.download = result.filename ?? name;
        document.body.append(link);
        link.click();
        link.remove();
        window.setTimeout(() => URL.revokeObjectURL(url), 60000);
      }
      const warnings = result.source_warning_count ? `${result.source_warning_count} source warning${result.source_warning_count === 1 ? "" : "s"}. Review the workbook.` : "";
      showOutcome([warnings, result.table8a ? table8aMessage(result.table8a) : "", result.table2b ? table2bMessage(result.table2b) : ""].filter(Boolean).join(" "));
    } catch (error) {
      setMessage(error instanceof Error ? error.message : "The workbook could not be created. Try again.");
    } finally {
      setBusy(false);
    }
  }

  return { files, select, selectMany, eightA, addEightA, removeEightA, clearEightA, twoB, addTwoB, removeTwoB, clearTwoB, addSorted, message, messageIsError, setMessage, busy, create };
}
